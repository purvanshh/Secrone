"""FastAPI backend + static dashboard.

Run locally:  uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import hashlib
import sys
import time
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drone_agent import agent, config, llm  # noqa: E402
from drone_agent.build import build_all, build_run  # noqa: E402
from drone_agent.evaluate import evaluate  # noqa: E402
from drone_agent.index import Index  # noqa: E402
from drone_agent.scenarios import SCENARIOS, build_frames  # noqa: E402

STATIC = Path(__file__).parent / "static"
FRAMES_DIR = config.DATA_DIR / "video" / "frames"

if config.DB_PATH.exists():
    config.DB_PATH.unlink()  # rebuilt from scratch on every boot (deterministic, ~100 ms)
INDEX = Index(config.DB_PATH)
t0 = time.time()
BUILT = build_all(INDEX)
print(f"[app] indexed runs {BUILT} in {time.time() - t0:.2f}s; LLM available={llm.available()}")
EVAL = evaluate()

app = FastAPI(title="Drone Security Analyst Agent")
FRAMES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/frames", StaticFiles(directory=FRAMES_DIR), name="frames")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _run_or_404(run_id: str) -> dict:
    r = INDEX.run(run_id)
    if not r:
        raise HTTPException(404, f"unknown run {run_id}")
    return r


@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "runs": len(INDEX.runs()), "llm": llm.available(), "llm_budget_ok": llm.budget_ok()}


@app.get("/api/runs")
def runs():
    return [r for r in INDEX.runs() if not r["run_id"].startswith("custom-")] + \
           [r for r in INDEX.runs() if r["run_id"].startswith("custom-")][-5:]


@app.get("/api/runs/{run_id}")
def run(run_id: str):
    return _run_or_404(run_id)


@app.get("/api/runs/{run_id}/frames")
def frames(run_id: str, start: str | None = None, end: str | None = None, zone: str | None = None):
    _run_or_404(run_id)
    return INDEX.frames(run_id, start=start, end=end, zone=zone, limit=2000)


@app.get("/api/runs/{run_id}/detections")
def detections(run_id: str, obj_type: str | None = None, color: str | None = None,
               make: str | None = None, subtype: str | None = None):
    _run_or_404(run_id)
    return INDEX.detections(run_id, obj_type=obj_type, color=color, make=make, subtype=subtype)


@app.get("/api/runs/{run_id}/entities")
def entities(run_id: str):
    _run_or_404(run_id)
    return INDEX.entities(run_id)


@app.get("/api/runs/{run_id}/alerts")
def alerts(run_id: str):
    _run_or_404(run_id)
    return INDEX.alerts(run_id)


@app.get("/api/runs/{run_id}/logs")
def logs(run_id: str):
    _run_or_404(run_id)
    return INDEX.logs(run_id)


@app.get("/api/runs/{run_id}/search")
def search(run_id: str, q: str):
    _run_or_404(run_id)
    return INDEX.search(run_id, q)


class AskBody(BaseModel):
    question: str
    history: list[dict] = []


@app.post("/api/runs/{run_id}/ask")
def ask(run_id: str, body: AskBody):
    _run_or_404(run_id)
    if not body.question.strip():
        raise HTTPException(400, "empty question")
    return agent.ask(INDEX, run_id, body.question[:500], body.history)


@app.get("/api/scenarios")
def scenarios():
    return [{"id": s.id, "name": s.name, "description": s.description, "script": s.script.strip(),
             "expected": s.expected, "notes": s.notes} for s in SCENARIOS]


class CustomBody(BaseModel):
    script: str
    name: str = "Custom feed"


@app.post("/api/custom")
def custom(body: CustomBody):
    lines = [l for l in body.script.strip().splitlines() if l.strip() and not l.strip().startswith("#")]
    if not lines:
        raise HTTPException(400, "empty feed")
    if len(lines) > 60:
        raise HTTPException(400, "max 60 frames per custom feed")
    try:
        frames = build_frames(body.script, date(2026, 12, 7))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"could not parse feed: {e}")
    run_id = "custom-" + hashlib.sha1(body.script.encode()).hexdigest()[:8]
    res = build_run(INDEX, run_id, body.name[:60] or "Custom feed", "custom", "Frames typed into the dashboard.", frames)
    return {"run_id": run_id, **res}


@app.get("/api/eval")
def eval_():
    return EVAL


@app.get("/api/config")
def cfg():
    return {"zones": config.ZONES, "after_hours": [config.AFTER_HOURS_START, config.AFTER_HOURS_END],
            "loiter_min": config.LOITER_MINUTES, "visit_gap_min": config.VISIT_GAP_MINUTES,
            "battery_warn": config.BATTERY_WARN_PCT, "wind_warn": config.WIND_WARN_MPS,
            "models": {"agent": config.AGENT_MODEL, "vision": config.VISION_MODEL, "explain": config.EXPLAIN_MODEL}}
