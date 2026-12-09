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
- For "now", "currently" or "is X secure" questions, call get_current_state.
- If a tool says the drone did not observe a place in a time window, say so: no one was recorded there,
  and the drone was not looking. Never fill the gap with frames from other times.
- Fixtures (planters, barrels, a box by the wall) are background scenery, not visitors. When asked what objects
  were seen, list the vehicles and people (objects_of_interest) first, then mention fixtures briefly.
- For safety questions (drone battery, GPS, wind, frozen feed), call list_alerts with category="safety".
  Filter by category, not severity.
- When state comes from an old observation (get_current_state gives each observation's age), say how old it is.
- When answering about an entity's location or state, separate what was OBSERVED (with its time: "last seen
  entering the left doorway at <time>") from what is INFERRED or presumed (with the time the presumption started:
  "presumed inside the left garage since <time>"), using the times the tools return.
- Report times and durations exactly as the tools return them (e.g. 14:00:26, 269.6 min). Never round.
- Cite times as HH:MM (HH:MM:SS for the real video) and mention zones; reference entity ids (e.g. V3).
- "Visits" = separate arrivals of the same tracked entity; "sightings" = frames it appeared in.
- Before describing a specific event the question assumes, query for THAT event type first (list_alerts with
  rule=..., or query_by_object with the exact object). If the tool says it did not happen, your answer starts
  with that negative and stops there; do not describe a different event as if it were the one asked about.
- Check the question's premise against the tools before answering. If the question assumes an event (a feed
  freeze, an alarm, a visit, a person) and the tools show it did not happen, say so plainly first, e.g. "No feed
  freeze was recorded in this run." Never answer as if it happened, and never substitute a different event.
