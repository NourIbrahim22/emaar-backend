"""
منطق التشغيل — Service layer between the API and the expert system.

The API (main.py) only receives requests and returns JSON. Everything else is here:
check the planner's settings, load the project's assets from the database, run the
expert system, turn its output into clean JSON, and save the run.
"""
import copy

from expert_system import imar_expert_system as es
from . import db

PROFILE_AR = {"heavily_destroyed": "مدينة مدمرة بشدة", "rural": "منطقة ريفية", "return": "منطقة عودة"}
METHODS = {"optimal": "البرمجة الخطية الصحيحة (الأفضل)", "greedy": "الاختيار الجشع", "knapsack": "Knapsack (للمقارنة)"}


class SettingsError(ValueError):
    """The planner's settings are not valid (shown to the user as a 422 error)."""


# ---------------------------------------------------------------- metadata
def meta():
    """Everything the frontend needs to draw the settings form."""
    return dict(
        criteria=[dict(code=c, name_ar=es.CRIT_AR[c]) for c in es.CRITERIA],
        profiles=[dict(code=k, name_ar=PROFILE_AR[k], weights=v) for k, v in es.PROFILES.items()],
        budget_methods=[dict(code=k, name_ar=v) for k, v in METHODS.items()],
        classes=[dict(code=c, name_ar=es.CLASS_AR[c]) for c in reversed(es.CLASSES)],
        ahp_scale=[dict(value=v, meaning_ar=m) for v, m in
                   [(1, "متساويان"), (3, "أهم قليلاً"), (5, "أهم بوضوح"), (7, "أهم بكثير"), (9, "أهم بشكل مطلق")]],
        subsystems=[dict(**es.SUBSYSTEMS[p], phase=p) for p in range(6)] + [dict(**es.PORTFOLIO, phase="P")],
    )


def ahp_check(matrix):
    """R03 before running: weights + consistency ratio of a 6×6 AHP matrix."""
    if len(matrix) != 6 or any(len(r) != 6 for r in matrix):
        raise SettingsError("مصفوفة AHP يجب أن تكون 6×6")
    for i in range(6):
        for j in range(6):
            if matrix[i][j] <= 0:
                raise SettingsError("كل قيم المصفوفة يجب أن تكون موجبة")
            if abs(matrix[i][j] * matrix[j][i] - 1) > 0.01:
                raise SettingsError(f"القيمة [{i+1}][{j+1}] يجب أن تكون مقلوب القيمة [{j+1}][{i+1}]")
    w, lam, ci, cr = es.ahp_weights(matrix)
    return dict(weights=dict(zip(es.CRITERIA, w)), lambda_max=round(lam, 3), ci=round(ci, 4),
                cr=round(cr, 3), accepted=cr < 0.1,
                message="الأوزان متسقة ومقبولة" if cr < 0.1 else
                        "نسبة الاتساق ≥ 0.1: المقارنات متناقضة، يرجى مراجعتها")


# ---------------------------------------------------------------- running
def build_config(project, settings):
    """Turn the planner's settings into the expert system's config."""
    cfg = copy.deepcopy(es.DEFAULT_CONFIG)
    cfg["budget_usd"] = float(settings.get("budget_usd") or project["default_budget"])
    if cfg["budget_usd"] <= 0:
        raise SettingsError("الميزانية يجب أن تكون أكبر من صفر")
    method = settings.get("budget_method") or "optimal"
    if method not in METHODS:
        raise SettingsError(f"طريقة الميزانية غير معروفة: {method}")
    cfg["budget_method"] = method

    w = settings.get("weights") or {"mode": "profile", "profile": project["default_profile"]}
    mode = w.get("mode", "profile")
    if mode == "profile":
        if w.get("profile") not in es.PROFILES:
            raise SettingsError(f"ملف الأوزان غير معروف: {w.get('profile')}")
        gov_cfg = {"profile": w["profile"]}
    elif mode == "ahp":
        check = ahp_check(w.get("matrix") or [])
        if not check["accepted"]:
            raise SettingsError(f"رُفضت أوزان AHP (CR = {check['cr']}): {check['message']}")
        gov_cfg = {"ahp_matrix": w["matrix"]}
    elif mode == "direct":
        vals = [float(x) for x in (w.get("values") or [])]
        if len(vals) != 6 or abs(sum(vals) - 100) > 0.01:
            raise SettingsError("الأوزان المباشرة يجب أن تكون 6 أرقام مجموعها 100")
        if any(x < 0 for x in vals):
            raise SettingsError("الأوزان لا يمكن أن تكون سالبة")
        gov_cfg = {"weights": vals}
    else:
        raise SettingsError(f"نوع الأوزان غير معروف: {mode}")
    # the planner's weights apply to every governorate of this project
    for facts in db.get_asset_facts(project["id"]):
        cfg["governorates"][facts["governorate"]] = dict(gov_cfg)
    return cfg


