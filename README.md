---
title: Drone Security Analyst Agent
emoji: 🛰️
colorFrom: blue
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

# Drone Security Analyst Agent (MVP)

A docked drone patrols a fenced property. The agent ingests telemetry plus video frames, tracks
entities across the whole feed, raises rule-based security and safety alerts with AI-written
recommendations, indexes every frame in SQLite, and answers follow-up questions by calling tools.

```
             ┌──────────── perception (two interchangeable sources) ───────────┐
 text frame ─┤ perception.py  regex parser  (simulated path, exact ground truth)  ├─┐
 video frame ┤ video.py       VLM (GPT-5.4 mini) + strict JSON schema, cached     ├─┤  FrameEvent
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
                                         agent.py  Q&A agent: LLM + 8 tools (function calling)
                                         app/      FastAPI + dashboard
```

## Run locally
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload --port 8000      # http://localhost:8000
.venv/bin/python -m pytest -q                              # 39 behaviour tests, no API key needed
.venv/bin/python scripts/run_eval.py                       # alert precision / recall
```
With no API key, everything still works: recommendations come from playbook templates and
Q&A goes through a keyword router that uses the same tools.

## LLM provider
All model calls go through one provider layer (`drone_agent/llm.py`). Default is OpenAI with
`gpt-5.4-mini-2026-03-17` (dated GPT-5.4 mini snapshot) for vision, recommendations, summaries and
the Q&A agent. Set `LLM_PROVIDER=anthropic` to use the Anthropic path instead. Override models per
role with `VISION_MODEL`, `EXPLAIN_MODEL` and `AGENT_MODEL`. Rules decide alerts; the model only
writes recommendations and summaries.

## With an API key
Put the key in a `.env` file at the repo root (gitignored, loaded with python-dotenv):
```bash
echo 'OPENAI_API_KEY=...' > .env
python scripts/process_video.py data/video/input.mp4 --every 1 --start 2026-12-08T14:00:00 --zones "0:garage"
python scripts/precompute.py      # fills data/llm_cache.json (AI recommendations + summaries)
```
Frames are downscaled to a 1568 px long edge before they are sent. Every cache key includes the
provider and model ID, and token usage is printed per call with a total at the end.
The deployed app serves VLM captions, recommendations and summaries from `data/llm_cache.json`,
so it makes zero API calls at boot. Live calls happen only for chat questions and custom feeds,
capped by `MAX_LIVE_LLM_CALLS_PER_DAY`.

## Deploy (Docker: HF Spaces / Render / Railway)
`docker build -t drone-agent . && docker run -p 7860:7860 -e OPENAI_API_KEY=... drone-agent`

## Custom feed format (dashboard "+ Custom feed")
`HH:MM | zone | free-text description | key=value telemetry overrides`
e.g. `00:04 | main_gate | Person in red jacket pacing at the gate | battery_pct=22`
