"""Read-only, engineer-scoped data for assistant replies and charts."""
import re

from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.db.models.functions import TruncDay, TruncMonth

from apps.costs.models import MaterialPrice, ReconstructionProject
from apps.geoassets.models import AdminBoundary, RoadSegment, SpatialAsset, VitalFacility
from .models import FieldTask, ProcessingJob, RegionDamageReport, SecurityHazard, SmartNotification
from .permissions import field_task_scope


def normalize(text):
    text = re.sub(r"[ً-ْـ]", "", text.lower())
    return text.translate(str.maketrans("أإآةى", "اااهي"))


def matches(text, pattern):
    return re.search(pattern, text) is not None


def chart_type(text):
    for kind, pattern in [
        ("donut", r"حلقي|حلقه|دونات|دونت|doughnut|donut"),
        ("pie", r"دائري|دايري|دائره|دايره|pie"),
        ("line", r"خطي(?!ط)|خطوط|line\b"),
        ("area", r"مساحي|area\b"),
        ("bar", r"اعمد|عمدان|عمود|شريط|bar\b"),
    ]:
        if matches(text, pattern):
            return kind
    if matches(text, r"مخطط|رسم|بياني|غرافيك|تشارت|شارت|chart|graph|ارسم|منحني"):
        return "bar"


def topics(text):
    found = []
    if matches(text, r"ماد[هت]|مواد|اسعار|مخزون"):
        found.append("stock" if "مخزون" in text else "prices")
    elif matches(text, r"تكلف|تكاليف|ميزاني|موازن|budget|cost"):
        found.append("budget")
    elif matches(text, r"مشروع|مشاريع|(?<!م)خطط|project"):
        found.append("projects")
    if matches(text, r"مهام|مهمه|مهمات|مهماتي|task"):
        found.append("priority" if "اولوي" in text else "tasks")
    if matches(text, r"اشعار|تنبيه|تنبيهات|notification"):
        found.append("notifications")
    if matches(text, r"معالجه|processing"):
        found.append("jobs")
    elif matches(text, r"تقارير|تقرير مرسل"):
        found.append("reports")
    elif matches(text, r"مراجع|اعتماد التقييم"):
        found.append("reviews")
    elif matches(text, r"اضرار|ضرر|متضرر|دمار|مدمر|مباني|مبني|ابنيه|اصول|تقييم|damage|building"):
        found.append("regions" if matches(text, r"مناطق|المحافظات|حسب المنطقه") else "damage")
    if matches(text, r"خطر|مخاطر|اخطار|hazard"):
        found.append("hazards")
    if matches(text, r"مرافق|منشات|مدارس|مشافي|مستشفي|مستشفيات|facilit"):
        found.append("facilities")
    if matches(text, r"طرق|طريق|road"):
        found.append("roads")
    if not found and matches(text, r"اعلي اولويه|اولويات المهام"):
        found.append("priority")
    if not found and matches(text, r"ماذا يحدث|احدث النشاطات|اخر المستجدات|نشاط|اخر التحديثات|شو عم يصير|activity"):
        found.append("activity")
    if not found and matches(text, r"المنصه|ملخص|نظره عامه|وضع المنصه|احصائي|شو عم يصير|overview"):
        found.append("overview")
    return found


def grouped(qs, field, labels):
    counts = dict(qs.values_list(field).annotate(n=Count("pk")))
    result = {label: counts.pop(key, 0) for key, label in labels.items()}
    if counts:
        result["غير مصنّف"] = sum(counts.values())
    return result


def region_filter(text):
    # Include descendants of a matching district or governorate.
    names = AdminBoundary.objects.values_list("governorate_district", flat=True).distinct()
    matched = [name for name in names if name and
               re.search(r"(?<!\w)" + re.escape(normalize(name)) + r"(?!\w)", text)]
    if not matched:
        return None
    name = max(matched, key=len)
    return name, AdminBoundary.objects.filter(
        Q(governorate_district=name) | Q(parent__governorate_district=name)
        | Q(parent__parent__governorate_district=name)
    ).values("pk")


