"""Offline: run a real video through the VLM and write data/video/analysis.json.

Usage:
  python scripts/process_video.py data/video/input.mp4 --every 2 --start 2026-12-07T23:58:00 \
      --zones "0:parking,90:main_gate"

--zones maps video seconds to property zones (where the drone was looking). Default: whole clip = parking.
Re-running is cheap: every frame's VLM output is cached by image hash in data/llm_cache.json.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drone_agent.video import process_video  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--every", type=float, default=2.0, help="sample one frame every N seconds")
    ap.add_argument("--start", default="2026-12-07T23:58:00", help="wall-clock time of the first frame")
    ap.add_argument("--zones", default="0:parking", help="'sec:zone,sec:zone' plan")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    plan = [(float(s), z) for s, z in (p.split(":") for p in a.zones.split(","))]
    process_video(a.video, every_sec=a.every, start_clock=datetime.fromisoformat(a.start),
                  zone_plan=plan, workers=a.workers)


if __name__ == "__main__":
    main()