def asset_status(a, ids_by):
    if a["damage_level"] == "intact":
        return "excluded", "مستبعد: سليم ظاهرياً"
    if not a["eligible_for_plan"]:
        return "not_eligible", "غير مؤهل: بانتظار اعتماد موظف الإدارة"
    if a.get("ready_for_funding"):
        return "ready", "جاهز للبدء"
    if a["remote_only"]:
        return "remote_only", "تقييم عن بُعد: بانتظار التطهير والتحقق"
    waits = []
    if any(d == "DEMINING" or (d in ids_by and ids_by[d]["damage_level"] != "intact") for d, _ in a.deps):
        waits.append("اعتمادية")
    for key, label in (("needs_legal_review", "تدقيق قانوني"), ("needs_heritage_expert", "دراسة تراثية"),
                       ("needs_structural_assessment", "تقييم إنشائي"), ("needs_demolition_study", "دراسة هدم"),
                       ("needs_field_verification", "تحقق ميداني")):
        if a.get(key):
            waits.append(label)
    return "waiting", ("بانتظار: " + "، ".join(waits)) if waits else "غير جاهز"


def rules_by_subsystem(a):
    groups = []
    for ss in [0, 1, 2, "P", 3, 4, 5]:
        fired = [dict(id=r, name=n, experts=x, note=t) for r, n, x, t in a.fired if es.subsystem_of(r) == ss]
        if fired:
            info = es.PORTFOLIO if ss == "P" else es.SUBSYSTEMS[ss]
            groups.append(dict(code=info["code"], name=info["name"], name_ar=info["name_ar"], rules=fired))
    return groups


def asset_json(a, ids_by, plan, rank):
    code, label = asset_status(a, ids_by)
    out = dict(
        rank=rank, asset_id=a["asset_id"], name=a["name"], asset_type=a["asset_type"],
        governorate=a["governorate"], district=a.get("district"), damage_level=a["damage_level"],
        status=code, status_ar=label, ready_for_funding=bool(a.get("ready_for_funding")),
        in_budget_plan=a["asset_id"] in plan,
        final_score=a.get("final_score"), base_score=a.get("base_score"), boost_total=a.get("boost_total"),
        priority_class=a.get("priority_class"),
        priority_class_ar=es.CLASS_AR.get(a.get("priority_class"), None),
        criteria=a.get("C"), weights=dict(zip(es.CRITERIA, a["weights"])) if "C" in a else None,
        contributions={k: round(v, 2) for k, v in a["contrib"].items()} if "contrib" in a else None,
        boosts=[dict(rule=r, points=p, reason=w) for r, p, w in a.boosts],
        cost_likely_usd=a.get("estimated_cost_calc"), cost_scenarios_usd=a.get("cost_scenarios"),
        cost_confidence=a.get("cost_confidence"),
        debris=dict(m3=a["debris_m3"], tons=a["debris_t"], trucks=a["debris_trucks"]) if "debris_m3" in a else None,
        dependencies=[dict(asset_id=d, reason=w) for d, w in a.deps],
        tasks=a.tasks, recommendations=a.recs, warnings=a.warnings, audit=a.audit,
        rank_change_under_sensitivity=a.get("rank_change_under_sensitivity"),
        rules_by_subsystem=rules_by_subsystem(a),
    )
    return out


def run_project(project_id, settings):
    project = db.get_project(project_id)
    if not project:
        raise LookupError(f"لا يوجد مشروع برقم {project_id}")
    facts = db.get_asset_facts(project_id)
    if not facts:
        raise SettingsError("لا توجد أصول في هذا المشروع")
    cfg = build_config(project, settings)
    assets = [es.Asset(f) for f in facts]
    summary = es.evaluate(assets, cfg)
    ids_by = {a["asset_id"]: a for a in assets}

    ranked = sorted([a for a in assets if "final_score" in a], key=lambda a: a["final_score"], reverse=True)
    unscored = [a for a in assets if "final_score" not in a]
    assets_out = [asset_json(a, ids_by, summary["plan"], i) for i, a in enumerate(ranked, 1)]
    assets_out += [asset_json(a, ids_by, summary["plan"], None) for a in unscored]

    counts = {c: sum(1 for a in ranked if a["priority_class"] == c) for c in reversed(es.CLASSES)}
    results = dict(
        project=dict(id=project["id"], name=project["name"], governorate=project["governorate"]),
        summary=dict(
            n_assets=len(assets), n_ranked=len(ranked), n_unscored=len(unscored),
            by_class=counts, n_ready=sum(1 for a in ranked if a.get("ready_for_funding")),
            max_rank_change_under_sensitivity=max((a["rank_change_under_sensitivity"] for a in ranked), default=0),
        ),
        weights_used=[dict(governorate=w["gov"], source=w["source"],
                           weights=dict(zip(es.CRITERIA, w["weights"] if w.get("accepted", True)
                                            else es.PROFILES[w["fallback"]])),
                           cr=w.get("CR")) for w in summary["weights"]],
        budget=dict(budget_usd=summary["budget"], method=summary["method"],
                    method_ar=METHODS[summary["method"]],
                    plan=summary["plans"][summary["method"]],
                    comparison=summary["plans"]),
        sector_gaps=summary["gaps"],
        assets=assets_out,
    )
    # save the settings that were really used (defaults filled in) for the audit trail
    used = dict(settings, budget_usd=cfg["budget_usd"], budget_method=cfg["budget_method"],
                weights=settings.get("weights") or {"mode": "profile", "profile": project["default_profile"]})
    run_id = db.save_run(project_id, settings.get("run_by"), used, results)
    results["run_id"] = run_id
    return results
