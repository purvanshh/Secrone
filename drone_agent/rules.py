"""Deterministic alert rules.

Design decision: rules DECIDE whether an alert fires; the LLM only EXPLAINS it afterwards
(see `explain.py`). A probabilistic model should never be the thing that silently drops a
perimeter-breach alert, and every alert here can be traced to a threshold in `config.py`.

Each rule is a small function `(ctx) -> list[Alert]`. Adding a rule = adding a function to RULES.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from . import config
from .entities import EntityMemory, Resolution, _norm, _subtype_compatible
from .schema import Alert, FrameEvent


def is_after_hours(ts: datetime) -> bool:
    h = ts.hour
    return h >= config.AFTER_HOURS_START or h < config.AFTER_HOURS_END


def hhmm(ts: datetime) -> str:
    return ts.strftime("%H:%M")


@dataclass
class RuleContext:
    frame: FrameEvent
    resolutions: list[Resolution]
    memory: EntityMemory
    fixture: list[bool] = field(default_factory=list)    # per detection, from SceneTracker
    persisted: list[bool] = field(default_factory=list)  # per detection: seen for >= PERSIST_SECONDS
    streak: list[int] = field(default_factory=list)      # per detection, consecutive frames seen
    known_vehicles: list[dict] = field(default_factory=list)   # allowlist for this run
    feed_frozen_s: float = 0.0                            # seconds of identical frames so far (0 = live)
    feed_frozen_since: datetime | None = None
    feed_recovered_after_s: float | None = None           # set on the first changed frame after a freeze

    @property
    def zone(self) -> str:
        return self.frame.telemetry.zone

    @property
    def ts(self) -> datetime:
        return self.frame.ts


def is_known_vehicle(attrs: dict, allowlist: list[dict]) -> bool:
    """Allowlist match on subtype + colour (both must be known and agree). No plates, so a look-alike
    car of the same colour and body type would also match: documented limitation."""
    for k in allowlist:
        sub, col = attrs.get("subtype"), attrs.get("color")
        if sub and col and _subtype_compatible(sub.lower(), k["subtype"]) and _norm("color", col) == _norm("color", k["color"]):
            return True
    return False


def _alert(ctx: RuleContext, rule_id: str, category: str, severity: str, message: str,
           entity_id: str | None = None, **evidence) -> Alert:
    return Alert(rule_id=rule_id, category=category, severity=severity, ts=ctx.ts,
                 zone=ctx.zone, entity_id=entity_id, frame_id=ctx.frame.frame_id,
                 message=message, evidence=evidence)


# ---------------------------------------------------------------- security rules
def rule_loitering(ctx: RuleContext) -> list[Alert]:
    out = []
    for r in ctx.resolutions:
        e = r.entity
        if e.obj_type != "person":
            continue
        dwell = e.dwell_minutes(ctx.ts)
        if dwell >= config.LOITER_MINUTES:
            sev = "high" if is_after_hours(ctx.ts) or config.ZONES[ctx.zone]["restricted"] else "medium"
            out.append(_alert(ctx, "LOITERING", "security", sev,
                              f"Person loitering at {config.zone_label(ctx.zone)}, {hhmm(ctx.ts)} "
                              f"({dwell:.0f} min).", e.entity_id, dwell_min=round(dwell, 1),
                              after_hours=is_after_hours(ctx.ts)))
    return out


def rule_after_hours_person(ctx: RuleContext) -> list[Alert]:
    if not is_after_hours(ctx.ts):
        return []
    out = []
    for r in ctx.resolutions:
        e = r.entity
        if e.obj_type != "person" or not r.is_new_visit:
            continue
        restricted = config.ZONES[ctx.zone]["restricted"]
        out.append(_alert(ctx, "AFTER_HOURS_PERSON", "security", "high" if restricted else "medium",
                          f"{e.label[:1].upper() + e.label[1:]} detected at {config.zone_label(ctx.zone)} "
                          f"after hours, {hhmm(ctx.ts)}.", e.entity_id, restricted_zone=restricted))
    return out


def rule_perimeter_breach(ctx: RuleContext) -> list[Alert]:
    out = []
    for r, det in zip(ctx.resolutions, ctx.frame.detections):
        if det.obj_type != "person":
            continue
        if det.action in ("climbing", "tampering") or ctx.zone in config.PERIMETER_ZONES:
            sev = "critical" if det.action in ("climbing", "tampering") else "high"
            verb = {"climbing": "climbing the fence", "tampering": "tampering with an entry point"}.get(
                det.action, "at the fence line")
            out.append(_alert(ctx, "PERIMETER_BREACH", "security", sev,
                              f"Person {verb} at {config.zone_label(ctx.zone)}, {hhmm(ctx.ts)}.",
                              r.entity.entity_id, action=det.action))
    return out


def rule_after_hours_vehicle(ctx: RuleContext) -> list[Alert]:
    if not is_after_hours(ctx.ts):
        return []
    return [_alert(ctx, "AFTER_HOURS_VEHICLE", "security", "medium",
                   f"{r.entity.label} arrived at {config.zone_label(ctx.zone)} after hours, {hhmm(ctx.ts)}.",
                   r.entity.entity_id)
            for r in ctx.resolutions if r.entity.obj_type == "vehicle" and r.is_new_visit
            and not is_known_vehicle(r.entity.attrs, ctx.known_vehicles)]


def rule_repeat_vehicle(ctx: RuleContext) -> list[Alert]:
    out = []
    for r in ctx.resolutions:
        e = r.entity
        if e.obj_type != "vehicle" or not r.is_new_visit or r.is_new_entity \
                or is_known_vehicle(e.attrs, ctx.known_vehicles):
            continue
        same_day = [v for v in e.visits if v.start.date() == ctx.ts.date()]
        if len(same_day) >= 2:
            times = ", ".join(hhmm(v.start) for v in same_day)
            n = len(same_day)
            word = {2: "twice", 3: "three times"}.get(n, f"{n} times")
            out.append(_alert(ctx, "REPEAT_VEHICLE", "notice", "medium" if is_after_hours(ctx.ts) else "low",
                              f"{e.label} entered {word} today ({times}).", e.entity_id, visits=n))
    return out


def rule_unattended_object(ctx: RuleContext) -> list[Alert]:
    """Fires only for an object that is NOT a scene fixture and has persisted for PERSIST_SECONDS.
    Both checks are deterministic (scene.py), never the VLM's call, and identical for every feed."""
    out = []
    for i, (r, det) in enumerate(zip(ctx.resolutions, ctx.frame.detections)):
        if det.obj_type != "object" or det.action != "unattended":
            continue
        is_fixture = ctx.fixture[i] if i < len(ctx.fixture) else False
        persisted = ctx.persisted[i] if i < len(ctx.persisted) else True
        streak = ctx.streak[i] if i < len(ctx.streak) else 1
        if is_fixture or not persisted:
            continue
        zone = det.zone or ctx.zone
        out.append(_alert(ctx, "UNATTENDED_OBJECT", "security", "medium",
                          f"Unattended {det.subtype or 'object'} at {config.zone_label(zone)}, {hhmm(ctx.ts)}.",
                          r.entity.entity_id, frames_seen=streak))
    return out


