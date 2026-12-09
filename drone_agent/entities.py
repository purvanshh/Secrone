"""Entity memory: decides whether a detection is something we've already seen.

This is what makes "a blue Ford F150 entered TWICE today" possible: the truck in frame 40 and
the truck in frame 900 must resolve to the same entity, and the gap between them must be
recognised as two separate visits rather than one long stay.

Matching is attribute-based and deterministic:
  * hard conflicts reject a candidate (different type, colour, make, model or subtype),
  * remaining candidates are scored by how many attributes agree + recency + same zone,
  * one entity can't be claimed by two detections in the same frame (so two white sedans
    side by side become two entities),
  * a match with no distinguishing attributes on either side (e.g. a bare "person") is only
    accepted if the entity was seen very recently — otherwise we'd merge every stranger.

Known failure modes (documented in the report): two identical vehicles seen at different
times merge into one; a person who changes jacket splits into two; VLM colour noise
(silver vs white vs grey) can split a vehicle. `COLOR_EQUIV` softens the last one.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import config
from .schema import Detection

COLOR_EQUIV = {"grey": "silver", "gray": "silver", "silver": "silver", "navy": "blue",
               "maroon": "red", "dark": "black", "beige": "white"}
ATTRS = ("subtype", "color", "make", "model")
SAME_SUBTYPE = {"car": {"sedan", "coupe", "hatchback", "suv", "car"}, "truck": {"truck", "pickup"}}
# Shades that are COMPATIBLE (no hard conflict) but only score half a point: VLMs drift between
# "light blue" and "blue" on the same car frame to frame, while blue vs red is still a real conflict.
COLOR_FAMILY = {"light blue": "blue", "dark blue": "blue", "blue": "blue"}


def _norm(attr: str, v: str | None) -> str | None:
    if v is None:
        return None
    v = v.lower()
    if attr == "color":
        return COLOR_EQUIV.get(v, v)
    return v


def color_matches(query: str | None, value: str | None) -> bool:
    """Query-side colour match with the same normalisation as entity matching: "blue" matches blue,
    light blue, dark blue and navy; "light blue" matches only light blue."""
    if not query:
        return True
    q, v = _norm("color", query.replace("_", " ")), _norm("color", (value or "").replace("_", " ") or None)
    return v is not None and (q == v or COLOR_FAMILY.get(v, v) == q)


def _subtype_compatible(a: str | None, b: str | None) -> bool:
    if not a or not b or a == b:
        return True
    return any(a in fam | {k} and b in fam | {k} for k, fam in SAME_SUBTYPE.items())


@dataclass
class Visit:
    start: datetime
    end: datetime
    zones: list[str] = field(default_factory=list)
    frame_ids: list[int] = field(default_factory=list)


@dataclass
class Entity:
    entity_id: str
    obj_type: str
    attrs: dict
    label: str
    first_seen: datetime
    last_seen: datetime
    last_zone: str
    zone_since: datetime          # when it arrived in its current zone (for dwell / loitering)
    last_action: str | None = None
    sightings: int = 0
    visits: list[Visit] = field(default_factory=list)
    ambiguous_matches: int = 0
    absent_since: datetime | None = None  # drone looked at its last zone and it wasn't there
    presumed_zone: str | None = None      # out of view but presumed here (e.g. inside a garage it entered)
    presumed_since: datetime | None = None
    stays: list[dict] = field(default_factory=list)  # completed presumed stays: zone, from, to, minutes
    fixture: bool = False                 # a scene fixture (planter, barrel...), not a tracked visitor

    @property
    def status(self) -> str:
        if self.presumed_zone:
            return f"{'inside_garage' if self.presumed_zone in config.GARAGE_INTERIORS else self.presumed_zone} (presumed)"
        return "absent" if self.absent_since else "present"

    @property
    def visit_count(self) -> int:
        return len(self.visits)

    def dwell_minutes(self, now: datetime) -> float:
        return (now - self.zone_since).total_seconds() / 60

    def to_dict(self) -> dict:
        return {
            "entity_id": self.entity_id, "obj_type": self.obj_type, "label": self.label,
            "attrs": self.attrs, "first_seen": self.first_seen.isoformat(),
            "last_seen": self.last_seen.isoformat(), "last_zone": self.last_zone, "last_action": self.last_action,
            "sightings": self.sightings, "visit_count": self.visit_count,
            "ambiguous_matches": self.ambiguous_matches, "status": self.status, "fixture": self.fixture,
            "presumed_zone": self.presumed_zone,
            "presumed_since": self.presumed_since.isoformat() if self.presumed_since else None,
            "stays": self.stays,
            "visits": [{"start": v.start.isoformat(), "end": v.end.isoformat(),
                        "zones": list(dict.fromkeys(v.zones)), "frame_ids": v.frame_ids}
                       for v in self.visits],
        }


@dataclass
class Resolution:
    entity: Entity
    is_new_entity: bool
    is_new_visit: bool
    zone_changed: bool
    action_changed: bool
    ambiguous: bool = False
    presumed_from: tuple[str, datetime] | None = None  # (zone, since) if it reappeared from a presumed place


class EntityMemory:
    def __init__(self, visit_gap_min: float = config.VISIT_GAP_MINUTES,
                 anon_match_window_min: float = 2.0):
        self.entities: dict[str, Entity] = {}
        self.visit_gap = timedelta(minutes=visit_gap_min)
        self.anon_window = timedelta(minutes=anon_match_window_min)
        self._counters: dict[str, int] = {}

    # -- matching ---------------------------------------------------------------
    def _score(self, det: Detection, ent: Entity, ts: datetime, zone: str) -> float | None:
        if ent.obj_type != det.obj_type:
            return None
        agree = 0
        for a in ATTRS:
            dv, ev = _norm(a, getattr(det, a)), _norm(a, ent.attrs.get(a))
            if dv and ev:
                if a == "subtype":
                    if not _subtype_compatible(dv, ev):
                        return None
                    agree += 1
                elif a == "color" and dv != ev and COLOR_FAMILY.get(dv, dv) == COLOR_FAMILY.get(ev, ev):
                    agree += 0.5
                elif dv != ev:
                    return None
                else:
                    agree += 2 if a in ("make", "model") else 1
        gap = ts - ent.last_seen
        if agree == 0:
            # nothing distinguishing: only continue a recent track — anywhere within a couple of
            # minutes, or in the SAME zone within the visit gap (drone holding station on someone)
            if gap > self.anon_window and not (zone == ent.last_zone and gap <= self.visit_gap
                                               and ent.absent_since is None):
                return None
            if det.obj_type == "person" and det.count != ent.attrs.get("count", 1):
                return None
        recency = max(0.0, 1.0 - gap.total_seconds() / (6 * 3600))  # decays over 6h
        return agree + recency + (0.5 if zone == ent.last_zone else 0.0)

    def resolve_frame(self, dets: list[Detection], ts: datetime, zone: str,
                      frame_id: int) -> list[Resolution]:
        """Assign every detection in one frame to an entity (existing or new)."""
        frame_zone = zone
        claimed: set[str] = set()
        out: list[Resolution] = []
        # most specific detections pick first so a bare "car" can't steal the "Blue Ford F150"
        order = sorted(range(len(dets)), key=lambda i: -sum(bool(getattr(dets[i], a)) for a in ATTRS))
        results: dict[int, Resolution] = {}
        n_people = sum(1 for d in dets if d.obj_type == "person")
        for i in order:
            det = dets[i]
            zone = det.zone or frame_zone
            cont = self._person_continuity(det, ts, claimed, n_people)
            if cont is not None:
                scored = [cont]
            else:
                scored = [(s, e) for e in self.entities.values()
                          if e.entity_id not in claimed and (s := self._score(det, e, ts, zone)) is not None]
            scored.sort(key=lambda x: -x[0])
            ambiguous = len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 0.25
            if scored:
                res = self._update(scored[0][1], det, ts, zone, frame_id, ambiguous)
            else:
                res = self._create(det, ts, zone, frame_id)
            claimed.add(res.entity.entity_id)
            det.entity_id = res.entity.entity_id
            results[i] = res
        for i in range(len(dets)):
            out.append(results[i])
        return out

    def _person_continuity(self, det: Detection, ts: datetime, claimed: set[str],
                           n_people: int) -> tuple[float, Entity] | None:
        """People are tracked by continuity first. VLM clothing colour drifts frame to frame (black,
        dark blue, brown for the same jacket), so colour must not split one person into several.
        Exactly one person detected now + exactly one person entity seen within PERSIST_SECONDS ->
        same person, whatever the colour. With several recent candidates, appearance breaks the tie
        (colour agreement first, then recency). Returns None to fall back to normal matching."""
        if det.obj_type != "person":
            return None
        window = timedelta(seconds=config.PERSIST_SECONDS)
        recent = [e for e in self.entities.values() if e.obj_type == "person" and e.entity_id not in claimed
                  and timedelta(0) < ts - e.last_seen <= window and e.attrs.get("count", 1) == det.count]
        if not recent:
            return None
        if len(recent) == 1 and n_people == 1:
            return (1.0, recent[0])
        dc = _norm("color", det.color)

        def tie_key(e: Entity):
            same_color = dc is not None and dc == _norm("color", e.attrs.get("color"))
            return (same_color, e.last_seen)
        best = max(recent, key=tie_key)
        return (1.0, best)

    # -- state updates ------------------------------------------------------------
    def _new_id(self, obj_type: str) -> str:
        prefix = {"person": "P", "vehicle": "V", "animal": "A", "object": "O"}[obj_type]
        self._counters[prefix] = self._counters.get(prefix, 0) + 1
        return f"{prefix}{self._counters[prefix]}"

    def _create(self, det: Detection, ts: datetime, zone: str, frame_id: int) -> Resolution:
        attrs = {a: getattr(det, a) for a in ATTRS if getattr(det, a)}
        attrs["count"] = det.count
        ent = Entity(entity_id=self._new_id(det.obj_type), obj_type=det.obj_type, attrs=attrs,
                     label=det.label(), first_seen=ts, last_seen=ts, last_zone=zone,
                     zone_since=ts, last_action=det.action, sightings=1,
                     visits=[Visit(start=ts, end=ts, zones=[zone], frame_ids=[frame_id])])
        self.entities[ent.entity_id] = ent
        return Resolution(ent, True, True, False, False)

    def _update(self, ent: Entity, det: Detection, ts: datetime, zone: str, frame_id: int,
                ambiguous: bool) -> Resolution:
        gap = ts - ent.last_seen
        # A patrol drone sees each zone only intermittently, so "not seen for a while" is NOT
        # evidence of leaving (a parked car seen at 09:00 and 13:00 is one visit). A new visit
        # needs departure evidence: it was seen exiting, or the drone re-checked its last zone
        # and it was gone, or it's seen entering again after a long gap.
        # an absence shorter than PERSIST_SECONDS is perception noise (one missed frame), not a departure
        departed = ent.last_action == "exiting" or (
            ent.absent_since is not None and gap > timedelta(seconds=config.PERSIST_SECONDS))
        new_visit = gap > timedelta(0) and (
            (departed and det.action != "exiting")
            or (gap > self.visit_gap and det.action == "entering"))
        presumed_from = (ent.presumed_zone, ent.presumed_since) if ent.presumed_zone else None
        if presumed_from:
            ent.stays.append({"zone": ent.presumed_zone, "from": ent.presumed_since.isoformat(timespec="seconds"),
                              "to": ts.isoformat(timespec="seconds"),
                              "minutes": round((ts - ent.presumed_since).total_seconds() / 60, 1)})
        ent.absent_since = ent.presumed_zone = ent.presumed_since = None
        zone_changed = zone != ent.last_zone
        action_changed = det.action != ent.last_action
        if new_visit:
            ent.visits.append(Visit(start=ts, end=ts, zones=[zone], frame_ids=[frame_id]))
            ent.zone_since = ts
        else:
            v = ent.visits[-1]
            v.end = ts
            v.zones.append(zone)
            v.frame_ids.append(frame_id)
            if zone_changed:
                ent.zone_since = ts
        # enrich attributes we didn't know before (e.g. make read on a closer pass)
        for a in ATTRS:
            if getattr(det, a) and not ent.attrs.get(a):
                ent.attrs[a] = getattr(det, a)
                ent.label = Detection(obj_type=ent.obj_type, **{k: ent.attrs.get(k) for k in ATTRS},
                                      count=ent.attrs.get("count", 1)).label()
        ent.last_seen, ent.last_zone, ent.last_action = ts, zone, det.action
        ent.sightings += 1
        if ambiguous:
            ent.ambiguous_matches += 1
        return Resolution(ent, False, new_visit, zone_changed and not new_visit, action_changed, ambiguous,
                          presumed_from)

    def observe_absence(self, zones_in_view, ts: datetime, present_ids: set[str]) -> list[Entity]:
        """The drone can see `zones_in_view`: anything last seen in one of them that isn't in this frame
        is gone from there. Zones NOT in view are never used as evidence of absence.

        Object permanence: a vehicle that vanishes while at a garage doorway (or inside a garage) has not
        departed; it is presumed inside that garage from its last-seen time. Returns newly presumed entities."""
        in_view = {zones_in_view} if isinstance(zones_in_view, str) else set(zones_in_view)
        presumed = []
        for e in self.entities.values():
            if e.last_zone not in in_view or e.entity_id in present_ids or ts <= e.last_seen \
                    or e.absent_since is not None or e.presumed_zone is not None:
                continue
            inside = config.GARAGE_DOORWAYS.get(e.last_zone) or (
                e.last_zone if e.last_zone in config.GARAGE_INTERIORS else None)
            if e.obj_type == "vehicle" and inside:
                e.presumed_zone, e.presumed_since = inside, e.last_seen
                presumed.append(e)
            else:
                e.absent_since = ts
        return presumed

    def snapshot(self) -> list[dict]:
        return [e.to_dict() for e in self.entities.values()]
