"""The single frame-event schema shared by BOTH input paths.

Simulated text frames and real video frames (captioned by a VLM) are normalised into the
same `FrameEvent`. Everything downstream (entity memory, rules, index, agent) only ever
sees `FrameEvent`, so swapping the perception source never touches the reasoning layer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Telemetry(BaseModel):
    ts: datetime
    drone_id: str = "dock-1"
    lat: float
    lon: float
    alt_m: float = 40.0
    heading_deg: float = 0.0
    zone: str
    battery_pct: float = 100.0
    wind_mps: float = 3.0
    gps_ok: bool = True
    mode: Literal["docked", "patrol", "rtb", "hold"] = "patrol"
    # camera state: "inspect" = drone zoomed/tilted onto one spot; zones_in_view drives absence checks
    camera_mode: Literal["patrol", "inspect"] = "patrol"
    zoom: float = 1.0
    zones_in_view: list[str] = Field(default_factory=list)   # empty = just `zone`

    def in_view(self) -> list[str]:
        return self.zones_in_view or [self.zone]


class Detection(BaseModel):
    obj_type: Literal["person", "vehicle", "animal", "object"]
    subtype: Optional[str] = None      # truck, sedan, van, motorcycle, bag, package, dog...
    color: Optional[str] = None        # vehicle paint / person's top colour
    make: Optional[str] = None         # Ford
    model: Optional[str] = None        # F150
    action: Optional[str] = None       # entering, exiting, parked, walking, standing, climbing...
    carrying: Optional[str] = None     # bag, box, ...
    count: int = 1
    confidence: float = 1.0
    location_in_frame: Optional[str] = None  # VLM's coarse position, e.g. "top-left, near the left door"
    scene_location: Optional[str] = None     # site landmark enum from the VLM, e.g. "left_doorway"
    zone: Optional[str] = None               # property zone of THIS object (from scene_location); None = frame zone
    make_model_confidence: Optional[float] = None
    # filled in by entity memory
    entity_id: Optional[str] = None

    def label(self) -> str:
        """Human label, e.g. 'Blue Ford F150' or 'person in red jacket'."""
        if self.obj_type == "person":
            base = "person" if self.count == 1 else f"group of {self.count} people"
            return f"{base} in {self.color} clothing" if self.color else base
        parts = [self.color, self.make, self.model]
        if not self.model:
            parts.append(self.subtype or ("" if self.make else self.obj_type))
        txt = " ".join(p for p in parts if p)
        return txt[:1].upper() + txt[1:] if txt else self.obj_type


DoorState = Literal["closed", "partially_open", "open", "unknown"]
VehicleLocation = Literal["yard", "entering_garage", "inside_garage", "unknown"]


class SceneState(BaseModel):
    """Per-frame state of the site's fixed features, as observed in THIS frame (no memory).
    Presumed state (e.g. a car inside a garage it was seen entering) lives in entity memory."""
    left_door: DoorState = "unknown"
    right_door: DoorState = "unknown"
    vehicle_location: VehicleLocation = "unknown"


class FrameEvent(BaseModel):
    frame_id: int
    ts: datetime
    source: Literal["sim", "video"]
    telemetry: Telemetry
    caption: str
    detections: list[Detection] = Field(default_factory=list)
    image_path: Optional[str] = None
    scene: Optional[SceneState] = None
    sample_interval_s: Optional[float] = None  # feed's sampling interval (video: 1.0); None = use gap to previous frame
    # Whether this observation claims to enumerate the fixtures in view (the v2 VLM output lists every
    # planter/barrel each frame; a one-line text description does not). Only an observation that claims a
    # complete list can show a fixture is missing.
    fixture_census: bool = True
    frame_hash: Optional[str] = None       # sha256 of the image bytes; identical consecutive hashes = frozen feed
    # Set when a REAL frame has been modified for a demo scenario (re-timed clock, repeated to simulate a
    # frozen feed). The dashboard shows it next to the "Real video" badge so nothing synthetic looks real.
    synthetic_note: Optional[str] = None


class Alert(BaseModel):
    rule_id: str
    category: Literal["security", "safety", "notice"]
    severity: Literal["info", "low", "medium", "high", "critical"]
    ts: datetime
    zone: Optional[str] = None
    entity_id: Optional[str] = None
    frame_id: int
    message: str                 # deterministic, e.g. "Person loitering at main gate, 00:04."
    recommendation: str = ""     # LLM-written (or template fallback)
    evidence: dict = Field(default_factory=dict)


class LogEvent(BaseModel):
    ts: datetime
    frame_id: int
    entity_id: Optional[str]
    kind: Literal["arrival", "return", "zone_change", "action", "telemetry", "presumed", "door", "fixture"]
    message: str                 # e.g. "Blue Ford F150 spotted at garage yard, 12:00."