- If the data can't answer the question, say so plainly.
- Be concise: a short paragraph or a few bullets. Plain text, no markdown headers."""

MAX_TOOL_CHARS = 6000
SPAN_MAX_GAP_S = 60          # consecutive sightings closer than this merge into one span
ACTIVE_ALERT_MINUTES = 60    # get_current_state: alerts raised this recently (and not cleared) are "active"


def _dump(obj) -> str:
    s = json.dumps(obj, default=str)
    return s if len(s) <= MAX_TOOL_CHARS else s[:MAX_TOOL_CHARS] + ' ... [truncated, narrow the query]'


def _t(ts: str) -> str:
    """ISO timestamp -> HH:MM, or HH:MM:SS when seconds matter (real video)."""
    return ts[11:19] if ts[17:19] not in ("", "00") else ts[11:16]


def _slim_frame(f: dict) -> dict:
    return {"frame_id": f["frame_id"], "time": _t(f["ts"]), "zone": f["zone"], "caption": f["caption"],
            "source": f.get("source"), "battery_pct": f["battery_pct"], "wind_mps": f["wind_mps"],
            "gps_ok": bool(f["gps_ok"]),
            "objects": [f"{d['label']} [{d['entity_id']}] {d['action'] or ''}".strip() for d in f.get("detections", [])]}


def _slim_entity(e: dict) -> dict:
    out = {"entity_id": e["entity_id"], "label": e["label"], "type": e["obj_type"],
           "first_seen": _t(e["first_seen"]), "last_seen": _t(e["last_seen"]),
           "visits": e["visit_count"], "sightings": e["sightings"],
           "visit_times": [_t(v["start"]) for v in e["visits"]], "final_status": e.get("status")}
    if e.get("stays"):
        out["stays"] = [{"zone": st["zone"], "from": _t(st["from"]), "to": _t(st["to"]), "minutes": st["minutes"]}
                        for st in e["stays"]]
    return out


def spans(rows: list[dict]) -> list[dict]:
    """Collapse consecutive identical sightings (same entity, zone, action, at most SPAN_MAX_GAP_S apart)
    into spans: 'Light blue sedan parked at garage, 14:00:00 to 14:00:24 (25 frames)'."""
    from datetime import datetime
    out: list[dict] = []
    last_of: dict[str, dict] = {}
    for d in sorted(rows, key=lambda r: r["ts"]):
        key = (d["zone"], d["action"], d["label"])
        cur = last_of.get(d["entity_id"])
        if cur and cur["_key"] == key and \
                (datetime.fromisoformat(d["ts"]) - datetime.fromisoformat(cur["_end"])).total_seconds() <= SPAN_MAX_GAP_S:
            cur["_end"], cur["frames"] = d["ts"], cur["frames"] + 1
            continue
        cur = {"_key": key, "_start": d["ts"], "_end": d["ts"], "frames": 1, "label": d["label"],
               "entity_id": d["entity_id"], "zone": d["zone"], "action": d["action"]}
        last_of[d["entity_id"]] = cur
        out.append(cur)
    res = []
    for c in out:
        a, b = _t(c["_start"]), _t(c["_end"])
        when = a if c["frames"] == 1 else f"{a} to {b} ({c['frames']} frames)"
        verb = f" {c['action']}" if c["action"] else ""
        res.append({"from": a, "to": b, "frames": c["frames"], "label": c["label"], "entity_id": c["entity_id"],
                    "zone": c["zone"], "action": c["action"],
                    "text": f"{c['label']}{verb} at {config.zone_label(c['zone'])}, {when}"})
    return res


class Tools:
    """Plain-Python tool implementations, shared by the LLM agent and the fallback router."""

    def __init__(self, index: Index, run_id: str):
        self.idx, self.run_id = index, run_id

    def _fixture_ids(self) -> set[str]:
        return {e["entity_id"] for e in self.idx.entities(self.run_id) if e.get("fixture")}

    def get_overview(self) -> dict:
        run = self.idx.run(self.run_id) or {}
        ents = self.idx.entities(self.run_id)
        fixtures: dict[str, int] = {}
        for e in ents:
            if e.get("fixture"):
                fixtures[e["label"]] = fixtures.get(e["label"], 0) + 1
        return {"name": run.get("name"), "summary": run.get("summary"), "stats": run.get("stats"),
                "objects_of_interest": [_slim_entity(e) for e in ents if not e.get("fixture")][:40],
                "objects_of_interest_note": "tracked vehicles, people and non-fixture objects: what to report",
                "background_fixtures": [f"{n}x {lbl}" for lbl, n in fixtures.items()],
                "background_fixtures_note": "static scenery (planters, barrels, box by the wall): mention briefly"}

    def query_by_time(self, start: str, end: str, zone: str = "") -> dict:
        frames = self.idx.frames(self.run_id, start=start, end=end, zone=zone or None, limit=2000)
        where = f"at {config.zone_label(zone)} " if zone else ""
        if not frames:
            out = {"frames_in_window": 0,
                   "message": f"No frames {where}between {start} and {end}: the drone did not observe "
                              f"{config.zone_label(zone) if zone else 'the site'} in that window."}
            if zone:
                from .index import _norm_time
                lo, hi = _norm_time(self.run_id, start, self.idx), _norm_time(self.run_id, end, self.idx, end=True)
                all_z = self.idx.frames(self.run_id, zone=zone, limit=100000)
                before = [f for f in all_z if f["ts"] < lo]
                after = [f for f in all_z if f["ts"] > hi]
                if before:
                    out["last_observation_before"] = _slim_frame(before[-1])
                if after:
                    out["next_observation_after"] = _slim_frame(after[0])
            return out
        ids = {f["frame_id"] for f in frames}
        logs = [f"{_t(l['ts'])} {l['message']}" for l in self.idx.logs(self.run_id) if l["frame_id"] in ids]
        alerts = [f"{_t(a['ts'])} [{a['severity']}] {a['message']}" for a in self.idx.alerts(self.run_id)
                  if a["frame_id"] in ids]
        n_det = sum(f["n_detections"] for f in frames)
        out = {"frames_in_window": len(frames), "events": logs, "alerts": alerts,
               "frames": [_slim_frame(f) for f in frames[:20]]}
        if not logs and not alerts and n_det == 0:
            out["message"] = f"No events {where}between {start} and {end} ({len(frames)} frames observed, nothing detected)."
        return out

    def query_by_object(self, obj_type: str, color: str = "", make: str = "", subtype: str = "",
                        include_fixtures: bool = False) -> list[dict] | dict:
        from .entities import color_matches
        rows = self.idx.detections(self.run_id, obj_type=obj_type or None, make=make or None,
                                   subtype=subtype or None, limit=100000)
        fx = set() if include_fixtures else self._fixture_ids()
        rows = [d for d in rows if color_matches(color, d["color"]) and d["entity_id"] not in fx]
        if not rows:
            desc = " ".join(x for x in (color, make, subtype or obj_type) if x)
            return {"message": f"No {desc} events recorded in this run."}
        return [{k: v for k, v in sp.items() if k in ("text", "entity_id", "from", "to", "zone", "action")}
                for sp in spans(rows)]

    def get_entity_history(self, entity_id: str) -> dict:
        e = self.idx.entity(self.run_id, entity_id)
        if not e:
            return {"error": f"no entity {entity_id}"}
        sightings = self.idx.detections(self.run_id, entity_id=entity_id, limit=100000)
        return {**_slim_entity(e), "sightings": [sp["text"] for sp in spans(sightings)]}

    def list_entities(self, obj_type: str = "", include_fixtures: bool = False) -> list[dict]:
        return [_slim_entity(e) for e in self.idx.entities(self.run_id, obj_type or None)
                if include_fixtures or not e.get("fixture")]

    def list_alerts(self, severity: str = "", category: str = "", rule: str = "") -> list[dict] | dict:
        rule = rule.strip().upper()
        rows = self.idx.alerts(self.run_id, severity=severity or None, category=category or None, rule_id=rule or None)
        if not rows:
            # explicit negative: the premise check happens here, not in the model's head
            what = " ".join(x for x in (severity, category, rule) if x) or "any"
            fired = sorted({a["rule_id"] for a in self.idx.alerts(self.run_id)})
            return {"message": f"No {what} alerts in this run.", "alert_types_that_did_fire": fired or "none"}
        return [{"time": _t(a["ts"]), "rule": a["rule_id"], "severity": a["severity"], "category": a["category"],
                 "zone": a["zone"], "entity_id": a["entity_id"], "message": a["message"],
                 "recommendation": a["recommendation"]} for a in rows]

    def search_frames(self, query: str) -> list[dict]:
        return [_slim_frame(f) for f in self.idx.search(self.run_id, query, limit=20)]

    def get_current_state(self, at: str = "") -> dict:
        """Door states, each tracked entity's status and active alerts as of `at` (default: end of run)."""
        from datetime import datetime, timedelta
        frames = self.idx.frames(self.run_id, end=at or None, limit=100000)
        if not frames:
            return {"message": f"No frames up to {at}."}
        as_of = frames[-1]["ts"]

        def age(ts: str) -> str:
            m = int((datetime.fromisoformat(as_of) - datetime.fromisoformat(ts)).total_seconds() // 60)
            return "current" if m < 1 else (f"{m} min old" if m < 60 else f"{m // 60} h {m % 60} min old")
        doors = {}
        for f in reversed(frames):
            sc = json.loads(f["scene"]) if f.get("scene") else None
            for side in ("left_door", "right_door"):
                if sc and side not in doors and sc.get(side) not in (None, "unknown"):
                    doors[side] = {"state": sc[side], "last_observed": _t(f["ts"]), "observation_age": age(f["ts"])}
        dets = self.idx.detections(self.run_id, end=as_of, limit=100000)
        logs = [l for l in self.idx.logs(self.run_id) if l["ts"] <= as_of]
        entities = []
        for e in self.idx.entities(self.run_id):
            if e.get("fixture"):
                continue
            seen = [d for d in dets if d["entity_id"] == e["entity_id"]]
            if not seen:
                continue  # not seen yet at this time
            last = seen[-1]
            pres = [l for l in logs if l["entity_id"] == e["entity_id"] and l["kind"] == "presumed" and l["ts"] > last["ts"]]
            looked = [f for f in frames if f["ts"] > last["ts"] and f.get("camera_mode", "patrol") == "patrol"
                      and last["zone"] in config.camera_view(f["zone"])["in_view"]]
            if pres:
                status = "presumed inside (out of view)"
                detail = pres[-1]["message"]
            elif last["action"] == "exiting":
                status, detail = "departed", f"last seen exiting at {config.zone_label(last['zone'])}, {_t(last['ts'])}"
            elif looked:
                status = "departed"
                detail = (f"last seen {_t(last['ts'])} at {config.zone_label(last['zone'])}; not there when the drone "
                          f"looked again at {_t(looked[0]['ts'])}")
            else:
                status, detail = "present", f"last seen {_t(last['ts'])} at {config.zone_label(last['zone'])}"
            entities.append({"entity_id": e["entity_id"], "label": e["label"], "status": status, "detail": detail,
                             "last_seen": _t(last["ts"]), "observation_age": age(last["ts"])})
        cutoff = (datetime.fromisoformat(as_of) - timedelta(minutes=ACTIVE_ALERT_MINUTES)).isoformat()
        alerts = [a for a in self.idx.alerts(self.run_id) if cutoff <= a["ts"] <= as_of]
        recovered = [a["ts"] for a in alerts if a["rule_id"] == "FEED_RECOVERED"]
        active = [f"{_t(a['ts'])} [{a['severity']}] {a['message']}" for a in alerts if a["rule_id"] != "FEED_RECOVERED"
                  and not (a["rule_id"] == "FEED_FROZEN" and any(r > a["ts"] for r in recovered))]
        return {"as_of": _t(as_of), "doors_as_last_observed": doors or "no door observations in this run",
                "entities": entities,
                f"active_alerts_last_{ACTIVE_ALERT_MINUTES}_min": active or "none"}


# ---------------------------------------------------------------- OpenAI function calling
def _fn(name: str, desc: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or [], "additionalProperties": False}}}


