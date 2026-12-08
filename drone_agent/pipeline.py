"""Streaming pipeline: one FrameEvent at a time, exactly as frames would arrive live.

    FrameEvent -> entity memory -> logs -> rule engine -> alerts (+ explanation) -> index

Nothing here looks ahead: every decision at frame N only uses frames <= N, which is what a
live drone feed requires. The whole-video context lives in EntityMemory + the index, not in
an LLM prompt.
"""
from __future__ import annotations

from collections import Counter, deque

from . import config, explain, llm
from .entities import EntityMemory
from .index import SEV_ORDER, Index
from .rules import RuleContext, RuleEngine, hhmm
from .scene import SceneTracker, clock
from .schema import Alert, FrameEvent, LogEvent

NOTABLE_ACTIONS = {"entering", "exiting", "climbing", "tampering", "unattended", "loading",
                   "unloading", "loitering", "running", "delivering", "opening_door", "closing_door",
                   "getting_out_of_vehicle", "getting_into_vehicle"}
ACTION_PHRASE = {"opening_door": "opening a garage door", "closing_door": "closing a garage door",
                 "getting_out_of_vehicle": "getting out of a vehicle",
                 "getting_into_vehicle": "getting into a vehicle"}


class Pipeline:
    def __init__(self, index: Index, run_id: str, name: str, source: str, description: str = "",
                 use_llm: bool = True):
        self.index, self.run_id, self.use_llm = index, run_id, use_llm
        self.memory = EntityMemory()
        self.scene = SceneTracker()
        self.rules = RuleEngine()
        self._prev_source: str | None = None
        self.recent: deque[str] = deque(maxlen=4)
        self.frames: list[FrameEvent] = []
        self.alerts: list[Alert] = []
        self.logs: list[LogEvent] = []
        index.reset_run(run_id)
        index.add_run(run_id, name, source, description)

    def _logs_for(self, frame: FrameEvent, resolutions, fixture: list[bool]) -> list[LogEvent]:
        out = []
        t = clock(frame.ts)
        window_start = frame.source == "video" and self._prev_source != "video"
        for i, (r, det) in enumerate(zip(resolutions, frame.detections)):
            if i < len(fixture) and fixture[i]:
                continue  # scene fixtures (planters, barrels) are background, not events
            e = r.entity
            zone = det.zone or frame.telemetry.zone
            zl = config.zone_label(zone)
            label = e.label[:1].upper() + e.label[1:]
            act = ACTION_PHRASE.get(det.action, det.action) if det.action in NOTABLE_ACTIONS else None
            garage = config.GARAGE_DOORWAYS.get(zone)
            if r.is_new_entity:
                kind = "arrival"
                if window_start:  # already in shot when the video began: we did not see it arrive
                    msg = f"{label} first seen at {zl}, {t} (already present when the video started)."
                else:
                    msg = f"{label} spotted at {zl}, {t}."
                if act:
                    msg = msg[:-1] + f", {act}."
            elif r.presumed_from:
                pz, since = r.presumed_from
                mins = (frame.ts - since).total_seconds() / 60
                msg, kind = (f"{label} seen again at {zl}, {t}, after {mins:.0f} min presumed "
                             f"{config.zone_label(pz)}."), "return"
            elif r.is_new_visit:
                msg, kind = f"{label} seen again at {zl}, {t} (visit #{e.visit_count}).", "return"
            elif e.obj_type == "vehicle" and garage and (
                    r.zone_changed or (r.action_changed and det.action == "entering")):
                msg, kind = f"{label} entering the {config.zone_label(garage).replace('inside ', '')}, {t}.", "action"
            elif r.zone_changed:
                msg, kind = f"{label} moved to {zl}, {t}.", "zone_change"
            elif r.action_changed and act:
                msg, kind = f"{label} {act} at {zl}, {t}.", "action"
            else:
                continue
            out.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=e.entity_id, kind=kind, message=msg))
        return out

    def process(self, frame: FrameEvent) -> dict:
        resolutions = self.memory.resolve_frame(frame.detections, frame.ts, frame.telemetry.zone, frame.frame_id)
        presumed = self.memory.observe_absence(frame.telemetry.in_view(), frame.ts,
                                               {r.entity.entity_id for r in resolutions})
        scene = self.scene.observe(frame)
        logs = self._logs_for(frame, resolutions, scene.fixture) + scene.logs
        for e in presumed:
            logs.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=e.entity_id, kind="presumed",
                                 message=f"{e.label[:1].upper() + e.label[1:]} out of view, presumed "
                                         f"{config.zone_label(e.presumed_zone)} (last seen {clock(e.last_seen)} at "
                                         f"{config.zone_label(e.last_zone)}); status {e.status}."))
        self._prev_source = frame.source
        alerts = self.rules.evaluate(RuleContext(frame, resolutions, self.memory, scene.fixture, scene.persisted,
                                                       scene.streak))
        for a in alerts:
            ctx = {"recent_frames": list(self.recent) + [frame.caption],
                   "drone": {"battery_pct": frame.telemetry.battery_pct, "wind_mps": frame.telemetry.wind_mps,
                             "gps_ok": frame.telemetry.gps_ok}}
            if a.entity_id and a.entity_id in self.memory.entities:
                ent = self.memory.entities[a.entity_id].to_dict()
                ctx["entity"] = {k: ent[k] for k in ("label", "first_seen", "visit_count", "sightings")}
                ctx["entity"]["visits"] = [{"start": v["start"][11:16], "zones": v["zones"]} for v in ent["visits"]]
            a.recommendation, src = explain.recommend(a, ctx, use_llm=self.use_llm)
            self.index.add_alert(self.run_id, a, src)
        self.index.add_frame(self.run_id, frame)
        for lg in logs:
            self.index.add_log(self.run_id, lg)
        self.recent.append(f"{hhmm(frame.ts)} {frame.telemetry.zone}: {frame.caption}")
        self.frames.append(frame)
        self.alerts += alerts
        self.logs += logs
        return {"frame": frame, "alerts": alerts, "logs": logs}

    def finish(self) -> dict:
        self.index.upsert_entities(self.run_id, self.memory.snapshot())
        stats = self.stats()
        summary, src = summarize(self.frames, self.memory.snapshot(), self.alerts, stats, self.use_llm)
        self.index.set_run_summary(self.run_id, summary, src, stats)
        self.index.commit()
        return {"summary": summary, "summary_source": src, "stats": stats}

    def stats(self) -> dict:
        ents = self.memory.snapshot()
        sev = Counter(a.severity for a in self.alerts)
        return {
            "frames": len(self.frames),
            "start": self.frames[0].ts.isoformat() if self.frames else None,
            "end": self.frames[-1].ts.isoformat() if self.frames else None,
            "entities": len(ents),
            "by_type": dict(Counter(e["obj_type"] for e in ents)),
            "alerts": len(self.alerts),
            "alerts_by_severity": dict(sorted(sev.items(), key=lambda kv: SEV_ORDER[kv[0]])),
            "zones": sorted({f.telemetry.zone for f in self.frames}),
        }


