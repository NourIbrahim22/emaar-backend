"""
منصة إعمار - النظام الخبير لترتيب الأولويات (نسخة مبدئية v0.3)
I'mar platform - rule-based prioritization expert system (preliminary v0.3)

v0.3: budget selection (R59) by integer linear programming with dependencies
and priority tiers (method="optimal"); greedy and knapsack kept for comparison.
Planner can also give direct weights that sum to 100.

v0.2: the rules are grouped into 6 named subsystems (SS0-SS5) plus a
portfolio subsystem (SSP), and the conflict-resolution strategy now adds a
numeric salience for the rules whose order matters inside a subsystem.

Implements the facts (F01-F69), knowledge tables (K1-K12) and rules (R01-R66)
from the document "منصة إعمار: الحقائق والقواعد". Rule IDs in this file match
that document, so every fired rule can be traced back to it and to its expert.

Engine: forward chaining. Rules run in phases 0..5. Inside a phase the engine
keeps looping until no new rule fires (each rule fires at most once per asset),
so a rule that sets a fact can trigger another rule of the same phase.
Rules that need several assets (inheritance between assets, dependencies,
budget selection, sensitivity) run at portfolio level between phases.

All thresholds, weights and prices are preliminary values to be calibrated
with the experts.

Usage:  python imar_expert_system.py sample_assets.csv
"""
import csv
import json
import sys
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

# ---------------------------------------------------------------------------
# Knowledge tables (K1-K12)
# ---------------------------------------------------------------------------
# K1: facility importance (C2) and criticality
K1 = {
    "hospital": (100, "critical"), "water_station": (100, "critical"),
    "power_station": (90, "critical"), "health_center": (90, "critical"),
    "bridge": (90, "important"), "bakery": (80, "important"), "school": (80, "important"),
    "sanitation": (80, "important"), "fire_station": (80, "important"),
    "main_road": (80, "important"), "secondary_road": (60, "ordinary"),
    "housing": (60, "ordinary"), "market": (60, "ordinary"), "government": (60, "ordinary"),
    "religious": (50, "ordinary"), "commercial": (40, "ordinary"), "park": (20, "ordinary"),
    "other": (20, "ordinary"),
}
ROADS = {"main_road", "secondary_road", "bridge"}
HEALTH = {"hospital", "health_center"}
ESSENTIAL = {"hospital", "health_center", "water_station", "school"}
UTILITIES = {"water_station", "power_station", "sanitation"}

# K2: max travel time to hospital (minutes)
K2_HOSPITAL_MIN = {"urban": 30, "rural": 60}

# K3: damage score (C1) and repair factor (share of replacement cost)
K3 = {
    "intact": (0, 0.0), "minor": (30, 0.15), "major": (70, 0.50), "destroyed": (100, 1.00),
}
DEMOLITION_FACTOR = 0.12

# K4: access need score (C3)
K4 = {"critical": 100, "high": 70, "medium": 45, "low": 15}
ACCESS_ORDER = ["low", "medium", "high", "critical"]

# K5: population score (C4)
def k5_population(p):
    if p >= 20000: return 100
    if p >= 5000: return 75
    if p >= 1000: return 50
    if p >= 100: return 25
    return 10

# K6: security risk value (C6 = 100 - value)
K6 = {"none": 0, "low": 25, "medium": 50, "high": 75, "severe": 100}
RISK_ORDER = ["none", "low", "medium", "high", "severe"]

# K7: debris
FLOOR_HEIGHT_M, RUBBLE_DENSITY_T_M3, TRUCK_M3 = 3.0, 1.5, 15.0
DEBRIS_RATIO = {"light": 0.3, "concrete": 0.4, "stone": 0.5}

# K9: cost structure (placeholders, to be set by the engineer)
UNIT_COST_USD_M2 = {"hospital": 450, "health_center": 350, "school": 300, "housing": 250,
                    "bakery": 280, "commercial": 220, "market": 220, "government": 300,
                    "religious": 300, "power_station": 500, "water_station": 500,
                    "sanitation": 450, "fire_station": 300, "other": 250, "park": 50}
SCENARIOS = {"optimistic": 0.90, "likely": 1.00, "high_risk": 1.25}
PRICE_CONTINGENCY, UNFORESEEN_CONTINGENCY = 0.10, 0.10
COST_BANDS = (50_000, 300_000)          # < low, < medium, else high
PRICE_MAX_AGE_MONTHS = 3                # proposed value (to confirm with the engineer)

# K10: reconstruction phase order
def k10_stage(a):
    t = a["asset_type"]
    if t in ROADS: return 2
    if t in UTILITIES: return 3
    if t in {"hospital", "health_center", "school", "bakery", "fire_station"}: return 4
    if t == "housing": return 5
    return 6

# K11: priority classes
CLASSES = ["low", "medium", "high", "urgent"]
CLASS_AR = {"urgent": "عاجل", "high": "مرتفع", "medium": "متوسط", "low": "منخفض"}
def k11_class(score):
    if score >= 75: return "urgent"
    if score >= 55: return "high"
    if score >= 35: return "medium"
    return "low"

# K12: criteria and default weight profiles (%)
CRITERIA = ["C1", "C2", "C3", "C4", "C5", "C6"]
CRIT_AR = {"C1": "شدة الضرر", "C2": "الأهمية", "C3": "الوصولية", "C4": "السكان",
           "C5": "الكفاءة الاقتصادية", "C6": "الأمان"}
PROFILES = {
    "heavily_destroyed": [25, 25, 20, 15, 10, 5],
    "rural": [15, 20, 30, 15, 15, 5],
    "return": [15, 20, 10, 35, 15, 5],
}
BOOST_MIN, BOOST_MAX = -10, 20

# ---------------------------------------------------------------------------
# AHP (R03)
# ---------------------------------------------------------------------------
RI = {1: 0, 2: 0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41}

def ahp_weights(matrix):
    """Return (weights in %, lambda_max, CI, CR) from a pairwise comparison matrix."""
    A = np.array(matrix, dtype=float)
    n = A.shape[0]
    vals, vecs = np.linalg.eig(A)
    i = int(np.argmax(vals.real))
    w = np.abs(vecs[:, i].real)
    w = w / w.sum()
    lam = float(vals[i].real)
    ci = (lam - n) / (n - 1)
    cr = ci / RI[n] if RI[n] else 0.0
    return [round(float(100 * x), 2) for x in w], float(lam), float(ci), float(cr)

