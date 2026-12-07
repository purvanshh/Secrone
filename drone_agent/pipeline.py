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
from .schema import Alert, FrameEvent, LogEvent

NOTABLE_ACTIONS = {"entering", "exiting", "climbing", "tampering", "unattended", "loading",
                   "unloading", "loitering", "running", "delivering"}


class Pipeline:
    def __init__(self, index: Index, run_id: str, name: str, source: str, description: str = "",
                 use_llm: bool = True):
        self.index, self.run_id, self.use_llm = index, run_id, use_llm
        self.memory = EntityMemory()
        self.rules = RuleEngine()
        self.recent: deque[str] = deque(maxlen=4)
        self.frames: list[FrameEvent] = []
        self.alerts: list[Alert] = []
        self.logs: list[LogEvent] = []
        index.reset_run(run_id)
        index.add_run(run_id, name, source, description)

    def _logs_for(self, frame: FrameEvent, resolutions) -> list[LogEvent]:
        out = []
        zl, t = config.zone_label(frame.telemetry.zone), hhmm(frame.ts)
        for r, det in zip(resolutions, frame.detections):
            e = r.entity
            label = e.label[:1].upper() + e.label[1:]
            if r.is_new_entity:
                msg, kind = f"{label} spotted at {zl}, {t}.", "arrival"
            elif r.is_new_visit:
                msg, kind = f"{label} seen again at {zl}, {t} (visit #{e.visit_count}).", "return"
            elif r.zone_changed:
                msg, kind = f"{label} moved to {zl}, {t}.", "zone_change"
            elif r.action_changed and det.action in NOTABLE_ACTIONS:
                msg, kind = f"{label} {det.action} at {zl}, {t}.", "action"
            else:
                continue
            out.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=e.entity_id, kind=kind, message=msg))
        return out

    def process(self, frame: FrameEvent) -> dict:
        resolutions = self.memory.resolve_frame(frame.detections, frame.ts, frame.telemetry.zone, frame.frame_id)
        self.memory.observe_absence(frame.telemetry.zone, frame.ts, {r.entity.entity_id for r in resolutions})
        logs = self._logs_for(frame, resolutions)
        alerts = self.rules.evaluate(RuleContext(frame, resolutions, self.memory))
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