def read_metric(user, topic, text):
    projects = ReconstructionProject.objects.filter(
        assigned_engineer=user, status__in=("final_approved", "pending_analysis"))
    tasks = FieldTask.objects.filter(field_task_scope(user))
    notices = SmartNotification.objects.filter(recipient=user)
    assets = SpatialAsset.objects.all()
    facilities = VitalFacility.objects.all()
    roads = RoadSegment.objects.all()
    reports = RegionDamageReport.objects.filter(sender=user)
    suffix = ""
    if topic in {"projects", "budget", "tasks", "priority", "damage", "reviews",
                 "facilities", "roads", "reports", "regions"}:
        scope = region_filter(text)
        if scope:
            name, ids = scope
            suffix = " في " + name
            projects = projects.filter(p_code__in=ids)
            tasks = tasks.filter(asset__p_code__in=ids)
            assets = assets.filter(p_code__in=ids)
            facilities = facilities.filter(p_code__in=ids)
            roads = roads.filter(p_code__in=ids)
            reports = reports.filter(region__in=ids)

    def report(title, values, note="", total=True):
        title += suffix
        if not values:
            return dict(title=title, rows=[], summary=note or "لا توجد بيانات مسجّلة لهذا الطلب.")
        rows = [dict(label=k, value=v) for k, v in values.items()]
        parts = [f"الإجمالي **{sum(values.values()):,}**"] if total else []
        parts.extend(f"{k} **{v:,}**" for k, v in values.items())
        if note:
            parts.append(note)
        return dict(title=title, rows=rows, summary=" · ".join(parts))

    active = matches(text, r"نشط|فعال|active")
    if active:
        projects = projects.filter(status="final_approved")
    dated = {
        "tasks": (tasks, "المهام"), "notifications": (notices, "الإشعارات"),
        "reports": (reports, "التقارير المرسلة"), "projects": (projects, "المشاريع المسندة"),
        "jobs": (ProcessingJob.objects.all(), "عمليات المعالجة"),
    }
    if topic == "activity":
        # Only timestamps and category names from visible records, never raw audit logs.
        events = []
        for qs, label in dated.values():
            times = qs.filter(created_at__isnull=False).order_by("-created_at").values_list("created_at", flat=True)
            events.extend((timestamp, label) for timestamp in times[:20])
        recent = sorted(events, reverse=True)[:20]
        values = {}
        for _, label in recent:
            values[label] = values.get(label, 0) + 1
        note = ""
        if recent:
            latest = timezone.localtime(recent[0][0]) if timezone.is_aware(recent[0][0]) else recent[0][0]
            note = f"آخر إضافة ضمن {recent[0][1]} بتاريخ {latest:%Y-%m-%d %H:%M} بتوقيت الخادم."
        return report("آخر 20 إضافة متاحة لك حسب الفئة", values, note)
    if topic in dated and matches(text, r"يومي|شهري|حسب الشهر|حسب اليوم|عبر الزمن|بمرور الوقت|monthly|daily"):
        qs, label = dated[topic]
        daily = matches(text, r"يومي|حسب اليوم|daily")
        period = TruncDay if daily else TruncMonth
        series = qs.filter(created_at__isnull=False).annotate(period=period("created_at")).values_list(
            "period").annotate(n=Count("pk")).order_by("-period")[:12]
        values = {date.strftime("%Y-%m-%d" if daily else "%Y-%m"): n for date, n in reversed(list(series))}
        return report(label + (" حسب اليوم" if daily else " حسب الشهر"), values,
                      "آخر 12 فترة مسجّلة بحسب تاريخ الإنشاء." if values else "")

    if topic == "overview":
        return report("ملخص المنصة ضمن صلاحياتك", {
            "المشاريع المسندة": projects.count(), "المهام الميدانية": tasks.count(),
            "إشعارات غير مقروءة": notices.filter(is_read=False).count(),
            "الأصول": assets.count(), "المرافق": facilities.count(),
            "مخاطر قائمة": SecurityHazard.objects.filter(is_cleared=False).count(),
            "التقارير المرسلة": reports.count(),
        }, total=False)
    if topic == "projects":
        labels = {"final_approved": "معتمد نهائياً"}
        if not active:
            labels["pending_analysis"] = "بانتظار التحليل"
        return report("مشاريعك النشطة (المعتمدة نهائياً)" if active else "المشاريع المسندة إليك",
                      grouped(projects, "status", labels))
    if topic == "budget":
        amounts = projects.values("status").annotate(amount=Sum("allocated_budget"))
        labels = {"final_approved": "معتمد نهائياً", "pending_analysis": "بانتظار التحليل"}
        return report("الميزانيات المخصصة لمشاريعك", {
            labels[row["status"]]: row["amount"] for row in amounts if row["amount"] is not None
        }, "المبالغ المسجّلة فقط، ولا تمثّل المصروف الفعلي." if projects.filter(
            allocated_budget__isnull=False).exists() else "لا توجد ميزانيات مسجّلة لمشاريعك.")
    if topic in ("tasks", "priority", "jobs"):
        if topic == "priority":
            return report("أولوية المهام الميدانية المتاحة لك", grouped(tasks, "priority", {
                "high": "عالية", "medium": "متوسطة", "low": "منخفضة"}))
        if topic == "jobs":
            return report("عمليات المعالجة", grouped(ProcessingJob.objects.all(), "status", {
                "pending": "انتظار", "running": "قيد التنفيذ", "completed": "مكتملة", "failed": "فشلت"}))
        return report("المهام الميدانية المتاحة لك", grouped(tasks, "status", {
            "pending": "معلقة", "in_progress": "قيد التنفيذ", "completed": "مكتملة"}))
    if topic == "notifications":
        return report("إشعاراتك", grouped(notices, "is_read", {False: "غير مقروءة", True: "مقروءة"}))
    if topic == "hazards":
        return report("المخاطر الأمنية", grouped(SecurityHazard.objects.all(), "is_cleared", {
            False: "قائمة", True: "تمت إزالتها"}))
    if topic == "reviews":
        return report("حالات مراجعة الأصول", grouped(assets, "status", {
            "pending": "بانتظار المراجعة", "approved": "معتمدة",
            "revision_requested": "طلب تعديل", "field_verification": "تحقق ميداني"}))
    if topic == "damage":
        values = grouped(assets, "damage_level", dict(SpatialAsset.DAMAGE_LEVELS))
        damaged = sum(values[label] for key, label in SpatialAsset.DAMAGE_LEVELS if key != "intact")
        assessed = sum(values.values()) - values.get("غير مصنّف", 0)
        note = f"المتضرر من المقيّم **{damaged:,}**" if assessed else "لا توجد تقييمات ضرر مسجّلة."
        return report("الأصول حسب مستوى الضرر", values, note)
    if topic == "facilities":
        return report("المرافق الحيوية", grouped(facilities, "facility_type", dict(VitalFacility.FACILITY_TYPES)))
    if topic in ("regions", "roads", "reports"):
        qs, field, title = {
            "regions": (assets.filter(damage_level__in=["minor", "major", "destroyed"]),
                        "p_code", "الأصول المتضررة"),
            "roads": (roads, "p_code", "مقاطع الطرق"),
            "reports": (reports, "region", "تقاريرك المرسلة"),
        }[topic]
        counts = qs.values_list(field + "__governorate_district").annotate(n=Count("pk")).order_by("-n", field + "__governorate_district")
        values = dict(counts[:10])
        rest = sum(n for _, n in counts[10:])
        if rest:
            values["باقي المناطق"] = rest
        return report(title + " حسب المنطقة", values)
    if topic in ("stock", "prices"):
        latest = MaterialPrice.objects.order_by("material_name", "unit", "-snapshot_timestamp", "-pk").distinct(
            "material_name", "unit")
        field = "stock" if topic == "stock" else "unit_price"
        values = {f"{name} ({unit})" if unit else name: value
                  for name, unit, value in latest.values_list("material_name", "unit", field)[:12]}
        return report("مخزون المواد" if topic == "stock" else "سعر وحدة المادة",
                      values, "أحدث قيمة لكل مادة ووحدة، حتى 12 صنفاً." if values else "", total=False)
    raise ValueError("Unsupported metric")