# ===========================================================================
# SUBSYSTEMS — الأنظمة الفرعية
# ===========================================================================
# The knowledge base is split into 6 subsystems (knowledge modules) that run
# in this order. Each one has one job, takes the facts written by the
# subsystems before it, and writes new facts for the ones after it.
# They all share the same working memory (the asset's facts) and the same
# inference engine (run_phase).
SUBSYSTEMS = {
    0: dict(code="SS0", name="Screening", name_ar="نظام الفحص الأولي",
            question="هل المبنى مؤهل للدراسة أصلاً؟",
            output="مؤهل أو مستبعد"),
    1: dict(code="SS1", name="Classification", name_ar="نظام التصنيف وتفسير الضرر",
            question="ما نوع المبنى ووضعه والتدخل المطلوب؟",
            output="درجة الأهمية، حاجة الوصول، نوع التدخل، المهام"),
    2: dict(code="SS2", name="Safety, Constraints & Cost", name_ar="نظام السلامة والقيود والتكلفة",
            question="هل هناك خطر؟ ما مدى الثقة بالبيانات؟ كم يكلف؟",
            output="الخطر الأمني، التقييم عن بعد، الثقة، التكلفة"),
    3: dict(code="SS3", name="Priority Scoring (MCDA)", name_ar="نظام حساب الأولوية",
            question="ما درجة أولوية المبنى؟",
            output="درجات المعايير، الدرجة النهائية، فئة الأولوية"),
    4: dict(code="SS4", name="Sequencing", name_ar="نظام التسلسل",
            question="ما الذي يجب أن يسبق ماذا؟",
            output="الاعتماديات وتوصيات الترتيب"),
    5: dict(code="SS5", name="Decision & Alerts", name_ar="نظام القرار والتنبيهات",
            question="هل المشروع جاهز للبدء؟ ما التحذيرات؟",
            output="جاهز للبدء أو لا، التوصيات والتحذيرات"),
}
# Rules that need several assets at once (run by evaluate between subsystems)
PORTFOLIO = dict(code="SSP", name="Portfolio", name_ar="نظام المحفظة (كل الأصول معاً)",
                 question="كيف نوزع الميزانية على كل الأصول؟ هل الترتيب مستقر؟",
                 output="خطة الميزانية، فجوات التمويل، الحساسية")

# ===========================================================================
# INFERENCE ENGINE — محرك الاستدلال
# ===========================================================================
# Conflict-resolution strategy (which rule is tried first):
#   1. Subsystem order  : SS0 → SS1 → SS2 → SS3 → SS4 → SS5 (group priority)
#   2. Salience         : inside a subsystem, higher salience is tried first.
#                         Default 0; only rules whose order matters get more.
#   3. Textual order    : equal salience → the order the rules are written in.
#   4. Refraction       : a rule fires at most once per asset.
#   5. Re-scan          : the subsystem is scanned again until no rule fires
#                         (forward chaining until quiescence).
@dataclass
class Rule:
    rid: str
    name: str
    phase: int           # subsystem number 0..5
    experts: str
    cond: Callable
    act: Callable
    salience: int = 0
    order: int = 0       # position in the file (textual order)

RULES: list[Rule] = []

def rule(rid, name, phase, experts, salience=0):
    def deco(fn_pair):
        cond, act = fn_pair()
        RULES.append(Rule(rid, name, phase, experts, cond, act, salience, len(RULES)))
        return fn_pair
    return deco

def agenda(phase):
    """Rules of one subsystem in the order they are tried: salience, then textual order."""
    return sorted((r for r in RULES if r.phase == phase), key=lambda r: (-r.salience, r.order))

class Asset(dict):
    """Facts of one asset + derived facts + outputs + trace of fired rules."""
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.inputs = dict(self)          # original facts, to rerun from scratch

    def init_outputs(self):
        self.fired, self.tasks, self.recs, self.warnings = [], [], [], []
        self.boosts, self.audit, self.deps = [], [], []

    def fire(self, r, note=""):
        self.fired.append((r.rid, r.name, r.experts, note))

def run_phase(asset, phase):
    """Run one subsystem on one asset (forward chaining)."""
    done = {f[0] for f in asset.fired}            # refraction: rules already fired
    changed = True
    while changed:                                # re-scan until nothing new fires
        changed = False
        for r in agenda(phase):                   # salience first, then textual order
            if r.rid in done:
                continue
            if r.cond(asset):
                note = r.act(asset) or ""
                asset.fire(r, note)
                done.add(r.rid)
                changed = True

def yes(v): return str(v).strip().lower() in {"yes", "true", "1", "نعم"}

# ===========================================================================
# SS0 — Screening — نظام الفحص الأولي
# Question: هل المبنى مؤهل للدراسة أصلاً؟
# Rules: R01, R21, R04, R05, R06   (+ R02, R03 from the portfolio, see load_weights)
# ===========================================================================
@rule("R01", "القيم الابتدائية", 0, "DATA", salience=100)       # must run before every other rule
def _():
    def act(a):
        a["access_need"] = "low"
        a["security_risk_level"] = a.get("security_risk_input") or "none"
        a["min_class"] = None
        a["eligible_for_plan"] = False
        a["remote_only"] = False
        a["needs_field_verification"] = False
        a["needs_structural_assessment"] = False
        a["needs_demolition_study"] = False
        a["needs_heritage_expert"] = False
        a["needs_legal_review"] = False
        a["rubble_first"] = False
        a["quick_win"] = False
        a["inherited_importance"] = 0
        a["assessment_level"] = "building"
        a["cost_confidence"] = a.get("cost_confidence") or "expected"
    return (lambda a: "access_need" not in a), act

@rule("R21", "تعديل المهندس على نتيجة الذكاء الاصطناعي", 0, "CE, CE✔", salience=90)   # correct the damage class before R04-R06 read it
def _():
    # runs in phase 0 so the corrected class is used by every later rule
    def cond(a):
        e = a.get("engineer_damage_level")
        return bool(e) and e != a["damage_level"]
    def act(a):
        a.audit.append(f"damage_level: {a['damage_level']} → {a['engineer_damage_level']} (engineer)")
        old = a["damage_level"]; a["damage_level"] = a["engineer_damage_level"]
        return f"{old} → {a['damage_level']}"
    return cond, act

@rule("R04", "المبنى السليم ظاهرياً", 0, "CE, CE✔")
def _():
    def act(a):
        a["excluded_reason"] = "سليم ظاهرياً: لا حاجة لإعادة إعمار"
    return (lambda a: a["damage_level"] == "intact"), act

@rule("R05", "سلامة غير مؤكدة", 0, "CE✔")
def _():
    def cond(a):
        crit = K1.get(a["asset_type"], K1["other"])[1] == "critical"
        return (a["damage_level"] == "intact" and
                (crit or int(a.get("floors") or 0) >= 4 or
                 a.get("structural_risk") in {"medium", "high"}))
    def act(a):
        a["safety_unconfirmed"] = True
        a.recs.append("كشف ميداني لتأكيد السلامة (أولوية كشف لا أولوية إعمار)")
    return cond, act

@rule("R06", "الأهلية للدخول في الخطة", 0, "DATA")
def _():
    def act(a): a["eligible_for_plan"] = True
    return (lambda a: a.get("admin_approval_status") == "approved" and a["damage_level"] != "intact"), act

# ===========================================================================
# SS1 — Classification — نظام التصنيف وتفسير الضرر
# Question: ما نوع المبنى ووضعه والتدخل المطلوب؟
# Rules: R07–R20, R22–R25
# ===========================================================================
@rule("R07", "المرافق الحيوية", 1, "UP, PS", salience=10)        # before R08 ("ordinary" is the fallback)
def _():
    def act(a): a["criticality"] = "critical"
    return (lambda a: a["asset_type"] in {"hospital", "health_center", "water_station", "power_station"}), act

@rule("R08", "المرافق المهمة", 1, "UP, PS")
def _():
    def act(a):
        a["criticality"] = "important" if a["asset_type"] in {
            "school", "bakery", "sanitation", "fire_station", "main_road", "bridge"} else "ordinary"
    return (lambda a: "criticality" not in a), act

def severe(a): return a["damage_level"] in {"major", "destroyed"}