def rule_group_after_hours(ctx: RuleContext) -> list[Alert]:
    if not is_after_hours(ctx.ts):
        return []
    people = sum(d.count for d in ctx.frame.detections if d.obj_type == "person")
    if people >= config.GROUP_SIZE:
        return [_alert(ctx, "GROUP_AFTER_HOURS", "security", "high",
                       f"Group of {people} people at {config.zone_label(ctx.zone)} after hours, {hhmm(ctx.ts)}.",
                       None, people=people)]
    return []


# ---------------------------------------------------------------- drone safety rules
def rule_battery(ctx: RuleContext) -> list[Alert]:
    b = ctx.frame.telemetry.battery_pct
    if b <= config.BATTERY_CRIT_PCT:
        return [_alert(ctx, "BATTERY_CRITICAL", "safety", "critical",
                       f"Drone battery critical ({b:.0f}%) at {config.zone_label(ctx.zone)}, {hhmm(ctx.ts)}.",
                       battery_pct=b)]
    if b <= config.BATTERY_WARN_PCT:
        return [_alert(ctx, "BATTERY_LOW", "safety", "medium",
                       f"Drone battery low ({b:.0f}%), {hhmm(ctx.ts)}.", battery_pct=b)]
    return []


def rule_wind(ctx: RuleContext) -> list[Alert]:
    w = ctx.frame.telemetry.wind_mps
    if w >= config.WIND_CRIT_MPS:
        return [_alert(ctx, "WIND_CRITICAL", "safety", "critical",
                       f"Wind {w:.0f} m/s exceeds safe flight limit, {hhmm(ctx.ts)}.", wind_mps=w)]
    if w >= config.WIND_WARN_MPS:
        return [_alert(ctx, "WIND_HIGH", "safety", "medium",
                       f"High wind {w:.0f} m/s at {config.zone_label(ctx.zone)}, {hhmm(ctx.ts)}.", wind_mps=w)]
    return []