PLATFORM_PREFIX = "**من بيانات المنصة**"


def general_history(history):
    # Older clients may echo whole replies. Drop both sides of any local turn.
    result = []
    for turn in history:
        if turn["role"] == "model" and turn["content"].startswith(PLATFORM_PREFIX):
            if result and result[-1]["role"] == "user":
                result.pop()
        else:
            result.append(turn)
    return result


def supplied_chart(message, kind):
    """Render explicitly labelled values in the prompt without treating them as database facts."""
    pairs = re.findall(r"([^،,;؛:=\n]{1,60})\s*[:=]\s*(\d{1,15}(?:[.٫]\d{1,8})?)(?![\d.٫])", message)
    if len(pairs) < 2:
        return None
    if len(pairs) > 20:
        return {"source": "platform", "reply": "اختر حتى 20 قيمة للمخطط الواحد."}
    rows = [{"label": label.strip(), "value": float(value.replace("٫", "."))}
            for label, value in pairs if label.strip() and len(value) < 16]
    if len(rows) != len(pairs) or len({row["label"] for row in rows}) != len(rows):
        return {"source": "platform", "reply": "استخدم أسماء مختلفة وقيماً موجبة أو صفراً لكل فئة."}
    if not any(row["value"] for row in rows):
        return {"source": "platform", "reply": "جميع القيم صفر، لا توجد بيانات قابلة للرسم."}
    chart = dict(type=kind, title="قيم أدخلتها في المحادثة", rows=rows)
    return {"source": "platform", "reply": "رسمت القيم التي أرسلتها.", "charts": [chart], "context": message}