@rule("R09", "طريق متضرر يقطع الوصول إلى مرفق حيوي", 1, "TE")
def _():
    def act(a):
        a["access_blocker"] = True; a["access_need"] = "critical"
    return (lambda a: a["asset_type"] in ROADS and severe(a) and yes(a.get("leads_to_critical_facility"))), act

@rule("R10", "المنفذ الوحيد يرث الأهمية", 1, "TE")
def _():
    def act(a):
        imp = K1.get(a.get("served_facility_type") or "hospital", (100, ""))[0]
        a["inherited_importance"] = max(a["inherited_importance"], imp)
        return f"يرث {imp}"
    return (lambda a: a.get("access_blocker") and yes(a.get("is_only_access"))), act

@rule("R11", "طريق متضرر يخدم منطقة سكنية", 1, "TE")
def _():
    def act(a): a["access_need"] = "high"
    return (lambda a: a["asset_type"] in ROADS and severe(a) and yes(a.get("leads_to_residential"))
            and a["access_need"] != "critical"), act

@rule("R12", "أصل مقطوع الوصول", 1, "TE")
def _():
    def act(a):
        a["access_need"] = "high"
        if a.get("access_road_id"):
            a.deps.append((a["access_road_id"], "إصلاح الطريق المؤدي إليه أولاً"))
    return (lambda a: a["asset_type"] not in ROADS and a.get("access_status") == "cut"
            and a["access_need"] == "low"), act

@rule("R13", "أصل صعب الوصول", 1, "TE")
def _():
    def act(a): a["access_need"] = "medium"
    return (lambda a: a["asset_type"] not in ROADS and a.get("access_status") == "difficult"
            and a["access_need"] == "low"), act

@rule("R14", "محدودية وصول المعدات", 1, "TE, CE")
def _():
    def act(a):
        a["equipment_surcharge"] = 0.10
        a.warnings.append("وصول المعدات الثقيلة محدود: رُفعت التكلفة 10% ويُراجع الجدول الزمني")
    return (lambda a: a.get("equipment_access") == "limited"), act

@rule("R15", "ضرر طفيف", 1, "CE")
def _():
    def act(a): a["intervention"] = "إصلاح"
    return (lambda a: a["damage_level"] == "minor"), act

@rule("R16", "ضرر كبير أو خطر إنشائي مرتفع", 1, "CE, CE✔")
def _():
    def act(a):
        a["needs_structural_assessment"] = True
        a.setdefault("intervention", "تقييم إنشائي ثم إصلاح أو تدعيم")
        a.tasks.append("تقييم إنشائي من مهندس مختص قبل اعتماد التكلفة أو التنفيذ")
    return (lambda a: a["damage_level"] == "major" or a.get("structural_risk") == "high"), act

@rule("R17", "مبنى عالٍ بضرر كبير", 1, "CE")
def _():
    def act(a): a["needs_field_verification"] = True
    return (lambda a: a["damage_level"] == "major" and int(a.get("floors") or 0) >= 4), act

@rule("R18", "مبنى مدمّر", 1, "CE, CE✔")
def _():
    def act(a):
        a["needs_demolition_study"] = True
        a["intervention"] = "دراسة هدم ثم إزالة أنقاض وإعادة بناء"
        a.tasks.append("دراسة هدم ومقارنة بدائل قبل قرار الهدم")
        fp, fl = float(a.get("footprint_m2") or 0), int(a.get("floors") or 1)
        r = DEBRIS_RATIO.get(a.get("construction") or "concrete", 0.4)
        vol = fp * fl * FLOOR_HEIGHT_M * r
        a["debris_m3"] = round(vol)
        a["debris_t"] = round(vol * RUBBLE_DENSITY_T_M3)
        a["debris_trucks"] = int(np.ceil(vol / TRUCK_M3)) if vol else 0
        return f"أنقاض ≈ {a['debris_m3']} م³ ({a['debris_trucks']} رحلة شاحنة)"
    return (lambda a: a["damage_level"] == "destroyed" and a["asset_type"] not in ROADS), act

@rule("R19", "مبنى مدمّر فيه أنقاض", 1, "CE")
def _():
    def act(a):
        a["rubble_first"] = True
        a.tasks.insert(0, "إزالة الأنقاض قبل أي أعمال إعمار")
    return (lambda a: a["damage_level"] == "destroyed" and yes(a.get("rubble_present"))), act

@rule("R20", "أنقاض تسد طريقاً", 1, "CE, TE")
def _():
    def act(a):
        return f"تسد الطريق {a['rubble_blocks_road_id']}"
    return (lambda a: a["damage_level"] == "destroyed" and bool(a.get("rubble_blocks_road_id"))), act

@rule("R22", "مبنى تراثي", 1, "CE✔")
def _():
    def act(a):
        a["needs_heritage_expert"] = True
        a["cost_confidence"] = "low"
        a.tasks.append("دراسة تراثية متخصصة (لا تُطبَّق معاملات الإصلاح العامة)")
    return (lambda a: yes(a.get("is_heritage"))), act

@rule("R23", "مخططات غير موثوقة", 1, "CE✔")
def _():
    def act(a):
        a.tasks.append("كشف ميداني لتوثيق الوضع القائم قبل مراجعة جدول الكميات")
        a.warnings.append("الكميات قد تختلف عن المخططات")
    return (lambda a: a.get("plans_status") in {"violations", "unavailable"}), act

@rule("R24", "ملكية غير موثقة أو متنازع عليها", 1, "LE")
def _():
    def act(a):
        a["needs_legal_review"] = True
        a.tasks.append("تدقيق قانوني لوضع الملكية قبل صرف أي تمويل")
    return (lambda a: a["asset_type"] == "housing" and a.get("property_status") in {"undocumented", "disputed"}), act

@rule("R25", "دقة الصورة لا تكفي لمبنى منفرد", 1, "DATA, CE✔")
def _():
    def act(a):
        a["assessment_level"] = "neighborhood"
        a["cost_confidence"] = "low"
    return (lambda a: float(a.get("image_resolution_m") or 0.5) > 2), act

# ===========================================================================
# SS2 — Safety, Constraints & Cost — نظام السلامة والقيود والتكلفة
# Question: هل هناك خطر؟ ما مدى الثقة بالبيانات؟ كم يكلف؟
# Rules: R26–R39
# ===========================================================================
@rule("R26", "خطر ألغام مؤكد", 2, "MA", salience=10)              # then remote-only, before the confidence rules
def _():
    def act(a):
        a["remote_only"] = True; a["security_risk_level"] = "severe"
    return (lambda a: a.get("hazard_status") == "confirmed"), act

@rule("R27", "خطر ألغام مشتبه به", 2, "MA", salience=10)          # (fixes the R31/R32 conflict)
def _():
    def act(a):
        a["remote_only"] = True
        if RISK_ORDER.index(a["security_risk_level"]) < RISK_ORDER.index("high"):
            a["security_risk_level"] = "high"
    return (lambda a: a.get("hazard_status") == "suspected"), act

@rule("R28", "خطوط التماس السابقة", 2, "MA", salience=20)        # sets the hazard first
def _():
    def act(a): a["hazard_status"] = "suspected"
    return (lambda a: yes(a.get("former_frontline_unsurveyed")) and a.get("hazard_status", "none") in {"none", ""}), act

