# منصة إعمار — Backend النظام الخبير (v0.3)

خادم (API) بلغة Python يشغّل النظام الخبير لترتيب أولويات إعادة الإعمار، لتتصل به واجهة المستخدم (Frontend).

> البيانات في `data/seed_assets.csv` تجريبية ومختلَقة لاختبار المنطق، وليست تقييماً لمبانٍ حقيقية.

---

## 1) التشغيل على الماك (أول مرة)

افتحي Terminal داخل مجلد `backend`:

```bash
cd backend
python3 -m venv .venv            # بيئة Python خاصة بالمشروع
source .venv/bin/activate        # تفعيلها (كل مرة تفتحي Terminal جديد)
pip install -r requirements.txt  # تنصيب المكتبات
python scripts/seed_db.py        # إنشاء قاعدة البيانات imar.db مع 5 مشاريع تجريبية
uvicorn app.main:app --reload    # تشغيل الخادم
```

ثم افتحي في المتصفح: **http://127.0.0.1:8000/docs**
هذه صفحة Swagger: فيها كل العناوين، ويمكن تجربة كل عنوان بزر **Try it out**.

المرات التالية تكفي هذه الأوامر:

```bash
cd backend && source .venv/bin/activate && uvicorn app.main:app --reload
```

لإعادة قاعدة البيانات من البداية: `python scripts/seed_db.py --reset`

---

## 2) كيف يستخدم المخطط الواجهة (المنطق)

1. **يختار المشروع** من قائمة منسدلة ← `GET /projects`
   - تحتها يظهر ملخص: عدد المباني، المعتمد منها، والمنتظر اعتماده.
2. **يضبط الإعدادات** (اختياري؛ إن تركها تُستخدم القيم الافتراضية للمشروع):
   - **الأوزان:** ملف جاهز، أو مقارنات AHP (تُفحص فوراً عبر `POST /ahp/check`)، أو 6 أوزان مباشرة مجموعها 100.
   - **الميزانية** بالدولار.
3. **يضغط «تشغيل النظام الخبير»** ← `POST /projects/{id}/run`
4. **تظهر النتائج:** جدول الترتيب، خطة الميزانية، فجوات التمويل، التحذيرات. وعند الضغط على أي مبنى يظهر تفسير القرار مقسوماً حسب الأنظمة الفرعية SS0–SS5.
5. **كل تشغيل يُحفظ** (من شغّل، متى، بأي إعدادات، النتائج) ← `GET /runs`، وهذا هو سجل التدقيق ومقارنة السيناريوهات.

معلومات المباني نفسها لا يدخلها المخطط في هذه الشاشة؛ هي مخزنة في قاعدة البيانات (تأتي من نموذج الذكاء الاصطناعي والمهندس والفريق الميداني).

---

## 3) العناوين (API) — for the frontend

| Method | URL | Use in the UI |
|---|---|---|
| GET | `/projects` | project dropdown (id, name, governorate, n_assets, n_approved, n_pending, default_budget, default_profile, last_run) |
| GET | `/projects/{id}` | project summary card |
| GET | `/projects/{id}/assets` | (optional) table of the project's assets and their facts |
| GET | `/meta` | weight profiles, criteria names, AHP scale, budget methods, priority classes, subsystems |
| POST | `/ahp/check` | live AHP check while the planner fills the comparisons |
| POST | `/projects/{id}/run` | **Run button** → all results |
| GET | `/runs?project_id={id}` | run history |
| GET | `/runs/{run_id}` | open a saved run |

### Request: `POST /projects/{id}/run`

All fields are optional. Empty body `{}` = the project's defaults.

```json
{
  "budget_usd": 5000000,
  "weights": { "mode": "profile", "profile": "heavily_destroyed" },
  "budget_method": "optimal",
  "run_by": "planner@imar"
}
```

`weights` can be one of:

```json
{ "mode": "profile", "profile": "heavily_destroyed" }      // or "rural" or "return"
{ "mode": "direct",  "values": [25, 25, 20, 15, 10, 5] }    // C1..C6, sum = 100
{ "mode": "ahp",     "matrix": [[1,1,2,2,3,5], [1,1,2,2,3,5], [0.5,0.5,1,1,2,4],
                                [0.5,0.5,1,1,2,4], [0.333,0.333,0.5,0.5,1,2], [0.2,0.2,0.25,0.25,0.5,1]] }
```

`budget_method`: `optimal` (default, recommended) | `greedy` | `knapsack`. The response always includes all three in `budget.comparison`.

### Errors

- **404:** the project does not exist.
- **422:** the settings are not valid. For example: weights do not sum to 100, an AHP matrix with CR ≥ 0.1, or a budget ≤ 0. The message is in Arabic in `detail`, and the frontend can show it to the planner as it is.

### Response (shortened example)

