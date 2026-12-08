"""Follow-up Q&A agent: tool calls over the index, NOT the whole log stuffed into a prompt.

This is the scalability argument in code: a 24-hour, multi-drone feed will never fit in a
context window, but the agent only ever pulls the slice it needs (a time window, one entity's
history, the alerts of one severity). The prompt stays the same size whether the run has 10
frames or 100,000.

With no API key (or the daily cap hit) a deterministic keyword router answers the common
questions with the same tools, so the public demo never dead-ends.
"""
from __future__ import annotations

import json
import re

from . import config, llm
from .index import Index

SYSTEM = """You are the Drone Security Analyst Agent for a single fenced property patrolled by a docked drone.
You answer the operator's follow-up questions about ONE processed feed ("run") using your tools,
which query a frame-by-frame index (frames with telemetry, detections linked to tracked entities,
alerts, and logs).

Rules:
- Always ground answers in tool results; never invent sightings, times or counts.
- Prefer targeted tools (query_by_object, get_entity_history, query_by_time, list_alerts) over pulling everything.
- Cite times as HH:MM and mention zones; reference entity ids (e.g. V3) when useful.
- "Visits" = separate arrivals of the same tracked entity; "sightings" = frames it appeared in.
- If the data can't answer the question, say so plainly.
- Be concise: a short paragraph or a few bullets. Plain text, no markdown headers."""

MAX_TOOL_CHARS = 6000


def _dump(obj) -> str:
    s = json.dumps(obj, default=str)
    return s if len(s) <= MAX_TOOL_CHARS else s[:MAX_TOOL_CHARS] + ' ... [truncated, narrow the query]'


def _slim_frame(f: dict) -> dict:
    return {"frame_id": f["frame_id"], "time": f["ts"][11:16], "zone": f["zone"], "caption": f["caption"],
            "battery_pct": f["battery_pct"], "wind_mps": f["wind_mps"], "gps_ok": bool(f["gps_ok"]),
            "objects": [f"{d['label']} [{d['entity_id']}] {d['action'] or ''}".strip() for d in f.get("detections", [])]}


def _slim_entity(e: dict) -> dict:
    return {"entity_id": e["entity_id"], "label": e["label"], "type": e["obj_type"],
            "first_seen": e["first_seen"][11:16], "last_seen": e["last_seen"][11:16],
            "visits": e["visit_count"], "sightings": e["sightings"],
            "visit_times": [v["start"][11:16] for v in e["visits"]]}


class Tools:
    """Plain-Python tool implementations, shared by the LLM agent and the fallback router."""

    def __init__(self, index: Index, run_id: str):
        self.idx, self.run_id = index, run_id

    def get_overview(self) -> dict:
        run = self.idx.run(self.run_id) or {}
        return {"name": run.get("name"), "summary": run.get("summary"), "stats": run.get("stats"),
                "entities": [_slim_entity(e) for e in self.idx.entities(self.run_id)][:40]}

    def query_by_time(self, start: str, end: str) -> list[dict]:
        return [_slim_frame(f) for f in self.idx.frames(self.run_id, start=start, end=end, limit=60)]

    def query_by_object(self, obj_type: str, color: str = "", make: str = "", subtype: str = "") -> list[dict]:
        rows = self.idx.detections(self.run_id, obj_type=obj_type or None, color=color or None,
                                   make=make or None, subtype=subtype or None, limit=200)
        return [{"time": d["ts"][11:16], "frame_id": d["frame_id"], "zone": d["zone"], "label": d["label"],
                 "entity_id": d["entity_id"], "action": d["action"]} for d in rows]

    def get_entity_history(self, entity_id: str) -> dict:
        e = self.idx.entity(self.run_id, entity_id)
        if not e:
            return {"error": f"no entity {entity_id}"}
        sightings = self.idx.detections(self.run_id, entity_id=entity_id)
        return {**_slim_entity(e), "visits_detail": e["visits"],
                "sightings_detail": [{"time": d["ts"][11:16], "zone": d["zone"], "action": d["action"]} for d in sightings]}

    def list_entities(self, obj_type: str = "") -> list[dict]:
        return [_slim_entity(e) for e in self.idx.entities(self.run_id, obj_type or None)]

    def list_alerts(self, severity: str = "", category: str = "") -> list[dict]:
        return [{"time": a["ts"][11:16], "rule": a["rule_id"], "severity": a["severity"], "category": a["category"],
                 "zone": a["zone"], "entity_id": a["entity_id"], "message": a["message"],
                 "recommendation": a["recommendation"]}
                for a in self.idx.alerts(self.run_id, severity=severity or None, category=category or None)]

    def search_frames(self, query: str) -> list[dict]:
        return [_slim_frame(f) for f in self.idx.search(self.run_id, query, limit=20)]