@rule("R29", "مرفق حيوي في منطقة ملوثة", 2, "MA, UP")
def _():
    def act(a):
        a.deps.append(("DEMINING", "إزالة الألغام أولاً"))
        a.recs.append("طلب تطهير الموقع من الألغام (المرفق يبقى في القائمة)")
    return (lambda a: a["remote_only"] and a.get("criticality") == "critical"), act

@rule("R30", "خطر انهيار قرب طريق", 2, "MA, CE")
def _():
    def act(a): a.warnings.append("خطر انهيار قرب طريق: يُوصى بتطويق المكان")
    return (lambda a: severe(a) and int(a.get("floors") or 0) >= 3 and yes(a.get("adjacent_to_road"))), act

@rule("R31", "ثقة منخفضة", 2, "DATA")
def _():
    def act(a): a["needs_field_verification"] = True
    return (lambda a: float(a.get("ai_confidence") or 1) < 0.6 and not a["remote_only"]), act

@rule("R32", "ثقة منخفضة في منطقة خطرة", 2, "DATA")
def _():
    def act(a):
        a["verification_status"] = "pending"
        a.warnings.append("ثقة منخفضة والتحقق الميداني غير ممكن حالياً: النتيجة بانتظار التحقق")
    return (lambda a: float(a.get("ai_confidence") or 1) < 0.6 and a["remote_only"]), act

@rule("R33", "صورة قديمة", 2, "DATA, CE✔")
def _():
    def act(a): a.warnings.append("بيانات قديمة: عمر الصورة أكثر من 12 شهراً")
    return (lambda a: int(a.get("image_age_months") or 0) > 12), act

@rule("R34", "خطر مناخي مرتفع", 2, "UP")
def _():
    def act(a): a.warnings.append("خطر مناخي مرتفع: يلزم مراجعة ملاءمة الموقع قبل إعادة البناء")
    return (lambda a: a.get("climate_risk") == "high"), act

@rule("R35", "أسعار قديمة", 2, "CE✔")
def _():
    def act(a): a.warnings.append("حدّث أسعار المواد قبل اعتماد التكلفة")
    return (lambda a: int(a.get("price_age_months") or 0) > PRICE_MAX_AGE_MONTHS), act

@rule("R36", "مواد غير متوفرة", 2, "CE✔")
def _():
    def act(a): a.warnings.append("خطر تأخير: مواد حرجة محدودة أو غير متوفرة؛ سجّل زمن التوريد والبديل")
    return (lambda a: a.get("material_availability") in {"limited", "unavailable"}), act

@rule("R37", "جدول كميات تقديري", 2, "CE✔")
def _():
    def act(a):
        if a["cost_confidence"] == "high":
            a["cost_confidence"] = "expected"
    return (lambda a: a.get("boq_stage", "preliminary") == "preliminary"), act

@rule("R38", "حدود التوليد الآلي للكميات", 2, "CE✔")
def _():
    def act(a): a["boq_auto_items"] = "أنقاض، جدران، قصارة، دهان، عزل (التدعيم من دراسة متخصصة)"
    return (lambda a: a["needs_structural_assessment"]), act

@rule("R39", "عرض التكلفة", 2, "CE✔")
def _():
    def act(a):
        if a.get("estimated_cost"):
            base = float(a["estimated_cost"])
        else:
            unit = UNIT_COST_USD_M2.get(a["asset_type"], 250)
            repl = float(a.get("footprint_m2") or 0) * int(a.get("floors") or 1) * unit
            f = K3[a["damage_level"]][1] + (DEMOLITION_FACTOR if a["damage_level"] == "destroyed" else 0)
            base = repl * f
        base *= 1 + a.get("equipment_surcharge", 0)
        likely = base * (1 + PRICE_CONTINGENCY + UNFORESEEN_CONTINGENCY)
        a["cost_scenarios"] = {k: round(likely * m) for k, m in SCENARIOS.items()}
        a["estimated_cost_calc"] = round(likely)
        a["estimated_cost_band"] = ("low" if likely < COST_BANDS[0]
                                    else "medium" if likely < COST_BANDS[1] else "high")
        return f"{a['estimated_cost_calc']:,} $"
    return (lambda a: a["damage_level"] != "intact"), act

# ===========================================================================
# SS3 — Priority Scoring (MCDA) — نظام حساب الأولوية
# Question: ما درجة أولوية المبنى؟
# Rules: R40–R48, R50–R53   (+ R49 from the portfolio, before scoring)
# ===========================================================================
def add_boost(a, rid, pts, why):
    a.boosts.append((rid, pts, why))

@rule("R40", "درجات المعايير", 3, "CE, UP, PS, TE, MA", salience=20)   # criteria first
def _():
    def act(a):
        c2 = max(K1.get(a["asset_type"], K1["other"])[0], a["inherited_importance"])
        a["C"] = {
            "C1": K3[a["damage_level"]][0],
            "C2": c2,
            "C3": K4[a["access_need"]],
            "C4": k5_population(float(a.get("population_served") or 0)),
            "C5": a.get("C5_norm", 50),
            "C6": 100 - K6[a["security_risk_level"]],
        }
    return (lambda a: a["eligible_for_plan"]), act

@rule("R41", "الدرجة الأساسية", 3, "DATA", salience=10)            # then the weighted sum, then the boosts
def _():
    def act(a):
        w = a["weights"]
        a["contrib"] = {c: w[i] * a["C"][c] / 100 for i, c in enumerate(CRITERIA)}
        a["base_score"] = round(sum(a["contrib"].values()), 2)
        return f"{a['base_score']}"
    return (lambda a: "C" in a), act

@rule("R42", "مرفق حيوي متضرر بشدة", 3, "UP, PS")
def _():
    def act(a): add_boost(a, "R42", 10, "مرفق حيوي متضرر بشدة")
    return (lambda a: "base_score" in a and a.get("criticality") == "critical" and severe(a)), act

@rule("R43", "المنشأة الأخيرة", 3, "UP, PS")
def _():
    def act(a): add_boost(a, "R43", 8, "لا يوجد بديل عامل قريب")
    return (lambda a: "base_score" in a and a["asset_type"] in ESSENTIAL
            and a.get("functioning_alternative_nearby") in {"no", "لا"}), act

@rule("R44", "بُعد عن المشفى", 3, "PS")
def _():
    def act(a): add_boost(a, "R44", 5, "زمن الوصول للمشفى يتجاوز المعيار")
    def cond(a):
        lim = K2_HOSPITAL_MIN.get(a.get("setting") or "urban", 30)
        return ("base_score" in a and a["asset_type"] in HEALTH
                and float(a.get("travel_time_to_hospital") or 0) > lim)
    return cond, act

@rule("R45", "مناطق العودة", 3, "UP")
def _():
    def act(a): add_boost(a, "R45", 5, "كثافة عائدين عالية")
    return (lambda a: "base_score" in a and a.get("returnee_density") == "high"
            and a["asset_type"] in {"housing", "school"} | HEALTH), act

@rule("R46", "الفئات الهشة", 3, "PS")
def _():
    def act(a): add_boost(a, "R46", 5, "فئة هشة")
    return (lambda a: "base_score" in a and (
        (a.get("vulnerable_group") == "children" and a["asset_type"] == "school") or
        (a.get("vulnerable_group") == "elderly" and a["asset_type"] in HEALTH))), act