```json
{
  "run_id": 1,
  "project": {
    "id": 4,
    "name": "حماة (تجريبي)",
    "governorate": "Hama"
  },
  "summary": {
    "n_assets": 3,
    "n_ranked": 3,
    "n_unscored": 0,
    "by_class": {
      "urgent": 2,
      "high": 0,
      "medium": 1,
      "low": 0
    },
    "n_ready": 1,
    "max_rank_change_under_sensitivity": 0
  },
  "budget": {
    "budget_usd": 3000000.0,
    "method": "optimal",
    "method_ar": "البرمجة الخطية الصحيحة (الأفضل)",
    "plan": {
      "selected": [
        "A17",
        "A09",
        "A10"
      ],
      "count": 3,
      "spent": 1722000,
      "remaining": 1278000.0,
      "total_score": 213.07,
      "by_class": {
        "urgent": 2,
        "high": 0,
        "medium": 1,
        "low": 0
      }
    }
  },
  "assets": [
    {
      "rank": 2,
      "asset_id": "A09",
      "name": "محطة مياه (ح)",
      "asset_type": "water_station",
      "damage_level": "minor",
      "final_score": 76.0,
      "base_score": 71.0,
      "boost_total": 5,
      "priority_class": "urgent",
      "priority_class_ar": "عاجل",
      "status": "ready",
      "status_ar": "جاهز للبدء",
      "ready_for_funding": true,
      "in_budget_plan": true,
      "cost_likely_usd": 27000,
      "criteria": {
        "C1": 30,
        "C2": 100,
        "C3": 15,
        "C4": 75,
        "C5": 100.0,
        "C6": 75
      },
      "contributions": {
        "C1": 4.5,
        "C2": 20.0,
        "C3": 1.5,
        "C4": 26.25,
        "C5": 15.0,
        "C6": 3.75
      },
      "boosts": [
        {
          "rule": "R48",
          "points": 5,
          "reason": "إنجاز سريع"
        }
      ],
      "recommendations": [
        "جاهز للبدء: أولوية عاجلة ومعتمد وآمن وتكلفته موثوقة",
        "إنجاز سريع: ضرر طفيف وتكلفة منخفضة ونفع واسع، يُوصى بالبدء به"
      ],
      "warnings": [],
      "rules_by_subsystem": [
        {
          "code": "SS0",
          "name": "Screening",
          "name_ar": "نظام الفحص الأولي",
          "rules": [
            {
              "id": "R01",
              "name": "القيم الابتدائية",
              "experts": "DATA",
              "note": ""
            },
            {
              "id": "R06",
              "name": "الأهلية للدخول في الخطة",
              "experts": "DATA",
              "note": ""
            },
            {
              "id": "R02",
              "name": "تحميل أوزان المدينة",
              "experts": "UP",
              "note": "الملف الافتراضي «return»"
            }
          ]
        },
        {
          "code": "SS1",
          "name": "Classification",
          "name_ar": "نظام التصنيف وتفسير الضرر",
          "rules": [
            {
              "id": "R07",
              "name": "المرافق الحيوية",
              "experts": "UP, PS",
              "note": ""
            },
            {
              "id": "R15",
              "name": "ضرر طفيف",
              "experts": "CE",
              "note": ""
            }
          ]
        },
        "..."
      ]
    },
    "..."
  ],
  "sector_gaps": [
    {
      "sector": "health",
      "damage_share": 70.6,
      "budget_share": 25,
      "gap": 45.6,
      "rule": "R64"
    },
    "..."
  ]
}
```

Main fields of each item in `assets`:

| Field | Meaning |
|---|---|
| `rank` | position in the ranking (`null` = not ranked) |
| `final_score`, `priority_class_ar` | score and class (عاجل / مرتفع / متوسط / منخفض) |
| `status`, `status_ar` | `ready` \| `waiting` \| `remote_only` \| `excluded` \| `not_eligible` |
| `in_budget_plan` | selected in the budget plan |
| `criteria`, `contributions`, `boosts` | why the score is what it is (for a bar chart) |
| `tasks`, `recommendations`, `warnings` | text to show as lists |
| `rules_by_subsystem` | the decision explanation, grouped by subsystem |
| `dependencies` | projects that must come first |

### fetch example (JavaScript)

```js
const API = "http://127.0.0.1:8000";
const projects = await (await fetch(`${API}/projects`)).json();

const res = await fetch(`${API}/projects/${projectId}/run`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ budget_usd: 5000000, weights: { mode: "profile", profile: "rural" } }),
});
if (!res.ok) alert((await res.json()).detail);   // Arabic message for the planner
else showResults(await res.json());
```

CORS is open for `localhost:5173` (Vite) and `localhost:3000`. To add another port, edit `allow_origins` in `app/main.py`.

---

## 4) هيكل المجلد

```
backend/
├── app/
│   ├── main.py        ← العناوين (API) فقط
│   ├── service.py     ← فحص الإعدادات، تشغيل النظام الخبير، تجهيز النتائج JSON
│   └── db.py          ← قاعدة البيانات SQLite (كل جمل SQL هنا فقط)
├── expert_system/
│   └── imar_expert_system.py   ← النظام الخبير: 66 قاعدة في 6 أنظمة فرعية + المحفظة
├── data/seed_assets.csv        ← المباني التجريبية
├── scripts/seed_db.py          ← إنشاء قاعدة البيانات
└── requirements.txt
```

### الانتقال لاحقاً إلى PostgreSQL

كل التعامل مع قاعدة البيانات موجود في `app/db.py` فقط. إعادة كتابة هذا الملف بمكتبة psycopg تكفي، دون أي تغيير في النظام الخبير أو العناوين.

---

## 5) الرفع على GitHub

```bash
cd imar-platform           # المجلد الرئيسي (فيه backend و .gitignore)
git init
git add .
git commit -m "Expert system backend v0.3"
git branch -M main
git remote add origin https://github.com/<اسم-الحساب>/imar-platform.git
git push -u origin main
```

ملف `imar.db` لا يُرفع (موجود في `.gitignore`). صديقتك تنشئه عندها بالأمر `python scripts/seed_db.py`.
