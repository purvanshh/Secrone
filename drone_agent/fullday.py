"""A simulated 24h day with the real clip spliced in as one window.

The scenario file (data/scenarios/full_day.txt) is the normal text-frame format plus one directive:
    @video HH:MM:SS run=<tag>
which inserts the frozen real-video run data/eval/runs/<tag>/analysis.json at that clock time.

Every frame keeps its own source: "sim" for text frames, "video" for real frames (the dashboard shows
"Simulated" / "Real video" on each one). Telemetry is re-generated for ALL frames by one simulator in
time order, so battery and patrol state stay continuous across the window; the clip has no telemetry
of its own, so its telemetry is simulated too.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config
from .perception import parse_caption
from .scenarios import parse_script
from .schema import FrameEvent
from .telemetry import TelemetrySimulator

SCENARIO_FILE = config.ROOT / "data" / "scenarios" / "full_day.txt"
DAY = date(2026, 12, 8)
VIDEO_RE = re.compile(r"^@video\s+(\d{1,2}):(\d{2}):(\d{2})\s+run=(\S+)\s*$")
EXPECTED = [("AFTER_HOURS_PERSON", "00:01"), ("LOITERING", "00:04"), ("BATTERY_LOW", "10:08"), ("GPS_LOSS", "21:40")]


def _video_frames(tag: str, start: datetime) -> list[FrameEvent]:
    path = config.DATA_DIR / "eval" / "runs" / tag / "analysis.json"
    data = json.loads(path.read_text())
    frames = [FrameEvent.model_validate(f) for f in data["frames"]]
    t0 = frames[0].ts
    for f in frames:
        f.ts = start + (f.ts - t0)
    return frames


def build_day(path: Path = SCENARIO_FILE, day: date = DAY) -> list[FrameEvent]:
    sim_lines, windows = [], []
    for line in path.read_text().splitlines():
        m = VIDEO_RE.match(line.strip())
        if m:
            hh, mm, ss, tag = int(m[1]), int(m[2]), int(m[3]), m[4]
            windows.append((datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm, second=ss), tag))
        else:
            sim_lines.append(line)
    items: list[tuple[datetime, int, object]] = []
    for row in parse_script("\n".join(sim_lines), day):
        items.append((row["ts"], 0, row))
    for start, tag in windows:
        for f in _video_frames(tag, start):
            items.append((f.ts, 1, f))
    items.sort(key=lambda x: (x[0], x[1]))

    sim = TelemetrySimulator(seed=7)
    frames = []
    for i, (ts, kind, obj) in enumerate(items, start=1):
        if kind == 0:  # simulated text frame
            frames.append(FrameEvent(frame_id=i, ts=ts, source="sim", telemetry=sim.step(ts, obj["zone"], obj["telemetry"]),
                                     caption=obj["caption"], detections=parse_caption(obj["caption"]),
                                     fixture_census=False))
        else:          # real video frame: keep perception, re-simulate telemetry in sequence
            f = obj.model_copy(deep=True)
            f.frame_id = i
            f.telemetry = sim.step(ts, f.telemetry.zone)
            frames.append(f)
    return frames