@rule("R47", "منطقة مهجورة", 3, "UP")
def _():
    def act(a): add_boost(a, "R47", -10, "منطقة مهجورة دون عودة متوقعة")
    return (lambda a: "base_score" in a and yes(a.get("depopulated_no_return"))), act

@rule("R48", "إنجاز سريع", 3, "CE, UP, CE✔")
def _():
    def act(a):
        a["quick_win"] = True
        add_boost(a, "R48", 5, "إنجاز سريع")
        a.recs.append("إنجاز سريع: ضرر طفيف وتكلفة منخفضة ونفع واسع، يُوصى بالبدء به")
    def cond(a):
        return ("base_score" in a and a["damage_level"] == "minor"
                and (a.get("criticality") in {"critical", "important"} or float(a.get("population_served") or 0) >= 1000)
                and a.get("estimated_cost_band") == "low" and not a["remote_only"]
                and a.get("structural_risk") != "high")
    return cond, act

@rule("R50", "سقف الإضافات والدرجة النهائية", 3, "DATA")
def _():
    def act(a):
        total = sum(b[1] for b in a.boosts)
        a["boost_total"] = max(BOOST_MIN, min(BOOST_MAX, total))
        a["final_score"] = round(a["base_score"] + a["boost_total"], 2)
        return f"{a['base_score']} + {a['boost_total']} = {a['final_score']}"
    # fires after all boost rules of the phase had their chance (lowest priority)
    return (lambda a: "base_score" in a and "final_score" not in a and a.get("_boosts_done")), act

@rule("R51", "فئة الأولوية", 3, "UP")
def _():
    def act(a): a["priority_class"] = k11_class(a["final_score"])
    return (lambda a: "final_score" in a and "priority_class" not in a), act

@rule("R52", "حد أدنى «عاجل»", 3, "UP, PS")
def _():
    def act(a): a["min_class"] = "urgent"
    return (lambda a: "base_score" in a and a.get("criticality") == "critical" and severe(a)
            and float(a.get("population_served") or 0) >= 5000), act

@rule("R53", "تطبيق الحد الأدنى للفئة", 3, "DATA")
def _():
    def act(a):
        old = a["priority_class"]; a["priority_class"] = a["min_class"]
        return f"{CLASS_AR[old]} → {CLASS_AR[a['min_class']]}"
    return (lambda a: "priority_class" in a and a.get("min_class")
            and CLASSES.index(a["priority_class"]) < CLASSES.index(a["min_class"])), act

# ===========================================================================
# SS4 — Sequencing — نظام التسلسل
# Question: ما الذي يجب أن يسبق ماذا؟
# Rules: R57, R58   (+ R54, R55, R56 from the portfolio)
# ===========================================================================
@rule("R57", "بديل عامل لمنشأة مدمرة", 4, "UP")
def _():
    def act(a): a.recs.append("يوجد بديل عامل قريب: يُوصى بتأجيل إعادة البناء")
    return (lambda a: a["damage_level"] == "destroyed" and a.get("functioning_alternative_nearby") in {"yes", "نعم"}), act

@rule("R58", "مشفى يعمل جزئياً", 4, "PS")
def _():
    def act(a): a.recs.append("إصلاح المشفى دون إغلاقه")
    return (lambda a: a["asset_type"] == "hospital" and a.get("functional_status") == "partial"), act

# ===========================================================================
# SS5 — Decision & Alerts — نظام القرار والتنبيهات
# Question: هل المشروع جاهز للبدء؟ ما التحذيرات؟
# Rules: R60–R63, R66
# ===========================================================================
@rule("R60", "جاهز للبدء", 5, "DATA, CE")
def _():
    def act(a):
        a["ready_for_funding"] = True
        first = f" (الخطوة الأولى: {a.tasks[0]})" if a["rubble_first"] else ""
        a.recs.insert(0, f"جاهز للبدء: أولوية عاجلة ومعتمد وآمن وتكلفته موثوقة{first}")
    def cond(a):
        return (a.get("priority_class") == "urgent" and a["eligible_for_plan"] and not a["remote_only"]
                and a["cost_confidence"] != "low" and not a["needs_structural_assessment"]
                and not a["needs_field_verification"] and not a["needs_legal_review"]
                and a.get("verification_status") != "pending"
                and not a["needs_demolition_study"])          # fix proposed 2026-12-05
    return cond, act

@rule("R61", "ألغام تؤخر مشروعاً مهماً", 5, "MA")
def _():
    def act(a): a.warnings.append("أولوية مرتفعة لكن خطر الألغام يؤخر المشروع: يلزم التطهير أولاً")
    return (lambda a: a["remote_only"] and a.get("priority_class") in {"urgent", "high"}), act

@rule("R62", "تحقق قبل التمويل", 5, "DATA")
def _():
    def act(a): a.recs.append("أولوية مرتفعة وثقة التقييم منخفضة: تحقق ميداني قبل اعتماد التمويل")
    return (lambda a: a.get("priority_class") in {"urgent", "high"} and a["needs_field_verification"]), act

@rule("R63", "تقييم على مستوى الحي", 5, "DATA")
def _():
    def act(a): a.warnings.append("التقييم على مستوى الحي فقط بسبب دقة الصورة؛ لا يُعتمد لتكلفة مبنى بعينه")
    return (lambda a: a["assessment_level"] == "neighborhood"), act

@rule("R66", "تجاوز الميزانية", 5, "CE")
def _():
    def act(a): a.warnings.append("تجاوزت ميزانية المشروع المخطط لها بأكثر من 10%: تنبيه للإدارة والجهة المانحة")
    return (lambda a: float(a.get("budget_overrun_pct") or 0) > 10), act

# ---------------------------------------------------------------------------
# Portfolio-level rules (need several assets)
# ---------------------------------------------------------------------------
# rid: (name, experts, subsystem it belongs to, when evaluate() runs it)
# subsystem = 0..5 or "P" for the portfolio subsystem
PORTFOLIO_RULES = {
    "R02": ("تحميل أوزان المدينة", "UP", 0, "بداية SS0"),
    "R03": ("اتساق أوزان AHP", "DATA", 0, "بداية SS0"),
    "R49": ("الاعتماد على شبكة خدمات متضررة", "UP", "P", "بعد SS2 وقبل SS3"),
    "R55": ("المياه قبل عودة السكن", "PS, UP", 4, "بعد SS2 وقبل SS3"),
    "R54": ("ترتيب المراحل", "UP, CE, MA", 4, "بعد SS3 وقبل SS4"),
    "R56": ("مشروع محجوب باعتمادية", "UP", 4, "بعد SS3 وقبل SS4"),
    "R65": ("ترتيب غير مستقر", "DATA", "P", "بعد SS5"),
    "R59": ("الاختيار ضمن الميزانية", "UP, DATA", "P", "بعد SS5"),
    "R64": ("فجوة تمويل قطاعية", "UP", "P", "بعد SS5"),
}

def fire_p(a, rid, note=""):
    name, ex = PORTFOLIO_RULES[rid][:2]
    a.fired.append((rid, name, ex, note))

def subsystem_of(rid):
    """Subsystem number (0..5) or "P" for any rule id."""
    if rid in PORTFOLIO_RULES:
        return PORTFOLIO_RULES[rid][2]
    return next(r.phase for r in RULES if r.rid == rid)

