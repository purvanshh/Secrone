"""Perception for the REAL VIDEO path: sampled frames -> VLM -> structured detections.

Run offline (scripts/process_video.py). Output is cached per frame (keyed by image hash), and the
final analysis.json ships with the deploy so the public link never waits on live VLM calls.

Why a general VLM (GPT-5.4 mini by default, via the provider layer in llm.py) instead of CLIP/BLIP/YOLO:
  * CLIP scores image–text similarity; it can't enumerate objects or read a make/model.
  * BLIP captions are one generic sentence ("a car parked in a lot") — no structure, no colour/make.
  * YOLO gives boxes + 80 COCO classes but no attributes (colour, make, action) needed for re-ID.
  * A VLM with a forced JSON schema gives caption + per-object attributes in one call, which is
    exactly what entity memory needs. Trade-off: cost/latency per frame (fine offline at 0.5–1 fps;
    for 24/7 we'd put a cheap detector in front and only call the VLM on change — see report).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from . import config, llm
from .schema import Detection, FrameEvent, SceneState
from .telemetry import TelemetrySimulator


# ---------------------------------------------------------------- VLM output schema (prompt v2)
# Enums constrain the model to values the deterministic layers understand. null = not visible / unsure.
Color = Literal["white", "black", "grey", "silver", "red", "blue", "light_blue", "dark_blue", "green",
                "yellow", "orange", "brown", "beige", "purple", "pink", "multicolor"]
Subtype = Literal[
    # vehicles
    "sedan", "coupe", "hatchback", "suv", "pickup_truck", "van", "truck", "motorcycle", "bus",
    # objects
    "planter", "barrel", "bin", "box", "bag", "package", "sign", "light_fixture", "equipment",
    # animals
    "dog", "cat", "bird",
    "other"]
Action = Literal["entering", "exiting", "parked", "driving", "walking", "standing", "running", "loitering",
                 "climbing", "loading", "unloading", "carrying", "unattended", "opening_door", "closing_door",
                 "getting_out_of_vehicle", "getting_into_vehicle"]
# Landmark positions come from the site file, so this schema and the prompt stay generic.
SceneLocation = Literal[tuple(config.SITE["scene_locations"])]  # type: ignore[valid-type]
Door = Literal["closed", "partially_open", "open", "unknown"]


class VLMObject(BaseModel):
    obj_type: Literal["person", "vehicle", "animal", "object"]
    subtype: Optional[Subtype] = Field(None, description="vehicle body type, object kind or animal; null for people")
    color: Optional[Color] = Field(None, description="dominant colour (vehicle paint or person's top); null if unsure")
    make: Optional[str] = Field(None, description="vehicle make, only if you can actually read or recognise it")
    model: Optional[str] = Field(None, description="vehicle model, only if you can actually read or recognise it")
    make_model_confidence: Optional[float] = Field(
        None, description="0 to 1, how sure you are of make/model; null when make and model are null")
    action: Optional[Action] = Field(None, description="what it is doing in THIS frame; null if none fits")
    carrying: Optional[str] = Field(None, description="what a person is carrying, else null")
    count: int = Field(description="number of identical individuals grouped in this entry (1 if single)")
    scene_location: SceneLocation = Field(description="where it is relative to the site landmarks")
    location_in_frame: Optional[str] = Field(None, description="short position in the image, e.g. top-left")


class VLMFrame(BaseModel):
    caption: str = Field(description="One factual sentence describing the security-relevant content of the frame.")
    left_door: Door = Field(description="state of the LEFT roll-up garage door in this frame")
    right_door: Door = Field(description="state of the RIGHT roll-up garage door in this frame")
    objects: list[VLMObject]


PROMPT_VERSION = "v2"   # FROZEN 2026-12-08 before hand-labelling; see PROCESS.md. Do not tune against labels.

VLM_TEMPLATE = """You are the perception module of a drone security system. You get one aerial video frame.

Site: {scene_description}

Report, for EVERY frame:
- {door_lines}: closed, partially_open (raised part way), open (fully raised), or unknown if that door
  is not visible. Always report every door.
- objects: every person, vehicle and animal, plus every free-standing object on the ground (planters,
  barrels, bins, boxes, bags, packages, equipment). List the same fixtures every frame they are visible,
  even if they have not changed. Do not list building parts (doors, walls, windows) as objects.
- For each object give scene_location, one of:
{location_lines}
- A person raising or lowering a garage door: action opening_door or closing_door. A person climbing out of
  or into a car: getting_out_of_vehicle or getting_into_vehicle. A vehicle driving into a garage: entering.