# ---------------------------------------------------------------- OpenAI function calling
def _fn(name: str, desc: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or [], "additionalProperties": False}}}


_S = {"type": "string"}
OPENAI_TOOLS = [
    _fn("get_overview", "Run summary, stats (frame count, time span, zones, alert counts) and the list of "
        "tracked entities. Call first for broad questions."),
    _fn("query_by_time", "Frames between two times, with captions, telemetry and detected objects.",
        {"start": {**_S, "description": "Start time, 'HH:MM' (same day as the run) or full ISO timestamp."},
         "end": {**_S, "description": "End time, 'HH:MM' or full ISO timestamp (inclusive)."}}, ["start", "end"]),
    _fn("query_by_object", "All detections of a kind of object, e.g. every truck event or every person sighting.",
        {"obj_type": {"type": "string", "enum": ["person", "vehicle", "animal", "object"]},
         "color": {**_S, "description": "Optional colour filter, e.g. blue."},
         "make": {**_S, "description": "Optional vehicle make, e.g. Ford."},
         "subtype": {**_S, "description": "Optional subtype, e.g. truck, van, sedan, bag, dog."}}, ["obj_type"]),
    _fn("get_entity_history", "Full history of one tracked entity: every visit (arrival/leave times, zones) "
        "and every sighting.",
        {"entity_id": {**_S, "description": "Entity id such as V3 or P1 (from get_overview / list_entities)."}},
        ["entity_id"]),
    _fn("list_entities", "Tracked entities (unique vehicles, people, animals, objects) with visit counts and "
        "first/last seen.",
        {"obj_type": {**_S, "description": "Optional filter: person, vehicle, animal or object."}}),
    _fn("list_alerts", "Alerts raised by the rule engine, with recommendations.",
        {"severity": {**_S, "description": "Optional: info, low, medium, high, critical."},
         "category": {**_S, "description": "Optional: security, safety, notice."}}),
    _fn("search_frames", "Keyword search over frame captions and detection labels (e.g. 'bag', 'fence', 'carrying box').",
        {"query": {**_S, "description": "Free-text keywords."}}, ["query"]),
]
TOOL_NAMES = {t["function"]["name"] for t in OPENAI_TOOLS}


def _run_tool(t: Tools, name: str, args: dict) -> str:
    if name not in TOOL_NAMES:
        return _dump({"error": f"unknown tool {name}"})
    try:
        return _dump(getattr(t, name)(**args))
    except TypeError as exc:
        return _dump({"error": f"bad arguments for {name}: {exc}"})