def load_weights(config, gov, log):
    """R02 + R03: planner AHP weights for the governorate, else default profile."""
    c = config["governorates"].get(gov, {})
    prof = c.get("profile", "heavily_destroyed")
    if "weights" in c:                         # planner typed the 6 weights directly (FR 5.2)
        w = [float(x) for x in c["weights"]]
        if len(w) != 6 or abs(sum(w) - 100) > 0.01:
            raise ValueError("weights must be 6 numbers that sum to 100")
        if any(x < 0 for x in w):
            raise ValueError("weights cannot be negative")
        log.append(dict(gov=gov, source="direct", weights=w))
        return w, "أوزان أدخلها المخطط مباشرة"
    if "ahp_matrix" in c:
        w, lam, ci, cr = ahp_weights(c["ahp_matrix"])
        if cr < 0.1:
            log.append(dict(gov=gov, source="AHP", weights=w, lambda_max=round(lam, 3), CR=round(cr, 3), accepted=True))
            return w, f"AHP (CR={cr:.3f})"
        log.append(dict(gov=gov, source="AHP", weights=w, lambda_max=round(lam, 3), CR=round(cr, 3), accepted=False,
                        fallback=prof))
        return PROFILES[prof], f"رُفضت أوزان AHP (CR={cr:.2f} ≥ 0.1) → الملف الافتراضي «{prof}»"
    log.append(dict(gov=gov, source="profile", profile=prof, weights=PROFILES[prof]))
    return PROFILES[prof], f"الملف الافتراضي «{prof}»"

def normalize_c5(assets):
    """C5: cost per beneficiary, min-max normalized within each city, inverted."""
    by_city = {}
    for a in assets:
        if a["eligible_for_plan"] and a.get("estimated_cost_calc"):
            cpb = a["estimated_cost_calc"] / max(1.0, float(a.get("population_served") or 1))
            a["cost_per_beneficiary"] = round(cpb, 1)
            by_city.setdefault(a["governorate"], []).append(a)
    for city in by_city.values():
        vals = [a["cost_per_beneficiary"] for a in city]
        lo, hi = min(vals), max(vals)
        for a in city:
            a["C5_norm"] = 50 if hi == lo else round(100 * (hi - a["cost_per_beneficiary"]) / (hi - lo), 1)

def score_assets(assets):
    for a in assets:
        run_phase_scoring(a)

def run_phase_scoring(a):
    if a["damage_level"] == "intact":
        return
    # phase 3 in two steps: criteria + boosts, then cap/final/class
    for k in ("C", "contrib", "base_score", "final_score", "priority_class", "boost_total"):
        a.pop(k, None)
    a.boosts = []
    a.fired = [f for f in a.fired if not (f[0] in {r.rid for r in RULES if r.phase == 3})]
    a.recs = [r for r in a.recs if not r.startswith("إنجاز سريع")]
    a["_boosts_done"] = False
    run_phase(a, 3)
    a["_boosts_done"] = True
    run_phase(a, 3)

def sensitivity(assets, delta=0.20):
    """R65: max rank change of each asset when each weight changes by ±20%."""
    elig = [a for a in assets if "final_score" in a]
    def ranking(score_fn):
        order = sorted(elig, key=score_fn, reverse=True)
        return {a["asset_id"]: i for i, a in enumerate(order)}
    base = ranking(lambda a: a["final_score"])
    worst = {a["asset_id"]: 0 for a in elig}
    for j in range(6):
        for s in (1 - delta, 1 + delta):
            def fs(a, j=j, s=s):
                w = list(a["weights"]); w[j] *= s
                tot = sum(w); w = [100 * x / tot for x in w]
                return sum(w[i] * a["C"][c] / 100 for i, c in enumerate(CRITERIA)) + a["boost_total"]
            r = ranking(fs)
            for k in worst:
                worst[k] = max(worst[k], abs(r[k] - base[k]))
    for a in elig:
        a["rank_change_under_sensitivity"] = worst[a["asset_id"]]
        if worst[a["asset_id"]] > 5:
            a["unstable_ranking"] = True
            a.warnings.append(f"ترتيب غير مستقر: يتغير {worst[a['asset_id']]} مراكز عند تغيير الأوزان ±20%")
            fire_p(a, "R65", f"{worst[a['asset_id']]} مراكز")
        else:
            a["unstable_ranking"] = False

def greedy_select(assets, budget, ids_by):
    """R59 (with R54/R56): greedy by final score, dependencies first if they fit."""
    chosen, spent = [], 0
    order = sorted([a for a in assets if "final_score" in a], key=lambda a: a["final_score"], reverse=True)
    for a in order:
        if a["asset_id"] in chosen or a["remote_only"]:
            continue
        bundle = [d for d, _ in a.deps if d in ids_by and d not in chosen
                  and "final_score" in ids_by[d] and not ids_by[d]["remote_only"]] + [a["asset_id"]]
        if any(d == "DEMINING" for d, _ in a.deps):
            continue
        cost = sum(ids_by[i]["estimated_cost_calc"] for i in bundle)
        if spent + cost <= budget:
            chosen += bundle; spent += cost
    return chosen, spent

