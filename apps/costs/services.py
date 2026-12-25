"""Read-only estimates using the latest available material snapshots."""
from decimal import Decimal, ROUND_HALF_UP

from .models import MaterialPrice


FACTORS = dict(intact=Decimal("0"), minor=Decimal("0.15"),
               major=Decimal("0.45"), destroyed=Decimal("0.85"))
UNITS = {"أسمنت": "طن", "حديد": "طن", "رمل": "م³", "حصى": "م³", "طوب": "وحدة", "عمالة": "ساعة"}


def estimate_cost(asset):
    result = {"items": [], "total_cost": Decimal("0"), "confidence": "low"}
    factor = FACTORS.get(asset.damage_level)
    if factor is None:
        return result

    # PostgreSQL DISTINCT ON selects one row per material, with a stable tie break.
    snapshots = MaterialPrice.objects.filter(
        material_name__in=[*UNITS, "حديد تسليح"]
    ).order_by("material_name", "-snapshot_timestamp", "-pk").distinct("material_name")
    latest = {}
    for price in snapshots:
        name = "حديد" if price.material_name == "حديد تسليح" else price.material_name
        if name not in latest or price.snapshot_timestamp > latest[name].snapshot_timestamp:
            latest[name] = price

    for name, unit in UNITS.items():
        price = latest.get(name)
        if price is None:
            continue
        coefficient = price.engineering_coefficient
        quantity = asset.area_sqm * factor * (coefficient if coefficient is not None else 1)
        total = (quantity * price.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result["items"].append(dict(material=name, quantity=quantity, unit=unit,
                                    unit_price=price.unit_price, total=total))
        result["total_cost"] += total

    # Confidence describes coverage of the price list, independent of AI confidence.
    if len(latest) == len(UNITS):
        result["confidence"] = "high"
    elif len(latest) >= 3:
        result["confidence"] = "medium"
    return result