def platform_answer(user, message, context=""):
    text = normalize(message)
    kind = chart_type(text)
    if kind:
        supplied = supplied_chart(message, kind)
        if supplied:
            return supplied
    selected = topics(text)
    if not selected and context and (kind or matches(text, r"حلل|فسر|اشرح|غير شكل|حولها|غير النوع|شهري|يومي|حسب الحاله|حسب الاولويه")):
        if kind:
            supplied = supplied_chart(context, kind)
            if supplied:
                return supplied
        previous = normalize(context)
        if matches(text, r"شهري|يومي|حسب الحاله|حسب الاولويه"):
            previous = re.sub(r"شهري\w*|يومي\w*|حسب الحاله|حسب الاولويه", "", previous)
            previous = (previous + " " + text)[:4000]
        text = previous
        selected = topics(text)
        if not kind and "شكل" in message:
            kind = "pie"
    if not selected and matches(text, r"توصياتك|حاله المنصه"):
        text = 'ملخص المنصه'
        selected = ["overview"]
    if not selected:
        if kind:
            return {"source": "platform", "reply": "ما البيانات التي تريد رسمها؟ جرّب «ارسم المهام حسب الحالة» أو «مخطط دائري للأضرار»."}
        return None
    if len(selected) == 1 and not kind and matches(text, r"كيف |اشرح لي |لماذا ") and not matches(
            text, r"منص|لدينا|عندي|عنا|حالي|مسجل|مشاريعي|مهامي|بيانات|احصا"):
        return None
    metrics = [read_metric(user, topic, text) for topic in selected]
    reply = "\n\n".join(f"**{m['title']}**\n{m['summary']}" for m in metrics)
    charts = []
    if kind:
        for metric in metrics:
            rows = metric["rows"]
            if any(row["value"] for row in rows):
                charts.append(dict(type=kind, title=metric["title"], rows=rows))
            elif rows:
                reply += f"\nلا توجد قيم غير صفرية لرسم {metric['title']}."
    if matches(normalize(message), r"حلل|فسر|توصي|انصح|اقترح|استنتج"):
        for metric in metrics:
            rows = metric["rows"]
            if rows and metric["title"] != "ملخص المنصة ضمن صلاحياتك":
                largest = max(rows, key=lambda row: row["value"])
                if largest["value"] and sum(row["value"] == largest["value"] for row in rows) == 1:
                    reply += f"\nأعلى قيمة في {metric['title']} هي {largest['label']} ({largest['value']:,})."
        if "overview" in selected:
            reply += "\nابدأ بمراجعة المخاطر القائمة ثم المهام عالية الأولوية والإشعارات غير المقروءة."
    return {"reply": PLATFORM_PREFIX + "\n" + reply, "charts": charts, "source": "platform", "context": text}
