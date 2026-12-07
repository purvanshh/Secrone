# Drone Security Analyst Agent — MVP

A docked drone patrols a fenced property. The agent ingests telemetry plus video frames, tracks
entities across the whole feed, raises rule-based security and safety alerts with AI-written
recommendations, indexes every frame in SQLite, and answers follow-up questions by calling tools.

```
             ┌──────────── perception (two interchangeable sources) ───────────┐
 text frame ─┤ perception.py  regex parser  (simulated path, exact ground truth)  ├─┐
 video frame ┤ video.py       Claude vision + JSON schema (offline, cached)       ├─┤  FrameEvent
             └──────────────────────────────────────────────────────────────────┘ │  (schema.py)
 telemetry.py  zone/battery/wind/GPS ───────────────────────────────────────────────┘
                                   │
            pipeline.py (streaming, one frame at a time, no look-ahead)
                │            │                     │                      │
        entities.py      rules.py             explain.py              index.py
        entity memory    deterministic rules  LLM writes the          SQLite + FTS5
        (visits, dwell)  decide alerts        recommendation          frames/detections/
                                              (template fallback)     entities/alerts/logs
                                                                          │
                                         agent.py  Q&A agent: Claude + 7 tools over the index
                                         app/      FastAPI + dashboard
```

## Run locally
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload --port 8000      # http://localhost:8000
.venv/bin/python -m pytest -q                              # 27 behaviour tests, no API key needed
.venv/bin/python scripts/run_eval.py                       # alert precision / recall
```
With no `ANTHROPIC_API_KEY`, everything still works: recommendations come from playbook
templates and Q&A goes through a keyword router that uses the same tools.

## With an API key
```bash
export ANTHROPIC_API_KEY=...
python scripts/process_video.py data/video/input.mp4 --every 2 --start 2026-12-07T23:58:00 --zones "0:parking"
python scripts/precompute.py      # fills data/llm_cache.json (AI recommendations + summaries)
```
The deployed app serves VLM captions, recommendations and summaries from `data/llm_cache.json`,
so it makes zero API calls at boot. Live calls happen only for chat questions and custom feeds,
capped by `MAX_LIVE_LLM_CALLS_PER_DAY`. Override models with `AGENT_MODEL`, `VISION_MODEL` and
`EXPLAIN_MODEL` (default `claude-opus-5-5`).

## Deploy (Docker: HF Spaces / Render / Railway)
`docker build -t drone-agent . && docker run -p 7860:7860 -e ANTHROPIC_API_KEY=... drone-agent`

## Custom feed format (dashboard "+ Custom feed")
`HH:MM | zone | free-text description | key=value telemetry overrides`
e.g. `00:04 | main_gate | Person in red jacket pacing at the gate | battery_pct=22`
