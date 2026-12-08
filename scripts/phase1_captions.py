"""Phase 1: caption the real clip at 1 fps and print a review table.

Usage:
  python scripts/phase1_captions.py --dry-run   # extract frames, report how many VLM calls a run would make
  python scripts/phase1_captions.py --frames 1,14,28   # smoke test: only these frames, raw output + tokens
  python scripts/phase1_captions.py             # run the VLM (cached by image hash), print + save the table
  add --prev-context to pass the previous frame's structured summary into each VLM call

Writes data/video/analysis.json (via process_video) and data/video/phase1_captions.md.
The VLM output is shown RAW (including location_in_frame), before any normalisation.
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from drone_agent import config, llm  # noqa: E402
from drone_agent.video import (PROMPT_VERSION, describe_frame_full, extract_frames, frame_cache_key,  # noqa: E402
                               prev_summary, process_video)

VIDEO = ROOT / "data" / "video" / "input.mp4"
FRAMES = ROOT / "data" / "video" / "frames"
EVERY = 1.0
START = datetime.fromisoformat("2026-12-08T14:00:00")
# Measured by eye on the 1 fps frames: frame 27 (t=26s) is the last static patrol view (car in the
# doorway); from frame 28 (t=27s) the drone pans, tilts and zooms onto the open left doorway.
CAMERA_MOVE_FROM_FRAME = 28


def cached(path: Path) -> bool:
    return llm.cache_get(frame_cache_key(path.read_bytes())) is not None


def fmt_obj(o) -> str:
    bits = [o.obj_type]
    for k in ("subtype", "color", "make", "model", "make_model_confidence", "action", "carrying",
              "scene_location", "location_in_frame"):
        v = getattr(o, k, None)
        if v:
            bits.append(f"{k}={v}")
    if o.count != 1:
        bits.append(f"count={o.count}")
    return " ".join(bits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--frames", default="", help="comma-separated 1-based frame numbers (smoke test)")
    ap.add_argument("--prev-context", action="store_true", help="feed the previous frame's summary to the VLM")
    a = ap.parse_args()

    if a.dry_run:
        paths = extract_frames(VIDEO, FRAMES, EVERY)
        todo = len(paths) if a.prev_context else len([p for p in paths if not cached(p)])
        print(f"{len(paths)} frames sampled at 1 fps; prompt {PROMPT_VERSION}, prev_context={a.prev_context}: "
              f"{todo} VLM calls (model {config.VISION_MODEL}).")
        return

    if not llm.available():
        sys.exit(f"{llm.key_env_name()} not set (put it in .env at the repo root).")
    print(f"provider={llm.PROVIDER} model={config.VISION_MODEL} prompt={PROMPT_VERSION} prev_context={a.prev_context}")

    if a.frames:
        paths = sorted(FRAMES.glob("f_*.jpg")) or extract_frames(VIDEO, FRAMES, EVERY)
        if a.prev_context:
            sys.exit("--frames runs frames independently; drop --prev-context for the smoke test.")
        for n in [int(x) for x in a.frames.split(",")]:
            frame, usage, hit = describe_frame_full(paths[n - 1])
            cam = "moving" if n >= CAMERA_MOVE_FROM_FRAME else "static"
            print(f"\n=== frame {n} (t={(n - 1) * EVERY:.0f}s, camera {cam}, {paths[n - 1].name}) "
                  f"{'[cache hit]' if hit else '[live call]'} tokens in={usage.get('input_tokens')} "
                  f"out={usage.get('output_tokens')}")
            print(json.dumps(frame.model_dump(), indent=1))
        t = llm.usage_totals
        print(f"\nLive calls this run: {t['calls']}, input tokens: {t['input_tokens']}, output tokens: {t['output_tokens']}")
        return

    before = llm.usage_totals["calls"]
    # camera plan measured on the clip: static patrol view of the yard, then zoom onto the left doorway
    process_video(VIDEO, every_sec=EVERY, start_clock=START, frames_dir=FRAMES, prev_context=a.prev_context,
                  zone_plan=[(0.0, "garage"), (CAMERA_MOVE_FROM_FRAME - 1, "left_garage_doorway")])
    made = llm.usage_totals["calls"] - before

    rows = ["| # | t (s) | camera | left door | right door | caption | objects (raw VLM) |",
            "|---|---|---|---|---|---|---|"]
    prev = None
    for i, p in enumerate(sorted(FRAMES.glob("f_*.jpg")), start=1):
        d = describe_frame_full(p, prev_summary(prev) if (a.prev_context and prev) else None)[0]  # cache hit
        prev = d
        objs = "; ".join(fmt_obj(o) for o in d.objects) or "(none)"
        cam = "moving" if i >= CAMERA_MOVE_FROM_FRAME else "static"
        rows.append(f"| {i} | {(i - 1) * EVERY:.0f} | {cam} | {d.left_door} | {d.right_door} | {d.caption} | {objs} |")
    table = "\n".join(rows)
    out = ROOT / "data" / "video" / f"captions_{PROMPT_VERSION}{'_ctx' if a.prev_context else ''}.md"
    out.write_text(f"# Captions ({config.VISION_MODEL}, prompt {PROMPT_VERSION}, prev_context={a.prev_context}, "
                   f"1 fps, 1568 px long edge)\n\n{table}\n")
    print(table)
    print(f"\nVLM calls made this run: {made}. Table saved to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
