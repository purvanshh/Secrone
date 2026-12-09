"""Scene memory for fixed things: fixture baseline, object persistence and door state.

All deterministic code, not prompt wording, and no branching on where a frame came from:
  * Time-based persistence. An object must persist for PERSIST_SECONDS before it can raise
    UNATTENDED_OBJECT. Converted to frames with the feed's sampling interval:
    frames_needed = ceil(PERSIST_SECONDS / interval). At 1 fps that is 3 frames; a sparse feed (one
    frame per patrol pass, minutes apart) needs 1.
  * Fixture baseline. Seeded from the per-zone fixture inventory in the site file. A continuous feed
    (sampling interval <= PERSIST_SECONDS) also learns fixtures from the first SCENE_BASELINE_FRAMES
    patrol frames of each camera view. Sparse feeds can't learn: one frame is not a baseline.
  * Missing fixtures. Logged only when the fixture's kind is absent from everything in view for
    PERSIST_SECONDS, the camera is in patrol mode and the fixture's zone is in view. Otherwise nothing.
    Presence is checked across all zones in view, not the exact zone, because the VLM's landmark
    position for a planter along the wall drifts between "yard", "building_wall" and a doorway.
  * Doors. A door state is only logged once it holds DOOR_CONFIRM_FRAMES consecutive frames;
    "unknown" (door out of view) neither confirms nor breaks a state.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from . import config
from .schema import Detection, FrameEvent, LogEvent

# The ONE normalisation table: VLM and sim wording -> one family per kind of thing, so "potted plant"
# and "planter" are one fixture, and the same small black box called "box", "package" or "equipment" in
# different frames stays one object. Trade-off: a genuinely new package of the same colour as a box
# fixture in view would be treated as that fixture.
FAMILY = {"potted plant": "planter", "planter box": "planter", "plant": "planter", "pot": "planter",
          "drum": "barrel", "keg": "barrel",
          "backpack": "bag", "suitcase": "bag",
          "package": "box", "parcel": "box", "equipment": "box", "case": "box", "device": "box",
          "light": "light fixture", "lamp": "light fixture"}


def family(d: Detection) -> str:
    sub = (d.subtype or "object").lower()
    return FAMILY.get(sub, sub)


def clock(ts: datetime) -> str:
    return ts.strftime("%H:%M:%S") if ts.second else ts.strftime("%H:%M")


def frames_needed(interval_s: float | None) -> int:
    """PERSIST_SECONDS expressed in frames of a feed sampled every `interval_s` seconds."""
    if not interval_s or interval_s <= 0:
        return 1  # first frame of a sparse feed: no interval known, one frame is one observation
    return max(1, math.ceil(config.PERSIST_SECONDS / interval_s - 1e-9))


@dataclass
class Fixture:
    kind: str
    color: str | None
    zone: str
    origin: str                      # "inventory" or "learned"
    track_missing: bool = True       # False for things the VLM isn't asked to list (wall signs, lights)
    missing_frames: int = 0
    missing_logged: bool = False

    def matches(self, kind: str, color: str | None) -> bool:
        return kind == self.kind and (self.color is None or color is None or color == self.color)


@dataclass
class DoorTrack:
    confirmed: str | None = None
    candidate: str | None = None
    streak: int = 0
    since: datetime | None = None


@dataclass
class SceneReport:
    fixture: list[bool] = field(default_factory=list)    # per detection index
    persisted: list[bool] = field(default_factory=list)  # per detection index (objects only)
    streak: list[int] = field(default_factory=list)      # per detection index, consecutive frames seen
    logs: list[LogEvent] = field(default_factory=list)


class SceneTracker:
    def __init__(self, inventory: dict[str, list[dict]] | None = None):
        inventory = config.SITE_FIXTURES if inventory is None else inventory
        self.fixtures: list[Fixture] = [Fixture(f["kind"], f.get("color"), zone, "inventory",
                                                f.get("track_missing", True))
                                        for zone, items in inventory.items() for f in items]
        self.streaks: dict[tuple[str, str], int] = {}
        self.doors = {"left": DoorTrack(), "right": DoorTrack()}
        self.prev_ts: datetime | None = None
        self.prev_view: str | None = None
        self.learn_run: dict[str, int] = {}        # view -> continuous patrol frames seen while learning
        self.learned_views: set[str] = set()
        self._pending: list[tuple[str, str | None, str]] = []

    # ---------------------------------------------------------------- helpers
    def _interval(self, frame: FrameEvent) -> float | None:
        if frame.sample_interval_s:
            return frame.sample_interval_s
        return (frame.ts - self.prev_ts).total_seconds() if self.prev_ts else None

    @staticmethod
    def scene_zones(zone: str, in_view: set[str]) -> set[str]:
        """Zones whose fixtures apply to this frame: the zones in view plus, when the drone is zoomed into
        part of a patrol view (inspect mode), every zone of that enclosing patrol view. A fixture learned
        from the wide shot is still a fixture in the close-up."""
        zones = set(in_view)
        for v_zone, v in config.CAMERA_VIEWS.items():
            if v["camera_mode"] == "patrol" and zone in v["in_view"]:
                zones |= {v_zone, *v["in_view"]}
        return zones

    def is_fixture(self, kind: str, color: str | None, zones: set[str]) -> bool:
        return any(f.zone in zones and f.matches(kind, color) for f in self.fixtures)

    def _learn(self, items: list[tuple[str, str | None, str]]) -> None:
        for kind, color, zone in items:
            if not any(f.zone == zone and f.matches(kind, color) for f in self.fixtures):
                self.fixtures.append(Fixture(kind, color, zone, "learned"))

    # ---------------------------------------------------------------- main
    def observe(self, frame: FrameEvent) -> SceneReport:
        tel = frame.telemetry
        view, in_view = tel.zone, set(tel.in_view())
        interval = self._interval(frame)
        need = frames_needed(interval)
        objs = [(i, d, family(d), d.zone or view) for i, d in enumerate(frame.detections) if d.obj_type == "object"]
        self._baseline(frame, view, interval, [(k, d.color, z) for _, d, k, z in objs])

        rep = SceneReport(fixture=[False] * len(frame.detections), persisted=[False] * len(frame.detections),
                          streak=[0] * len(frame.detections))
        present_keys = {(k, z) for _, _, k, z in objs}
        for key in present_keys:
            self.streaks[key] = self.streaks.get(key, 0) + 1
        for key in list(self.streaks):
            if key not in present_keys and key[1] in in_view:
                self.streaks[key] = 0
        fixture_zones = self.scene_zones(view, in_view) if tel.camera_mode == "inspect" else in_view
        for i, d, k, z in objs:
            rep.fixture[i] = self.is_fixture(k, d.color, {z} | fixture_zones)
            rep.streak[i] = self.streaks[(k, z)]
            rep.persisted[i] = rep.streak[i] >= need

        rep.logs += self._missing(frame, in_view, need, [(k, d.color) for _, d, k, _ in objs])
        if frame.scene is not None:
            rep.logs += self._doors(frame)
        self.prev_ts, self.prev_view = frame.ts, view
        return rep

    def _baseline(self, frame: FrameEvent, view: str, interval: float | None, items) -> None:
        """Learn fixtures from the first N continuous patrol frames of a view. The first frame's objects
        are held until the second frame shows the feed is continuous."""
        if view in self.learned_views:
            return
        tel = frame.telemetry
        continuous_feed = interval is not None and interval <= config.PERSIST_SECONDS
        if tel.camera_mode != "patrol":
            self._pending = []
            self.learn_run.pop(view, None)
            return
        if self.prev_view != view or not continuous_feed:   # (re)start a run in this view
            self.learn_run[view] = 1
            self._pending = list(items)
            return
        self.learn_run[view] = self.learn_run.get(view, 1) + 1
        self._learn(self._pending + list(items))
        self._pending = []
        if self.learn_run[view] >= config.SCENE_BASELINE_FRAMES:
            self.learned_views.add(view)

    def _missing(self, frame: FrameEvent, in_view: set[str], need: int, seen) -> list[LogEvent]:
        """One log per kind (and colour) per frame, even if the inventory lists the same physical
        fixture under several zones (e.g. the black box sits between the yard and the left doorway)."""
        if frame.telemetry.camera_mode != "patrol" or not frame.fixture_census:
            return []
        missing, back = {}, {}
        for f in self.fixtures:
            if f.zone not in in_view or not f.track_missing:
                continue
            label = f"{f.color + ' ' if f.color else ''}{f.kind}"
            if any(f.matches(k, c) for k, c in seen):
                if f.missing_logged:
                    back.setdefault(label, []).append(config.zone_label(f.zone))
                f.missing_frames, f.missing_logged = 0, False
                continue
            f.missing_frames += 1
            if f.missing_frames >= need and not f.missing_logged:
                f.missing_logged = True
                missing.setdefault(label, []).append(config.zone_label(f.zone))
        t = clock(frame.ts)
        return ([self._log(frame, f"Fixture missing: {k} not seen at {' / '.join(z)} for {need} frame(s), {t}.")
                 for k, z in missing.items()] +
                [self._log(frame, f"Fixture back: {k} at {' / '.join(z)}, {t}.") for k, z in back.items()])

    def _doors(self, frame: FrameEvent) -> list[LogEvent]:
        out = []
        for side, state in (("left", frame.scene.left_door), ("right", frame.scene.right_door)):
            t = self.doors[side]
            if state == "unknown":
                continue
            if state == t.candidate:
                t.streak += 1
            else:
                t.candidate, t.streak, t.since = state, 1, frame.ts
            if t.streak == config.DOOR_CONFIRM_FRAMES and state != t.confirmed:
                words = state.replace("_", " ")
                msg = (f"{side.title()} garage door {words} (first observed), {clock(t.since)}." if t.confirmed is None
                       else f"{side.title()} garage door changed from {t.confirmed.replace('_', ' ')} to {words}, "
                            f"{clock(t.since)}.")
                t.confirmed = state
                out.append(LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=None, kind="door", message=msg))
        return out

    @staticmethod
    def _log(frame: FrameEvent, msg: str) -> LogEvent:
        return LogEvent(ts=frame.ts, frame_id=frame.frame_id, entity_id=None, kind="fixture", message=msg)
