"""
واجهة البرمجة — the HTTP API the frontend talks to.

Run (from the backend folder):
    uvicorn app.main:app --reload
Then open http://127.0.0.1:8000/docs to see and try every endpoint (Swagger).

Main flow for the frontend
    1. GET  /projects                 → fill the project dropdown
    2. GET  /projects/{id}            → show the project summary under the dropdown
    3. GET  /meta                     → weight profiles, criteria, AHP scale, budget methods
    4. POST /ahp/check                → (optional) live check of the planner's AHP answers
    5. POST /projects/{id}/run        → the "Run expert system" button; returns all results
    6. GET  /runs?project_id={id}     → history of previous runs (audit trail)
       GET  /runs/{run_id}            → open an old run again
"""
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import db, service

app = FastAPI(
    title="I'mar Expert System API",
    description="منصة إعمار — واجهة برمجة النظام الخبير لترتيب أولويات إعادة الإعمار",
    version="0.3",
)

# allow the frontend dev server (React/Vite) to call this API from the browser
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    db.init_db()


# ------------------------------------------------------------------ models
class Weights(BaseModel):
    mode: Literal["profile", "ahp", "direct"] = "profile"
    profile: Optional[str] = Field(None, examples=["heavily_destroyed"],
                                   description="heavily_destroyed | rural | return (mode=profile)")
    matrix: Optional[List[List[float]]] = Field(None, description="6×6 AHP comparison matrix (mode=ahp)")
    values: Optional[List[float]] = Field(None, examples=[[25, 25, 20, 15, 10, 5]],
                                          description="6 weights C1..C6 that sum to 100 (mode=direct)")


class RunSettings(BaseModel):
    budget_usd: Optional[float] = Field(None, examples=[5000000], description="empty = project's default budget")
    weights: Optional[Weights] = Field(None, description="empty = project's default profile")
    budget_method: Literal["optimal", "greedy", "knapsack"] = "optimal"
    run_by: Optional[str] = Field(None, examples=["planner@imar"], description="who pressed Run (audit trail)")


class AHPMatrix(BaseModel):
    matrix: List[List[float]]


# ---------------------------------------------------------------- endpoints
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/meta")
def meta():
    return service.meta()


@app.get("/projects")
def projects():
    return db.list_projects()


@app.get("/projects/{project_id}")
def project(project_id: int):
    p = db.get_project(project_id)
    if not p:
        raise HTTPException(404, f"لا يوجد مشروع برقم {project_id}")
    return p


@app.get("/projects/{project_id}/assets")
def project_assets(project_id: int):
    if not db.get_project(project_id):
        raise HTTPException(404, f"لا يوجد مشروع برقم {project_id}")
    return db.get_asset_facts(project_id)


@app.post("/ahp/check")
def ahp_check(body: AHPMatrix):
    try:
        return service.ahp_check(body.matrix)
    except service.SettingsError as e:
        raise HTTPException(422, str(e))


@app.post("/projects/{project_id}/run")
def run(project_id: int, settings: RunSettings):
    try:
        return service.run_project(project_id, settings.model_dump(exclude_none=True))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (service.SettingsError, ValueError) as e:
        raise HTTPException(422, str(e))


@app.get("/runs")
def runs(project_id: Optional[int] = None):
    return db.list_runs(project_id)


@app.get("/runs/{run_id}")
def run_detail(run_id: int):
    r = db.get_run(run_id)
    if not r:
        raise HTTPException(404, f"لا يوجد تشغيل برقم {run_id}")
    return r