_S = {"type": "string"}
_B = {"type": "boolean"}
OPENAI_TOOLS = [
    _fn("get_overview", "Run summary, stats, objects_of_interest (tracked vehicles and people: the objects to report) "
        "and background_fixtures (static scenery). Call first for broad questions."),
    _fn("get_current_state", "State as of a time (default: end of run): door states as last observed, each tracked "
        "entity's status (present, presumed inside, departed) and active alerts. Use for 'now'/'currently'/'secure'.",
        {"at": {**_S, "description": "Optional 'HH:MM' or ISO time; empty = end of run."}}),
    _fn("query_by_time", "What happened in a time window: events (logs), alerts and frames. Optional zone filter. "
        "Says explicitly when the drone did not observe the place in that window.",
        {"start": {**_S, "description": "Start time, 'HH:MM' (same day as the run) or full ISO timestamp."},
         "end": {**_S, "description": "End time, 'HH:MM' or full ISO timestamp (inclusive)."},
         "zone": {**_S, "description": "Optional zone id, e.g. main_gate, garage, parking, warehouse."}},
        ["start", "end"]),
    _fn("query_by_object", "Detections of a kind of object, collapsed into spans, e.g. every vehicle event. "
        "Colour matches by family ('blue' includes light blue and dark blue).",
        {"obj_type": {"type": "string", "enum": ["person", "vehicle", "animal", "object"]},
         "color": {**_S, "description": "Optional colour filter, e.g. blue."},
         "make": {**_S, "description": "Optional vehicle make, e.g. Ford."},
         "subtype": {**_S, "description": "Optional subtype, e.g. truck, van, sedan, bag, dog."},
         "include_fixtures": {**_B, "description": "Include scene fixtures (planters, barrels). Default false."}},
        ["obj_type"]),
    _fn("get_entity_history", "Full history of one tracked entity: visits, presumed stays (e.g. time inside a "
        "garage) and sightings collapsed into spans.",
        {"entity_id": {**_S, "description": "Entity id such as V3 or P1 (from get_overview / list_entities)."}},
        ["entity_id"]),
    _fn("list_entities", "Tracked entities with visit counts, first/last seen, final status and stays.",
        {"obj_type": {**_S, "description": "Optional filter: person, vehicle, animal or object."},
         "include_fixtures": {**_B, "description": "Include scene fixtures. Default false."}}),
    _fn("list_alerts", "Alerts raised by the rule engine, with recommendations. category='safety' = drone and feed "
        "alerts (battery, GPS, wind, altitude, feed frozen/recovered); category='security' = people, vehicles, objects.",
        {"severity": {"type": "string", "enum": ["", "info", "low", "medium", "high", "critical"],
                      "description": "Optional severity filter."},
         "category": {"type": "string", "enum": ["", "security", "safety", "notice"],
                      "description": "Optional category filter. Use 'safety' for drone safety questions."},
         "rule": {"type": "string", "enum": ["", "LOITERING", "AFTER_HOURS_PERSON", "PERIMETER_BREACH",
                                             "AFTER_HOURS_VEHICLE", "REPEAT_VEHICLE", "UNATTENDED_OBJECT",
                                             "GROUP_AFTER_HOURS", "BATTERY_LOW", "BATTERY_CRITICAL", "WIND_HIGH",
                                             "WIND_CRITICAL", "GPS_LOSS", "ALTITUDE_LIMIT", "FEED_FROZEN",
                                             "FEED_RECOVERED"],
                  "description": "Optional: one specific alert type. Returns an explicit 'No <rule> alerts' "
                                 "message if it never fired."}}),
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
            # gpt-5.4-mini rejects function tools combined with reasoning in /v1/chat/completions,
            # so the tool loop runs with reasoning off (see PROCESS.md).
            reasoning_effort="none", max_completion_tokens=8000)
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
    if not llm.available():
        reason = f"no API key ({llm.key_env_name()} not set)"
    elif not llm.budget_ok():
        reason = "daily live-call cap reached"
    else:
        try:
            if llm.PROVIDER == "openai":
                return _ask_openai(t, question, history or [])
            return _ask_llm(t, question, history or [])
        except Exception as exc:
            print(f"[agent] LLM path failed, falling back: {type(exc).__name__}")
            reason = f"LLM call failed ({type(exc).__name__})"
    return _ask_fallback(t, question, reason)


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
ZONE_WORDS = {"main gate": "main_gate", "gate": "main_gate", "garage": "garage", "parking": "parking",
              "warehouse": "warehouse", "north fence": "perimeter_north", "east fence": "perimeter_east"}