SUMMARY_SYSTEM = ("You summarise a drone security feed for a property owner. Reply with exactly ONE "
                  "sentence (max 40 words), plain text, covering what happened and the most important alert.")


def summarize(frames, entities, alerts, stats, use_llm=True) -> tuple[str, str]:
    if not frames:
        return "No frames processed.", "template"
    ents = [f"{e['label']} ({e['visit_count']} visit{'s' if e['visit_count'] != 1 else ''})" for e in entities][:15]
    top = sorted(alerts, key=lambda a: SEV_ORDER[a.severity])[:5]
    span = f"{hhmm(frames[0].ts)}–{hhmm(frames[-1].ts)}"
    if use_llm:
        prompt = (f"Time span {span}, {len(frames)} frames, zones {stats['zones']}.\nEntities: {ents}\n"
                  f"Alerts: {[a.message for a in top]}\nSample captions: {[f.caption for f in frames[:: max(1, len(frames)//8)]][:8]}")
        out = llm.complete(prompt, system=SUMMARY_SYSTEM, model=config.EXPLAIN_MODEL, max_tokens=300,
                           effort="low", cache_tag="summary-v1")
        if out:
            return out, "llm"
    n_v = stats["by_type"].get("vehicle", 0)
    n_p = stats["by_type"].get("person", 0)
    alert_txt = f"; most serious alert: {top[0].message.rstrip('.')}" if top else "; no alerts raised"
    return (f"Between {span} the drone indexed {len(frames)} frames across {len(stats['zones'])} zones, "
            f"tracking {n_v} vehicle(s) and {n_p} person/group(s){alert_txt}.", "template")
