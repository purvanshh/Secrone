"""Context replays of the real clip: same frames, different context. No VLM calls.

* allowlist replay: the frozen v2_ctx perception replayed at 14:00 with the sedan on the allowlist, and
  re-timed to 02:00 with the allowlist off (plus a 02:00 control with the allowlist on). The vision
  output is byte-identical across replays; only the clock and the allowlist change.
* frozen feed: the real sequence with one frame repeated for 10 s (a simulated camera-link fault).

Any modification of a real frame is recorded in FrameEvent.synthetic_note, which the dashboard shows
next to the "Real video" badge. The clip's capture time is unknown; 14:00 is the clock we assigned in
Phase 1, and 02:00 is a re-timing (the clip was filmed in daylight).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from . import config
from .schema import FrameEvent
from .telemetry import TelemetrySimulator

FRAMES_DIR = config.DATA_DIR / "video" / "frames"


def real_frames(tag: str = "v2_ctx") -> list[FrameEvent]:
    data = json.loads((config.DATA_DIR / "eval" / "runs" / tag / "analysis.json").read_text())
    frames = [FrameEvent.model_validate(f) for f in data["frames"]]
    for f in frames:
        if not f.frame_hash and f.image_path:
            img = config.DATA_DIR / "video" / f.image_path
            if img.exists():
                f.frame_hash = hashlib.sha256(img.read_bytes()).hexdigest()
    return frames


def perception_hash(frames: list[FrameEvent]) -> str:
    """sha256 over what the VISION model produced (caption, detections, scene), ignoring clock,
    telemetry and anything entity memory writes back (entity_id)."""
    payload = [{"caption": f.caption, "scene": f.scene.model_dump() if f.scene else None,
                "detections": [d.model_dump(exclude={"entity_id"}) for d in f.detections]} for f in frames]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def retime(frames: list[FrameEvent], start: datetime, note: str | None = None) -> list[FrameEvent]:
    """Copy frames onto a new clock (keeping their spacing) and re-simulate telemetry in order."""
    t0 = frames[0].ts
    sim = TelemetrySimulator(seed=11)
    out = []
    for i, f in enumerate(frames, start=1):
        g = f.model_copy(deep=True)
        g.frame_id, g.ts = i, start + (f.ts - t0)
        g.telemetry = sim.step(g.ts, f.telemetry.zone)
        if note:
            g.synthetic_note = note
        out.append(g)
    return out


def frozen_variant(frames: list[FrameEvent], freeze_frame: int = 26, repeat_seconds: int = 10) -> list[FrameEvent]:
    """Insert `repeat_seconds` copies of frame `freeze_frame` right after it (1 fps), shifting the rest
    of the clip later. Frame 26 (t=25 s) is the sedan rolling into the left doorway, so the freeze hides
    the moment it disappears: the agent must not presume or infer absence from stale frames."""
    src = frames[freeze_frame - 1]
    out = [f.model_copy(deep=True) for f in frames[:freeze_frame]]
    for k in range(1, repeat_seconds + 1):
        g = src.model_copy(deep=True)
        g.ts = src.ts + timedelta(seconds=k)
        g.synthetic_note = f"simulated fault: repeat of frame {freeze_frame}"
        out.append(g)
    for f in frames[freeze_frame:]:
        g = f.model_copy(deep=True)
        g.ts = f.ts + timedelta(seconds=repeat_seconds)
        g.synthetic_note = f"shifted +{repeat_seconds} s by the simulated freeze"
        out.append(g)
    return retime(out, out[0].ts)  # renumber + continuous telemetry, notes kept