def _ask_openai(t: Tools, question: str, history: list[dict], max_iterations: int = 8) -> dict:
    msgs = [{"role": "system", "content": SYSTEM}]
    msgs += [{"role": m["role"], "content": m["content"]} for m in history[-8:]
             if m.get("role") in ("user", "assistant") and m.get("content")]
    msgs.append({"role": "user", "content": question})
    calls = []
    llm.count_call()
    for _ in range(max_iterations):
        resp = llm.client().chat.completions.create(
            model=config.AGENT_MODEL, messages=msgs, tools=OPENAI_TOOLS,
            reasoning_effort="medium", max_completion_tokens=8000)
        llm.record_usage("agent", config.AGENT_MODEL, *llm._openai_usage(resp))
        msg = resp.choices[0].message
        if getattr(msg, "refusal", None):
            return _ask_fallback(t, question)
        if not msg.tool_calls:
            return {"answer": (msg.content or "").strip() or "(no answer)", "tool_calls": calls, "mode": "llm"}
        msgs.append({"role": "assistant", "content": msg.content,
                     "tool_calls": [{"id": tc.id, "type": "function",
                                     "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                    for tc in msg.tool_calls]})
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append({"tool": tc.function.name, "input": args})
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": _run_tool(t, tc.function.name, args)})
    return {"answer": "I hit the tool-call limit before finishing; try a narrower question.",
            "tool_calls": calls, "mode": "llm"}


# ---------------------------------------------------------------- Anthropic (LLM_PROVIDER=anthropic)
def _llm_tools(t: Tools):
    from anthropic import beta_tool

    @beta_tool
    def get_overview() -> str:
        """Run summary, stats (frame count, time span, zones, alert counts) and the list of tracked entities. Call first for broad questions."""
        return _dump(t.get_overview())

    @beta_tool
    def query_by_time(start: str, end: str) -> str:
        """Frames between two times, with captions, telemetry and detected objects.

        Args:
            start: Start time, 'HH:MM' (same day as the run) or full ISO timestamp.
            end: End time, 'HH:MM' or full ISO timestamp (inclusive).
        """
        return _dump(t.query_by_time(start, end))

    @beta_tool
    def query_by_object(obj_type: str, color: str = "", make: str = "", subtype: str = "") -> str:
        """All detections of a kind of object, e.g. every truck event or every person sighting.

        Args:
            obj_type: One of person, vehicle, animal, object.
            color: Optional colour filter, e.g. blue.
            make: Optional vehicle make, e.g. Ford.
            subtype: Optional subtype, e.g. truck, van, sedan, bag, dog.
        """
        return _dump(t.query_by_object(obj_type, color, make, subtype))

    @beta_tool
    def get_entity_history(entity_id: str) -> str:
        """Full history of one tracked entity: every visit (arrival/leave times, zones) and every sighting.

        Args:
            entity_id: Entity id such as V3 or P1 (from get_overview / list_entities).
        """
        return _dump(t.get_entity_history(entity_id))

    @beta_tool
    def list_entities(obj_type: str = "") -> str:
        """Tracked entities (unique vehicles, people, animals, objects) with visit counts and first/last seen.

        Args:
            obj_type: Optional filter: person, vehicle, animal or object.
        """
        return _dump(t.list_entities(obj_type))

    @beta_tool
    def list_alerts(severity: str = "", category: str = "") -> str:
        """Alerts raised by the rule engine, with recommendations.

        Args:
            severity: Optional: info, low, medium, high, critical.
            category: Optional: security, safety, notice.
        """
        return _dump(t.list_alerts(severity, category))

    @beta_tool
    def search_frames(query: str) -> str:
        """Keyword search over frame captions and detection labels (e.g. 'bag', 'fence', 'carrying box').

        Args:
            query: Free-text keywords.
        """
        return _dump(t.search_frames(query))

    return [get_overview, query_by_time, query_by_object, get_entity_history, list_entities, list_alerts, search_frames]


def ask(index: Index, run_id: str, question: str, history: list[dict] | None = None) -> dict:
    """Answer a follow-up question. Returns {answer, tool_calls, mode}."""
    t = Tools(index, run_id)
    if llm.available() and llm.budget_ok():
        try:
            if llm.PROVIDER == "openai":
                return _ask_openai(t, question, history or [])
            return _ask_llm(t, question, history or [])
        except Exception as exc:
            print(f"[agent] LLM path failed, falling back: {type(exc).__name__}")
    return _ask_fallback(t, question)


def _ask_llm(t: Tools, question: str, history: list[dict]) -> dict:
    msgs = [{"role": m["role"], "content": m["content"]} for m in history[-8:]
            if m.get("role") in ("user", "assistant") and m.get("content")]
    msgs.append({"role": "user", "content": question})
    llm.count_call()
    runner = llm.client().beta.messages.tool_runner(
        model=config.AGENT_MODEL, max_tokens=4000, system=SYSTEM, tools=_llm_tools(t),
        messages=msgs, max_iterations=8, output_config={"effort": "medium"}, **llm.FALLBACK_KW,
    )
    calls, final = [], None
    for message in runner:
        final = message
        for b in message.content:
            if getattr(b, "type", None) == "tool_use":
                calls.append({"tool": b.name, "input": b.input})
    if final is None or final.stop_reason == "refusal":
        return _ask_fallback(t, question)
    return {"answer": llm.text_of(final) or "(no answer)", "tool_calls": calls, "mode": "llm"}


# ---------------------------------------------------------------- deterministic fallback
OBJ_WORDS = {"truck": ("vehicle", "truck"), "trucks": ("vehicle", "truck"), "van": ("vehicle", "van"),
             "car": ("vehicle", ""), "cars": ("vehicle", ""), "vehicle": ("vehicle", ""), "vehicles": ("vehicle", ""),
             "sedan": ("vehicle", "sedan"), "person": ("person", ""), "people": ("person", ""),
             "dog": ("animal", "dog"), "animal": ("animal", ""), "bag": ("object", "bag"), "package": ("object", "package")}


def _ask_fallback(t: Tools, q: str) -> dict:
    ql = q.lower()
    calls = []

    def call(name, **kw):
        calls.append({"tool": name, "input": kw})
        return getattr(t, name)(**kw)

    times = re.findall(r"\b(\d{1,2}:\d{2})\b", ql)
    if "alert" in ql or "danger" in ql or "suspicious" in ql:
        sev = next((s for s in ("critical", "high", "medium", "low") if s in ql), "")
        rows = call("list_alerts", severity=sev)
        ans = "\n".join(f"• {r['time']} [{r['severity']}] {r['message']} → {r['recommendation']}" for r in rows) or "No alerts."
    elif len(times) >= 2:
        rows = call("query_by_time", start=times[0], end=times[1])
        ans = "\n".join(f"• {r['time']} {r['zone']}: {r['caption']}" for r in rows) or "No frames in that window."
    elif any(w in ql for w in ("how many times", "twice", "visit", "entered", "come back", "return")):
        rows = call("list_entities", obj_type="vehicle" if "person" not in ql else "person")
        ans = "\n".join(f"• {r['label']} [{r['entity_id']}]: {r['visits']} visit(s) at {', '.join(r['visit_times'])}"
                        for r in rows) or "No tracked entities."
    elif (w := next((w for w in re.findall(r"[a-z]+", ql) if w in OBJ_WORDS), None)):
        obj, sub = OBJ_WORDS[w]
        color = next((c for c in ("blue", "white", "black", "red", "silver", "grey", "green") if c in ql), "")
        rows = call("query_by_object", obj_type=obj, subtype=sub, color=color)
        ans = "\n".join(f"• {r['time']} {r['zone']}: {r['label']} [{r['entity_id']}] {r['action'] or ''}" for r in rows) \
            or f"No {w} events found."
    elif any(w in ql for w in ("object", "what was", "what did", "summar", "overview", "happen", "everything")):
        ov = call("get_overview")
        ents = "\n".join(f"• {e['label']} [{e['entity_id']}]: {e['visits']} visit(s), first seen {e['first_seen']}"
                         for e in ov["entities"])
        ans = f"{ov['summary']}\n\nTracked objects:\n{ents}"
    else:
        rows = call("search_frames", query=q)
        ans = "\n".join(f"• {r['time']} {r['zone']}: {r['caption']}" for r in rows) or "Nothing in the index matches that."
    note = "" if llm.available() else "\n\n(answered by the offline keyword router; set " + llm.key_env_name() + " for the full agent)"
    return {"answer": ans + note, "tool_calls": calls, "mode": "fallback"}