Be literal and conservative. Use null when unsure. Only give a vehicle make/model you can actually
recognise, with make_model_confidence; otherwise null. Group people standing together into one entry
with a count. Do not speculate about intent. The caption is one plain sentence a guard could read."""


def build_prompt(site: dict) -> str:
    return VLM_TEMPLATE.format(
        scene_description=site["scene_description"],
        door_lines=" and ".join(f"{k} ({v})" for k, v in site["doors"].items()),
        location_lines="\n".join(f"  - {k}: {v['description']}" for k, v in site["scene_locations"].items()))


VLM_SYSTEM = build_prompt(config.SITE)


def extract_frames(video: Path, out_dir: Path, every_sec: float = 2.0, long_edge: int = 1568) -> list[Path]:
    """Sample one frame every `every_sec`, downscaled so the LONG edge is `long_edge` px
    (1568 px is the largest size the vision model uses without resizing, so bigger only costs more)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("f_*.jpg"):
        old.unlink()
    scale = f"scale='if(gte(iw,ih),{long_edge},-2)':'if(gte(iw,ih),-2,{long_edge})'"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf",
                    f"fps=1/{every_sec},{scale}", "-q:v", "4", str(out_dir / "f_%05d.jpg")], check=True)
    return sorted(out_dir.glob("f_*.jpg"))


def video_duration(video: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def _schema_hash() -> str:
    return hashlib.sha256(json.dumps(llm.strict_json_schema(VLMFrame), sort_keys=True).encode()).hexdigest()[:12]


def frame_cache_key(data: bytes, prev_context: str | None = None) -> str:
    """Provider (added by llm.cache_key) + model + prompt + schema + optional previous-frame context +
    image hash: results never mix across models, prompt versions or the context flag."""
    return llm.cache_key("vlm", PROMPT_VERSION, config.VISION_MODEL, VLM_SYSTEM, _schema_hash(),
                         prev_context or "", hashlib.sha256(data).hexdigest())


def prev_summary(f: VLMFrame) -> str:
    """Compact structured summary of a frame, fed to the next frame when VLM_PREV_CONTEXT=1."""
    objs = "; ".join(f"{o.count}x {o.color or ''} {o.subtype or o.obj_type} at {o.scene_location}"
                     f"{' ' + o.action if o.action else ''}".replace("  ", " ") for o in f.objects)
    return f"left_door={f.left_door}, right_door={f.right_door}; objects: {objs or 'none'}"


def describe_frame_full(path: Path, prev_context: str | None = None) -> tuple[VLMFrame, dict, bool]:
    """Returns (frame, usage recorded when it was computed, was_cache_hit)."""
    data = path.read_bytes()
    key = frame_cache_key(data, prev_context)
    hit = llm.cache_get(key)
    if hit is not None:
        return VLMFrame.model_validate(hit["frame"]), hit.get("usage", {}), True
    text = "Describe this frame."
    if prev_context:
        text = (f"Previous frame (1 sample earlier), for continuity only; report what THIS frame shows: "
                f"{prev_context}\n\nDescribe this frame.")
    out, usage = llm.vision_json(data, system=VLM_SYSTEM, user_text=text,
                                 schema_model=VLMFrame, model=config.VISION_MODEL, effort="low")
    llm.cache_put(key, {"frame": out, "usage": usage, "provider": llm.PROVIDER, "model": config.VISION_MODEL,
                        "prompt_version": PROMPT_VERSION, "prev_context": bool(prev_context)})
    return VLMFrame.model_validate(out), usage, False


def describe_frame(path: Path, prev_context: str | None = None) -> VLMFrame:
    return describe_frame_full(path, prev_context)[0]


def describe_all(paths: list[Path], prev_context: bool, workers: int = 6) -> list[VLMFrame]:
    """Without context frames are independent (parallel). With context each frame needs the previous
    frame's output, so they run in order."""
    if not prev_context:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(describe_frame, paths))
    out, prev = [], None
    for p in paths:
        f = describe_frame(p, prev_summary(prev) if prev else None)
        out.append(f)
        prev = f
    return out


_COLOR_TEXT = {"light_blue": "light blue", "dark_blue": "dark blue"}
_SUBTYPE_TEXT = {"pickup_truck": "pickup", "light_fixture": "light fixture"}