def knapsack_select(assets, budget, unit=10_000):
    """0/1 knapsack on final score (dependencies ignored, for comparison only)."""
    items = [a for a in assets if "final_score" in a and not a["remote_only"]
             and not any(d == "DEMINING" for d, _ in a.deps)]
    W = int(budget // unit)
    costs = [int(np.ceil(a["estimated_cost_calc"] / unit)) for a in items]
    vals = [a["final_score"] for a in items]
    dp = [[0.0] * (W + 1) for _ in range(len(items) + 1)]
    for i in range(1, len(items) + 1):
        for w in range(W + 1):
            dp[i][w] = dp[i - 1][w]
            if costs[i - 1] <= w:
                dp[i][w] = max(dp[i][w], dp[i - 1][w - costs[i - 1]] + vals[i - 1])
    w, sel = W, []
    for i in range(len(items), 0, -1):
        if dp[i][w] != dp[i - 1][w]:
            sel.append(items[i - 1]["asset_id"]); w -= costs[i - 1]
    return sel

def candidates_for_budget(assets):
    """Assets that can be funded now: scored, not remote-only, not waiting for demining."""
    return [a for a in assets if "final_score" in a and not a["remote_only"]
            and not any(d == "DEMINING" for d, _ in a.deps)]

def optimal_select(assets, budget, ids_by):
    """R59 (method="optimal"): integer linear programming, solved tier by tier.

    Choose x_i in {0,1} for every candidate project.
    Constraints (always):  sum_i cost_i * x_i <= budget            (budget)
                           x_i <= x_d  for every dependency d of i   (R54: dependency first)
    Objective, in 4 rounds (lexicographic):
        round 1: maximise the total score of "urgent" projects
        round 2: keep round 1's total, maximise the total score of "high" projects
        round 3, 4: same for "medium", then "low"
    So the money goes to urgent work first, and only what is left goes to lower classes,
    while every dependency is funded with (or before) the project that needs it.
    """
    from scipy.optimize import milp, LinearConstraint, Bounds
    items = candidates_for_budget(assets)
    if not items:
        return [], 0
    idx = {a["asset_id"]: i for i, a in enumerate(items)}
    n = len(items)
    rows, lo, hi = [[a["estimated_cost_calc"] for a in items]], [0.0], [float(budget)]
    for a in items:
        for d, _ in a.deps:
            if d in idx:                                   # x_a - x_d <= 0
                r = [0.0] * n; r[idx[a["asset_id"]]] = 1; r[idx[d]] = -1
                rows.append(r); lo.append(-np.inf); hi.append(0.0)
    x = np.zeros(n)
    for cls in reversed(CLASSES):                          # urgent → low
        tier = np.array([a["final_score"] if a["priority_class"] == cls else 0.0 for a in items])
        if not tier.any():
            continue
        res = milp(-tier, constraints=LinearConstraint(np.array(rows), lo, hi),
                   integrality=np.ones(n), bounds=Bounds(0, 1), options={"mip_rel_gap": 0})
        if not res.success:
            break
        x = res.x
        best = float(tier @ np.round(x))
        rows.append(list(tier)); lo.append(best - 1e-6); hi.append(np.inf)   # keep this tier's total
    chosen = [items[i]["asset_id"] for i in range(n) if x[i] > 0.5]
    chosen.sort(key=lambda k: -ids_by[k]["final_score"])
    ordered = []                                           # each dependency before its project
    def place(k):
        if k in ordered: return
        for d, _ in ids_by[k].deps:
            if d in chosen: place(d)
        ordered.append(k)
    for k in chosen: place(k)
    return ordered, sum(ids_by[k]["estimated_cost_calc"] for k in ordered)

def plan_summary(ids, ids_by, budget):
    by_cls = {cls: sum(1 for k in ids if ids_by[k]["priority_class"] == cls) for cls in reversed(CLASSES)}
    spent = sum(ids_by[k]["estimated_cost_calc"] for k in ids)
    return dict(selected=ids, count=len(ids), spent=spent, remaining=budget - spent,
                total_score=round(sum(ids_by[k]["final_score"] for k in ids), 2), by_class=by_cls)

def evaluate(assets, config):
    ids_by = {a["asset_id"]: a for a in assets}
    weight_log = []
    gov_weights = {}
    for a in assets:
        a.init_outputs()
        g = a["governorate"]
        if g not in gov_weights:
            gov_weights[g] = load_weights(config, g, weight_log)
        a["weights"], note = gov_weights[g]
        run_phase(a, 0)                       # SS0 Screening
        fire_p(a, "R02", note)
        if "رُفضت" in note:
            fire_p(a, "R03", note)
        if a["damage_level"] == "intact":      # R04: excluded, no further phases
            continue
        run_phase(a, 1)                       # SS1 Classification
        run_phase(a, 2)                       # SS2 Safety, Constraints & Cost

    # R49: utility inherits importance of the critical facility that depends on it
    for a in assets:
        u = a.get("depends_on_utility_id")
        if a.get("criticality") == "critical" and u in ids_by and ids_by[u]["damage_level"] != "intact":
            ut = ids_by[u]
            imp = K1[a["asset_type"]][0]
            ut["inherited_importance"] = max(ut["inherited_importance"], imp)
            a.deps.append((u, "إصلاح شبكة الخدمة المرتبطة أولاً"))
            a.recs.append(f"اربط المشروع بمشروع إصلاح {ut['name']} لأنه لن يعمل دونها")
            fire_p(ut, "R49", f"يرث أهمية {a['name']} ({imp})")
            fire_p(a, "R49", f"يعتمد على {ut['name']}")
    # R55: housing waits for a damaged water/sanitation asset in the same district
    for a in assets:
        if a["asset_type"] == "housing" and a["eligible_for_plan"]:
            for w in assets:
                if (w["asset_type"] in {"water_station", "sanitation"} and w["district"] == a["district"]
                        and w["damage_level"] in {"minor", "major", "destroyed"}):
                    a.deps.append((w["asset_id"], "مشروع المياه أو الصرف أولاً"))
                    fire_p(a, "R55", w["name"])

    normalize_c5(assets)
    score_assets(assets)                      # SS3 Priority Scoring (MCDA)

    # R54 / R56: dependencies and blocked projects
    for a in assets:
        if not a.deps or "final_score" not in a:
            continue
        fire_p(a, "R54", "، ".join(d for d, _ in a.deps))
        blockers = [(d, why) for d, why in a.deps
                    if d == "DEMINING" or (d in ids_by and ids_by[d]["damage_level"] != "intact")]
        if blockers and a.get("priority_class") in {"urgent", "high"}:
            names = ["إزالة الألغام" if d == "DEMINING" else ids_by[d]["name"] for d, _ in blockers]
            a.recs.append("ابدأ أولاً بـ: " + "، ".join(names) + " (المشروع محجوب بها)")
            fire_p(a, "R56", "، ".join(names))
    # R20: rubble blocking a road gets the road's class
    for a in assets:
        r = a.get("rubble_blocks_road_id")
        if r in ids_by and "priority_class" in ids_by[r]:
            a.recs.append(f"إزالة أنقاض هذا المبنى بأولوية الطريق «{ids_by[r]['name']}» ({CLASS_AR[ids_by[r]['priority_class']]})")

    for a in assets:
        if a["damage_level"] == "intact":
            continue
        run_phase(a, 4)                       # SS4 Sequencing
        run_phase(a, 5)                       # SS5 Decision & Alerts
    # ----- SSP Portfolio: sensitivity, budget, sector gaps -----
    sensitivity(assets)

    # R59 budget
    budget = config["budget_usd"]
    greedy, spent = greedy_select(assets, budget, ids_by)
    knap = knapsack_select(assets, budget)
    optimal, _ = optimal_select(assets, budget, ids_by)
    method = config.get("budget_method", "optimal")
    plan = {"optimal": optimal, "greedy": greedy, "knapsack": knap}[method]
    for a in assets:
        if a["asset_id"] in plan:
            fire_p(a, "R59", f"مختار ضمن الميزانية ({method})")
    plans = {m: plan_summary(ids, ids_by, budget) for m, ids in
             (("optimal", optimal), ("greedy", greedy), ("knapsack", knap))}

    # R64: sector funding gap
    sector_of = config["sector_of_type"]
    dmg = {}
    for a in assets:
        if "final_score" in a:
            s = sector_of.get(a["asset_type"], "other")
            dmg[s] = dmg.get(s, 0) + a["estimated_cost_calc"]
    tot = sum(dmg.values()) or 1
    gaps = []
    for s, share_budget in config["sector_budget_share_pct"].items():
        share_dmg = 100 * dmg.get(s, 0) / tot
        gap = round(share_dmg - share_budget, 1)
        gaps.append(dict(sector=s, damage_share=round(share_dmg, 1), budget_share=share_budget, gap=gap,
                         rule="R64" if gap > 15 else ""))
    return dict(weights=weight_log, budget=budget, method=method, plan=plan, plans=plans,
                greedy=greedy, greedy_spent=spent, knapsack=knap, gaps=gaps)

# ---------------------------------------------------------------------------
def load_assets(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [Asset({k: v.strip() for k, v in r.items() if v is not None and v.strip() != ""}) for r in rows]

DEFAULT_CONFIG = {
    "budget_usd": 5_000_000,
    "governorates": {
        "Aleppo": {"profile": "heavily_destroyed",
                   # planner's pairwise comparisons C1..C6 (consistent example)
                   "ahp_matrix": [[1, 1, 2, 2, 3, 5], [1, 1, 2, 2, 3, 5], [1/2, 1/2, 1, 1, 2, 4],
                                  [1/2, 1/2, 1, 1, 2, 4], [1/3, 1/3, 1/2, 1/2, 1, 2], [1/5, 1/5, 1/4, 1/4, 1/2, 1]]},
        "Homs": {"profile": "heavily_destroyed",
                 # inconsistent on purpose (C1>C2>C3 but C3>C1) to show R03
                 "ahp_matrix": [[1, 3, 1/5, 2, 3, 5], [1/3, 1, 3, 2, 3, 5], [5, 1/3, 1, 2, 2, 4],
                                [1/2, 1/2, 1/2, 1, 2, 4], [1/3, 1/3, 1/2, 1/2, 1, 2], [1/5, 1/5, 1/4, 1/4, 1/2, 1]]},
        "Rural Damascus": {"profile": "rural"},
        "Hama": {"profile": "return"},
        "Damascus": {"profile": "heavily_destroyed"},
    },
    "sector_of_type": {"hospital": "health", "health_center": "health", "school": "education",
                       "water_station": "water", "sanitation": "water", "power_station": "power",
                       "main_road": "roads", "secondary_road": "roads", "bridge": "roads",
                       "housing": "housing", "bakery": "food"},
    "sector_budget_share_pct": {"health": 25, "education": 15, "water": 15, "power": 10,
                                "roads": 20, "housing": 10, "food": 5},
}

# ---------------------------------------------------------------------------
# Helpers for trying the system by hand
# ---------------------------------------------------------------------------
DEFAULTS = dict(setting="urban", ai_confidence="0.85", image_resolution_m="0.5", image_age_months="6",
                admin_approval_status="approved", boq_stage="preliminary", price_age_months="2",
                hazard_status="none", security_risk_input="low", access_status="passable",
                construction="concrete", floors="1", footprint_m2="500", population_served="1000",
                governorate="Aleppo", district="D1")

def new_asset(**facts):
    """Create one asset from keyword facts; missing facts take DEFAULTS."""
    d = dict(DEFAULTS)
    d.update({k: str(v) for k, v in facts.items()})
    d.setdefault("asset_id", "X1"); d.setdefault("name", d["asset_id"])
    return Asset(d)

def fresh(assets):
    """New copies of the assets with only their original input facts (to rerun)."""
    return [Asset(a.inputs) for a in assets]

def run(assets, config=None):
    """Run the whole system on a list of assets and return the portfolio summary."""
    return evaluate(assets, config or DEFAULT_CONFIG)

CLASS_AR_ = {"urgent": "عاجل", "high": "مرتفع", "medium": "متوسط", "low": "منخفض"}

def print_result(a):
    """Print the decision and its explanation for one asset."""
    print("=" * 70)
    print(f"{a['asset_id']} | {a['name']} | {a['asset_type']} | {a['governorate']} | ضرر: {a['damage_level']}")
    if "final_score" in a:
        print(f"الدرجة الأساسية {a['base_score']} + الإضافات {a['boost_total']} = الدرجة النهائية {a['final_score']}"
              f"  →  الفئة: {CLASS_AR_[a['priority_class']]}")
        print("المساهمات:", ", ".join(f"{c}={a['C'][c]:g}×{a['weights'][i]:g}%" for i, c in enumerate(CRITERIA)))
        if a.get("estimated_cost_calc"):
            print("التكلفة (متفائل / مرجّح / مرتفع المخاطر):", a["cost_scenarios"])
    elif a["damage_level"] == "intact":
        print("مستبعد: سليم ظاهرياً")
    else:
        print("غير مؤهل للدخول في الخطة (لم يُعتمد)")
    print("القواعد التي طُبّقت، حسب النظام الفرعي:")
    for ss in [0, 1, 2, "P", 3, 4, 5]:
        fired = [f for f in a.fired if subsystem_of(f[0]) == ss]
        if not fired:
            continue
        info = PORTFOLIO if ss == "P" else SUBSYSTEMS[ss]
        print(f"  [{info['code']}] {info['name_ar']}")
        for rid, name, ex, note in fired:
            print(f"     {rid:<4} {name}  [{ex}]" + (f"  → {note}" if note else ""))
    for label, items in (("المهام", a.tasks), ("التوصيات", a.recs), ("التحذيرات", a.warnings)):
        for x in items:
            print(f"   {label}: {x}")
    if a.get("ready_for_funding"):
        print("   ✔ جاهز للبدء")

def print_subsystems():
    """Print every subsystem with its rules, in the order the engine tries them."""
    for ph in range(6):
        ss = SUBSYSTEMS[ph]
        print("=" * 70)
        print(f"{ss['code']}  {ss['name']} — {ss['name_ar']}")
        print(f"     السؤال: {ss['question']}")
        print(f"     المخرجات: {ss['output']}")
        for r in agenda(ph):
            sal = f"  (salience={r.salience})" if r.salience else ""
            print(f"     {r.rid:<4} {r.name}  [{r.experts}]{sal}")
        for rid, (name, ex, ssn, when) in PORTFOLIO_RULES.items():
            if ssn == ph:
                print(f"     {rid:<4} {name}  [{ex}]  — قاعدة محفظة، تعمل {when}")
    print("=" * 70)
    print(f"{PORTFOLIO['code']}  {PORTFOLIO['name']} — {PORTFOLIO['name_ar']}")
    print(f"     السؤال: {PORTFOLIO['question']}")
    print(f"     المخرجات: {PORTFOLIO['output']}")
    for rid, (name, ex, ssn, when) in PORTFOLIO_RULES.items():
        if ssn == "P":
            print(f"     {rid:<4} {name}  [{ex}]  — تعمل {when}")
    n = len(RULES) + len(PORTFOLIO_RULES)
    print("=" * 70)
    print(f"المجموع: {n} قاعدة ({len(RULES)} على مستوى الأصل + {len(PORTFOLIO_RULES)} على مستوى المحفظة)")

def print_ranking(assets, summary=None):
    ranked = sorted([a for a in assets if "final_score" in a], key=lambda a: a["final_score"], reverse=True)
    print(f"{'#':>2}  {'id':<5} {'score':>7}  {'class':<7} name")
    for i, a in enumerate(ranked, 1):
        print(f"{i:>2}  {a['asset_id']:<5} {a['final_score']:>7}  {CLASS_AR_[a['priority_class']]:<7} {a['name']}")
    if summary:
        print(f"\nخطة الميزانية المعتمدة ({summary['method']}):", summary["plan"])
        for m, p in summary["plans"].items():
            print(f"   {m:<9} {p['count']:>2} مشاريع  {p['spent']:>12,} $  مجموع الدرجات {p['total_score']:>7}  حسب الفئة {p['by_class']}")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "sample_assets.csv"
    assets = load_assets(path)
    summary = evaluate(assets, DEFAULT_CONFIG)
    ranked = sorted([a for a in assets if "final_score" in a], key=lambda a: a["final_score"], reverse=True)
    print(f"{'#':>2} {'id':<5} {'final':>6} {'class':<8} name")
    for i, a in enumerate(ranked, 1):
        print(f"{i:>2} {a['asset_id']:<5} {a['final_score']:>6} {a['priority_class']:<8} {a['name']}")
    for m, p in summary["plans"].items():
        print(m, p["selected"], p["spent"], p["total_score"], p["by_class"])