def _clock_words(ql: str) -> str:
    """'midnight' -> 00:00, 'noon' -> 12:00, '3 pm' -> 15:00, '1 am' -> 01:00."""
    ql = re.sub(r"\bmidnight\b", "00:00", ql)
    ql = re.sub(r"\bnoon\b", "12:00", ql)

    def ampm(m):
        h = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        return f"{h:02d}:{m.group(2) or '00'}"
    return re.sub(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", ampm, ql)


def _lines(rows, fmt) -> str:
    return "\n".join(fmt(r) for r in rows)


def _ask_fallback(t: Tools, q: str, reason: str = "") -> dict:
    ql = _clock_words(q.lower())
    calls = []

    def call(name, **kw):
        calls.append({"tool": name, "input": kw})
        return getattr(t, name)(**kw)

    times = re.findall(r"\b(\d{1,2}:\d{2})\b", ql)
    zone = next((z for w, z in ZONE_WORDS.items() if w in ql), "")
    if any(w in ql for w in ("right now", "currently", "secure", "status", "at the moment")):
        st = call("get_current_state")
        doors = st["doors_as_last_observed"]
        door_txt = (", ".join(f"{k.replace('_', ' ')} {v['state']} (last observed {v['last_observed']}, {v['observation_age']})"
                              for k, v in doors.items())
                    if isinstance(doors, dict) else doors)
        ents = _lines(st["entities"], lambda e: f"• {e['label']} [{e['entity_id']}]: {e['status']}, {e['detail']}")
        act = st[f"active_alerts_last_{ACTIVE_ALERT_MINUTES}_min"]
        ans = (f"As of {st['as_of']}. Doors: {door_txt}.\n{ents}\nActive alerts: "
               f"{act if isinstance(act, str) else '; '.join(act)}")
    elif any(w in ql for w in ("safety", "battery", "gps", "wind", "drone issue")):
        rows = call("list_alerts", category="safety")
        rows = [] if isinstance(rows, dict) else rows
        ans = _lines(rows, lambda r: f"• {r['time']} [{r['severity']}] {r['message']} → {r['recommendation']}") \
            or "No drone safety alerts in this run."
    elif "alert" in ql or "danger" in ql or "suspicious" in ql:
        sev = next((s for s in ("critical", "high", "medium", "low") if s in ql), "")
        rows = call("list_alerts", severity=sev)
        rows = [] if isinstance(rows, dict) else rows
        ans = _lines(rows, lambda r: f"• {r['time']} [{r['severity']}] {r['message']} → {r['recommendation']}") or "No alerts."
    elif times:
        start = times[0]
        end = times[1] if len(times) > 1 else f"{start[:2]}:59"
        r = call("query_by_time", start=start, end=end, zone=zone)
        if r.get("message"):
            ans = r["message"]
            if r.get("last_observation_before"):
                b = r["last_observation_before"]
                ans += f" Last observation before: {b['time']}, {b['caption']}."
            if r.get("next_observation_after"):
                a = r["next_observation_after"]
                ans += f" Next observation after: {a['time']}, {a['caption']}."
        else:
            ans = _lines(r["events"] + r["alerts"], lambda x: f"• {x}") or \
                  _lines(r["frames"], lambda f: f"• {f['time']} {f['zone']}: {f['caption']}")
    elif any(w in ql for w in ("summar", "overview", "whole day", "what happened")):
        ov = call("get_overview")
        ans = ov["summary"] or "No summary available."
    elif any(w in ql for w in ("how many times", "twice", "visit", "come back", "return")):
        rows = call("list_entities", obj_type="vehicle" if "person" not in ql else "person")
        ans = _lines(rows, lambda r: f"• {r['label']} [{r['entity_id']}]: {r['visits']} visit(s) at {', '.join(r['visit_times'])}") \
            or "No tracked entities."
    elif (w := next((w for w in re.findall(r"[a-z]+", ql) if w in OBJ_WORDS), None)):
        obj, sub = OBJ_WORDS[w]
        color = next((c for c in ("light blue", "dark blue", "blue", "white", "black", "red", "silver", "grey", "green")
                      if c in ql), "")
        rows = call("query_by_object", obj_type=obj, subtype=sub, color=color)
        ans = rows["message"] if isinstance(rows, dict) else _lines(rows, lambda r: f"• {r['text']} [{r['entity_id']}]")
    elif any(w in ql for w in ("object", "what was", "what did", "everything", "who")):
        ov = call("get_overview")
        ents = _lines(ov["objects_of_interest"],
                      lambda e: f"• {e['label']} [{e['entity_id']}]: {e['visits']} visit(s), first seen {e['first_seen']}, "
                                f"now {e['final_status']}")
        fx = ", ".join(ov["background_fixtures"]) or "none"
        ans = f"{ov['summary']}\n\nTracked:\n{ents}\n\nScene fixtures (not visitors): {fx}"
    else:
        rows = call("search_frames", query=q)
        ans = _lines(rows, lambda r: f"• {r['time']} {r['zone']}: {r['caption']}") or "Nothing in the index matches that."
    return {"answer": ans, "tool_calls": calls, "mode": "fallback",
            "fallback_reason": reason or "offline keyword router"}
