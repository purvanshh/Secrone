"""Streaming pipeline: one FrameEvent at a time, exactly as frames would arrive live.

    FrameEvent -> entity memory -> logs -> rule engine -> alerts (+ explanation) -> index

Nothing here looks ahead: every decision at frame N only uses frames <= N, which is what a
live drone feed requires. The whole-video context lives in EntityMemory + the index, not in
an LLM prompt.
"""
from __future__ import annotations

from collections import Counter, deque
from datetime import datetime

from . import config, explain, llm
from .entities import EntityMemory
from .index import SEV_ORDER, Index
from .rules import RuleContext, RuleEngine, hhmm, is_known_vehicle
from .scene import SceneTracker, clock


def duration(td) -> str:
    m = int(td.total_seconds() // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"
from .schema import Alert, FrameEvent, LogEvent

NOTABLE_ACTIONS = {"entering", "exiting", "climbing", "tampering", "unattended", "loading",
                   "unloading", "loitering", "running", "delivering", "opening_door", "closing_door",
                   "getting_out_of_vehicle", "getting_into_vehicle"}
ACTION_PHRASE = {"opening_door": "opening a garage door", "closing_door": "closing a garage door",
                 "getting_out_of_vehicle": "getting out of a vehicle",
                 "getting_into_vehicle": "getting into a vehicle"}


class Pipeline:
    def __init__(self, index: Index, run_id: str, name: str, source: str, description: str = "",
                 use_llm: bool = True, known_vehicles: list[dict] | None = None):
        self.index, self.run_id, self.use_llm = index, run_id, use_llm
        # allowlist for this run (default: the site file's known vehicles; [] = allowlist off)
        self.known_vehicles = config.KNOWN_VEHICLES if known_vehicles is None else known_vehicles
        self._last_hash: str | None = None
        self._frozen_since = None   # timestamp of the first of a run of identical frames
        self._frozen_logged = False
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
                verb = f" {act}" if act else ""
                msg, kind = (f"{label} seen again{verb} at {zl}, {t}: same vehicle last seen {clock(since)}, "
                             f"presumed {config.zone_label(pz)} for {duration(frame.ts - since)}."), "return"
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
            if kind in ("arrival", "return") and e.obj_type == "vehicle" and is_known_vehicle(e.attrs, self.known_vehicles):
                msg = msg[:-1] + "; known vehicle on the allowlist, so logged with no alert."
            out.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=e.entity_id, kind=kind, message=msg))
        return out

    def _feed_state(self, frame: FrameEvent) -> tuple[bool, float, float | None]:
        """Frozen-feed check by frame hash. Returns (repeat, frozen_seconds, recovered_after_seconds).
        A frame whose image hash equals the previous frame's carries no new observation."""
        repeat = bool(frame.frame_hash) and frame.frame_hash == self._last_hash
        recovered = None
        if repeat:
            frozen_s = (frame.ts - self._frozen_since).total_seconds()
        else:
            if self._frozen_since is not None and self.frames:
                span = (self.frames[-1].ts - self._frozen_since).total_seconds()
                if span >= config.FROZEN_FEED_SECONDS:
                    recovered = span
            self._frozen_since = frame.ts
            self._frozen_logged = False
            frozen_s = 0.0
        self._last_hash = frame.frame_hash
        return repeat, frozen_s, recovered

    def process(self, frame: FrameEvent) -> dict:
        repeat, frozen_s, recovered = self._feed_state(frame)
        if repeat:
            # stale image: no entity updates, no absence inference, no presumptions, no fixture checks
            resolutions, presumed, logs = [], [], []
            scene = None
            rule_frame = frame.model_copy(update={"detections": []})
            if frozen_s >= config.FROZEN_FEED_SECONDS and not self._frozen_logged:
                self._frozen_logged = True
                logs.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=None, kind="telemetry",
                                     message=f"Feed frozen: identical frames since {clock(self._frozen_since)}; "
                                             f"absence and presence inference paused."))
        else:
            rule_frame = frame
            resolutions = self.memory.resolve_frame(frame.detections, frame.ts, frame.telemetry.zone, frame.frame_id)
            presumed = self.memory.observe_absence(frame.telemetry.in_view(), frame.ts,
                                                   {r.entity.entity_id for r in resolutions})
            scene = self.scene.observe(frame)
            for r, is_fix in zip(resolutions, scene.fixture):
                if is_fix:
                    r.entity.fixture = True
            logs = self._logs_for(frame, resolutions, scene.fixture) + scene.logs
            if recovered is not None:
                logs.insert(0, LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=None, kind="telemetry",
                                        message=f"Feed recovered at {clock(frame.ts)} after {recovered:.0f} s frozen."))
        for e in presumed:
            logs.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=e.entity_id, kind="presumed",
                                 message=f"{e.label[:1].upper() + e.label[1:]} out of view, presumed "
                                         f"{config.zone_label(e.presumed_zone)} (last seen {clock(e.last_seen)} at "
                                         f"{config.zone_label(e.last_zone)}); status {e.status}."))
        self._prev_source = frame.source
        alerts = self.rules.evaluate(RuleContext(
            rule_frame, resolutions, self.memory, scene.fixture if scene else [], scene.persisted if scene else [],
            scene.streak if scene else [], known_vehicles=self.known_vehicles, feed_frozen_s=frozen_s,
            feed_frozen_since=self._frozen_since if repeat else None, feed_recovered_after_s=recovered))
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
        summary, src = summarize(self.frames, self.memory.snapshot(), self.alerts, stats, self.use_llm, self.logs)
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


