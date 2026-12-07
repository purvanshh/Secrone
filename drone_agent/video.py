"""Perception for the REAL VIDEO path: sampled frames -> VLM -> structured detections.

Run offline (scripts/process_video.py). Output is cached per frame (keyed by image hash), and the
final analysis.json ships with the deploy so the public link never waits on live VLM calls.

Why a general VLM (Claude vision) instead of CLIP/BLIP/YOLO:
  * CLIP scores image–text similarity; it can't enumerate objects or read a make/model.
  * BLIP captions are one generic sentence ("a car parked in a lot") — no structure, no colour/make.
  * YOLO gives boxes + 80 COCO classes but no attributes (colour, make, action) needed for re-ID.
  * A VLM with a forced JSON schema gives caption + per-object attributes in one call, which is
    exactly what entity memory needs. Trade-off: cost/latency per frame (fine offline at 0.5–1 fps;
    for 24/7 we'd put a cheap detector in front and only call the VLM on change — see report).
"""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from . import config, llm
from .schema import Detection, FrameEvent
from .telemetry import TelemetrySimulator


class VLMObject(BaseModel):
    obj_type: Literal["person", "vehicle", "animal", "object"]
    subtype: Optional[str] = Field(None, description="truck, sedan, suv, van, motorcycle, bus, bag, package, dog...")
    color: Optional[str] = Field(None, description="dominant colour (vehicle paint or person's top)")
    make: Optional[str] = Field(None, description="vehicle make ONLY if clearly identifiable, else null")
    model: Optional[str] = Field(None, description="vehicle model ONLY if clearly identifiable, else null")
    action: Optional[str] = Field(None, description="one of: entering, exiting, parked, driving, walking, standing, running, loitering, climbing, loading, unloading, carrying, unattended")
    carrying: Optional[str] = None
    count: int = Field(1, description="number of identical individuals grouped in this entry")
    location_in_frame: Optional[str] = Field(None, description="e.g. top-left, centre, near the gate")


class VLMFrame(BaseModel):
    caption: str = Field(description="One factual sentence describing the security-relevant content of the frame.")
    objects: list[VLMObject]


VLM_SYSTEM = """You are the perception module of a drone security system. You get one aerial/surveillance video frame.
List every person, vehicle, animal and notable object (bags, packages) that is visible.
Be literal and conservative: only state makes/models you can actually identify; use null when unsure.
Group people standing together into one entry with a count. Do not speculate about intent.
The caption must be one plain sentence a guard could read in a log."""


def extract_frames(video: Path, out_dir: Path, every_sec: float = 2.0, width: int = 768) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("f_*.jpg"):
        old.unlink()
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf",
                    f"fps=1/{every_sec},scale={width}:-2", "-q:v", "4", str(out_dir / "f_%05d.jpg")], check=True)
    return sorted(out_dir.glob("f_*.jpg"))


def video_duration(video: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def describe_frame(path: Path, prev_caption: str | None = None) -> VLMFrame:
    data = path.read_bytes()
    key = llm.cache_key("vlm-v1", config.VISION_MODEL, hashlib.sha256(data).hexdigest())
    hit = llm.cache_get(key)
    if hit is not None:
        return VLMFrame.model_validate(hit)
    llm.count_call()
    resp = llm.client().messages.parse(
        model=config.VISION_MODEL, max_tokens=2000, system=VLM_SYSTEM,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.standard_b64encode(data).decode()}},
            {"type": "text", "text": "Describe this frame."},
        ]}],
        output_format=VLMFrame,
    )
    out = resp.parsed_output
    llm.cache_put(key, out.model_dump())
    return out


def to_detection(o: VLMObject) -> Detection:
    norm = lambda v: v.strip().lower() if isinstance(v, str) and v.strip() and v.lower() not in ("unknown", "none", "null") else None
    make = norm(o.make)
    return Detection(obj_type=o.obj_type, subtype=norm(o.subtype), color=norm(o.color),
                     make=make.title() if make else None, model=(o.model.strip() if norm(o.model) else None),
                     action=norm(o.action), carrying=norm(o.carrying), count=max(1, o.count))


def zone_at(sec: float, zone_plan: list[tuple[float, str]]) -> str:
    zone = zone_plan[0][1]
    for start, z in zone_plan:
        if sec >= start:
            zone = z
    return zone


def process_video(video: Path, *, every_sec: float = 2.0, start_clock: datetime,
                  zone_plan: list[tuple[float, str]], workers: int = 6,
                  frames_dir: Path | None = None) -> dict:
    frames_dir = frames_dir or (config.DATA_DIR / "video" / "frames")
    paths = extract_frames(video, frames_dir, every_sec)
    print(f"[video] {len(paths)} frames sampled every {every_sec}s -> {frames_dir}")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        described = list(ex.map(describe_frame, paths))
    sim = TelemetrySimulator(seed=11)
    events = []
    for i, (p, d) in enumerate(zip(paths, described), start=1):
        sec = (i - 1) * every_sec
        ts = start_clock + timedelta(seconds=sec)
        tel = sim.step(ts, zone_at(sec, zone_plan))
        events.append(FrameEvent(frame_id=i, ts=ts, source="video", telemetry=tel, caption=d.caption,
                                 detections=[to_detection(o) for o in d.objects],
                                 image_path=f"frames/{p.name}").model_dump(mode="json"))
    out = {"video": video.name, "every_sec": every_sec, "start_clock": start_clock.isoformat(),
           "zone_plan": zone_plan, "vision_model": config.VISION_MODEL,
           "processed_at": datetime.now().isoformat(timespec="seconds"), "frames": events}
    config.VIDEO_ANALYSIS_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.VIDEO_ANALYSIS_PATH.write_text(json.dumps(out, indent=1))
    print(f"[video] wrote {config.VIDEO_ANALYSIS_PATH}")
    return out


def load_video_frames() -> tuple[dict, list[FrameEvent]] | None:
    if not config.VIDEO_ANALYSIS_PATH.exists():
        return None
    data = json.loads(config.VIDEO_ANALYSIS_PATH.read_text())
    return data, [FrameEvent.model_validate(f) for f in data["frames"]]