def to_detection(o: VLMObject) -> Detection:
    """VLM object -> Detection. Deterministic guards: make/model below the confidence threshold are
    dropped (never guessed); scene_location is mapped to a property zone."""
    conf = o.make_model_confidence
    keep_mm = conf is not None and conf >= config.MAKE_MODEL_MIN_CONFIDENCE
    make = (o.make or "").strip() if keep_mm else ""
    model = (o.model or "").strip() if keep_mm else ""
    loc = (o.location_in_frame or "").strip().lower() or None
    return Detection(obj_type=o.obj_type,
                     subtype=_SUBTYPE_TEXT.get(o.subtype, o.subtype) if o.subtype and o.subtype != "other" else None,
                     color=_COLOR_TEXT.get(o.color, o.color) if o.color and o.color != "multicolor" else None,
                     make=make.title() or None, model=model or None, make_model_confidence=conf,
                     action=o.action, carrying=(o.carrying or "").strip().lower() or None,
                     count=max(1, o.count), location_in_frame=loc, scene_location=o.scene_location,
                     zone=config.SCENE_LOCATION_ZONES.get(o.scene_location))


def scene_of(f: VLMFrame, dets: list[Detection]) -> SceneState:
    """Observed scene state for this frame. vehicle_location is taken from the first vehicle seen,
    via the site file's landmark -> vehicle_location mapping."""
    veh = next((d for d in dets if d.obj_type == "vehicle"), None)
    loc = "unknown"
    if veh is not None:
        loc = config.SITE["scene_locations"].get(veh.scene_location or "", {}).get("vehicle_location", "unknown")
    return SceneState(left_door=f.left_door, right_door=f.right_door, vehicle_location=loc)


def zone_at(sec: float, zone_plan: list[tuple[float, str]]) -> str:
    zone = zone_plan[0][1]
    for start, z in zone_plan:
        if sec >= start:
            zone = z
    return zone


def process_video(video: Path, *, every_sec: float = 2.0, start_clock: datetime,
                  zone_plan: list[tuple[float, str]], workers: int = 6,
                  frames_dir: Path | None = None, prev_context: bool | None = None,
                  out_path: Path | None = None) -> dict:
    prev_context = config.VLM_PREV_CONTEXT if prev_context is None else prev_context
    frames_dir = frames_dir or (config.DATA_DIR / "video" / "frames")
    paths = extract_frames(video, frames_dir, every_sec)
    print(f"[video] {len(paths)} frames sampled every {every_sec}s -> {frames_dir} (prev_context={prev_context})")
    before = dict(llm.usage_totals)
    described = describe_all(paths, prev_context, workers)
    print(f"[video] new VLM calls: {llm.usage_totals['calls'] - before['calls']}, "
          f"input tokens: {llm.usage_totals['input_tokens'] - before['input_tokens']}, "
          f"output tokens: {llm.usage_totals['output_tokens'] - before['output_tokens']}")
    sim = TelemetrySimulator(seed=11)
    events = []
    for i, (p, d) in enumerate(zip(paths, described), start=1):
        sec = (i - 1) * every_sec
        ts = start_clock + timedelta(seconds=sec)
        tel = sim.step(ts, zone_at(sec, zone_plan))
        dets = [to_detection(o) for o in d.objects]
        events.append(FrameEvent(frame_id=i, ts=ts, source="video", telemetry=tel, caption=d.caption,
                                 detections=dets, scene=scene_of(d, dets), sample_interval_s=every_sec,
                                 frame_hash=hashlib.sha256(p.read_bytes()).hexdigest(),
                                 image_path=f"frames/{p.name}").model_dump(mode="json"))
    out = {"video": video.name, "every_sec": every_sec, "start_clock": start_clock.isoformat(),
           "zone_plan": zone_plan, "vision_model": config.VISION_MODEL, "llm_provider": llm.PROVIDER,
           "prompt_version": PROMPT_VERSION, "prev_context": prev_context,
           "processed_at": datetime.now().isoformat(timespec="seconds"), "frames": events}
    out_path = out_path or config.VIDEO_ANALYSIS_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=1))
    print(f"[video] wrote {out_path}")
    return out


def load_video_frames() -> tuple[dict, list[FrameEvent]] | None:
    """The dashboard's real-video run: the frozen DASHBOARD_VIDEO_RUN, else the latest process_video output."""
    path = config.DATA_DIR / "eval" / "runs" / config.DASHBOARD_VIDEO_RUN / "analysis.json"
    if not path.exists():
        path = config.VIDEO_ANALYSIS_PATH
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    data.setdefault("run_tag", config.DASHBOARD_VIDEO_RUN if path.parent.parent.name == "runs" else "latest")
    return data, [FrameEvent.model_validate(f) for f in data["frames"]]
