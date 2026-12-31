"""
Create imar.db and fill it with sample projects (fictional test data).

    python scripts/seed_db.py          # create if missing
    python scripts/seed_db.py --reset  # delete and recreate
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import db  # noqa: E402

PROJECTS = [
    # name, governorate, description, default budget, default weight profile
    ("إعادة إعمار حلب (تجريبي)", "Aleppo", "مشفى وطريقه ومحطة كهرباء وفرن، ومشفى بانتظار الاعتماد", 5_000_000, "heavily_destroyed"),
    ("إعادة إعمار حمص (تجريبي)", "Homs", "مدرسة سليمة ظاهرياً، مبنى سكني مدمّر، مركز صحي", 2_000_000, "heavily_destroyed"),
    ("ريف دمشق (تجريبي)", "Rural Damascus", "مدرسة على خط تماس، طريق فرعي، سكن في منطقة مهجورة، صور Sentinel-2", 1_500_000, "rural"),
    ("حماة (تجريبي)", "Hama", "محطة مياه (إنجاز سريع)، مجمع سكني، مشفى يعمل جزئياً", 3_000_000, "return"),
    ("دمشق (تجريبي)", "Damascus", "بيت تراثي بملكية متنازع عليها، مدرسة لها بديل قريب", 1_000_000, "heavily_destroyed"),
]

def main():
    if "--reset" in sys.argv and db.DB_PATH.exists():
        db.DB_PATH.unlink()
    db.init_db()
    if db.list_projects():
        print("imar.db already has projects (use --reset to recreate)")
        return
    rows = list(csv.DictReader(open(Path(__file__).resolve().parent.parent / "data" / "seed_assets.csv",
                                    encoding="utf-8")))
    for name, gov, desc, budget, profile in PROJECTS:
        pid = db.add_project(name, gov, desc, budget, profile)
        for r in rows:
            if r["governorate"] == gov:
                db.add_asset(pid, r)
    for p in db.list_projects():
        print(f"project {p['id']}: {p['name']}  assets={p['n_assets']} approved={p['n_approved']}")

if __name__ == "__main__":
    main()