def rule_gps(ctx: RuleContext) -> list[Alert]:
    if not ctx.frame.telemetry.gps_ok:
        return [_alert(ctx, "GPS_LOSS", "safety", "critical",
                       f"GPS signal lost near {config.zone_label(ctx.zone)}, {hhmm(ctx.ts)}.")]
    return []


def rule_altitude(ctx: RuleContext) -> list[Alert]:
    a = ctx.frame.telemetry.alt_m
    if a > config.MAX_ALT_M:
        return [_alert(ctx, "ALTITUDE_LIMIT", "safety", "high",
                       f"Drone altitude {a:.0f} m exceeds {config.MAX_ALT_M:.0f} m ceiling, {hhmm(ctx.ts)}.", alt_m=a)]
    return []


def rule_feed_frozen(ctx: RuleContext) -> list[Alert]:
    if ctx.feed_frozen_s < config.FROZEN_FEED_SECONDS:
        return []
    since = ctx.feed_frozen_since.strftime("%H:%M:%S")
    return [_alert(ctx, "FEED_FROZEN", "safety", "high",
                   f"Feed frozen since {since} ({ctx.feed_frozen_s:.0f} s of identical frames): "
                   f"observations unreliable.", frozen_since=since, frozen_s=ctx.feed_frozen_s)]


def rule_feed_recovered(ctx: RuleContext) -> list[Alert]:
    if ctx.feed_recovered_after_s is None:
        return []
    return [_alert(ctx, "FEED_RECOVERED", "safety", "info",
                   f"Feed recovered at {ctx.ts.strftime('%H:%M:%S')} after {ctx.feed_recovered_after_s:.0f} s "
                   f"frozen; observations resumed.", frozen_s=ctx.feed_recovered_after_s)]


RULES: list[Callable[[RuleContext], list[Alert]]] = [
    rule_perimeter_breach, rule_loitering, rule_after_hours_person, rule_group_after_hours,
    rule_after_hours_vehicle, rule_repeat_vehicle, rule_unattended_object,
    rule_battery, rule_wind, rule_gps, rule_altitude, rule_feed_frozen, rule_feed_recovered,
]


class RuleEngine:
    """Runs all rules per frame and suppresses repeats (same rule + same subject within cooldown)."""

    def __init__(self, cooldown_min: float = config.ALERT_COOLDOWN_MINUTES):
        self.cooldown = timedelta(minutes=cooldown_min)
        self._last_fired: dict[tuple[str, str], datetime] = {}

    def evaluate(self, ctx: RuleContext) -> list[Alert]:
        fired = []
        for rule in RULES:
            for alert in rule(ctx):
                # safety alerts are keyed per drone, security per entity (or zone if no entity)
                subject = "drone" if alert.category == "safety" else (alert.entity_id or alert.zone or "-")
                key = (alert.rule_id, subject)
                last = self._last_fired.get(key)
                if last is not None and ctx.ts - last < self.cooldown:
                    continue
                self._last_fired[key] = ctx.ts
                fired.append(alert)
        # a breach already says "person at the fence"; don't also page for "person after hours"
        breached = {a.entity_id for a in fired if a.rule_id == "PERIMETER_BREACH"}
        return [a for a in fired if not (a.rule_id == "AFTER_HOURS_PERSON" and a.entity_id in breached)]