SUMMARY_SYSTEM = ("You summarise a drone security feed for a property owner from its EVENT LOG and the FINAL STATE "
                  "of each tracked vehicle and person. Reply with exactly ONE sentence (max 45 words), plain text. "
                  "Say what happened, where each vehicle ended up (for example, presumed inside a garage) and the "
                  "most important alert, or that no alert was raised. Use only the facts given.")


def final_state(e: dict) -> str:
    """Explicit end-of-feed state for one entity, e.g. 'Light blue sedan [V3]: departed, last seen 18:31 at
    main gate, exiting; earlier presumed inside left garage 14:00:26 to 18:30:00 (269.6 min)'."""
    last = clock(datetime.fromisoformat(e["last_seen"]))
    where = config.zone_label(e["last_zone"])
    act = f", {e['last_action'].replace('_', ' ')}" if e.get("last_action") else ""
    if e.get("presumed_zone"):
        st = (f"out of view, presumed {config.zone_label(e['presumed_zone'])} since "
              f"{clock(datetime.fromisoformat(e['presumed_since']))}")
    elif e["status"] == "absent":
        st = f"no longer in view: last seen {last} at {where}{act}"
    else:
        st = f"still in view at the end: last seen {last} at {where}{act}"
    stays = "; ".join(f"earlier presumed {config.zone_label(s['zone'])} {s['from'][11:19]} to {s['to'][11:19]} "
                      f"({s['minutes']} min)" for s in e.get("stays", []))
    return f"{e['label']} [{e['entity_id']}]: {st}" + (f"; {stays}" if stays else "")


def summarize(frames, entities, alerts, stats, use_llm=True, logs=None) -> tuple[str, str]:
    """One-sentence summary built from the event log + final entity states (not raw captions), so it
    reflects what the agent concluded across the whole feed (e.g. a car presumed inside a garage)."""
    if not frames:
        return "No frames processed.", "template"
    tracked = [e for e in entities if not e.get("fixture")]
    finals = [final_state(e) for e in tracked][:20]
    top = sorted(alerts, key=lambda a: SEV_ORDER[a.severity])[:5]
    span = f"{hhmm(frames[0].ts)}–{hhmm(frames[-1].ts)}"
    events = [lg.message for lg in (logs or []) if lg.kind != "fixture"][:60]
    if use_llm:
        prompt = (f"Time span {span}, {len(frames)} frames.\nEvent log:\n" + "\n".join(events) +
                  f"\nFinal states:\n" + "\n".join(finals) + f"\nAlerts: {[a.message for a in top] or 'none'}")
        out = llm.complete(prompt, system=SUMMARY_SYSTEM, model=config.EXPLAIN_MODEL, max_tokens=300,
                           effort="low", cache_tag="summary-v2")
        if out:
            return out, "llm"
    veh = [e for e in tracked if e["obj_type"] == "vehicle"]
    where = "; ".join(f"{e['label']} {e['status']}" for e in veh[:4])
    alert_txt = f"most serious alert: {top[0].message.rstrip('.')}" if top else "no alerts raised"
    return (f"Between {span} the drone indexed {len(frames)} frames, tracking {len(veh)} vehicle(s) and "
            f"{sum(e['obj_type'] == 'person' for e in tracked)} person(s)" + (f" ({where})" if where else "") +
            f"; {alert_txt}.", "template")
