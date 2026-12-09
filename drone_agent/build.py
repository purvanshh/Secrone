"""Build the index: every scripted scenario + the precomputed real video (if present)."""
from __future__ import annotations

from . import llm
from .index import Index
from .pipeline import Pipeline
from .scenarios import SCENARIOS, build_frames
from .video import load_video_frames
from . import fullday, replays
from datetime import datetime

VIDEO_RUN_ID = "video"
FULL_DAY_RUN_ID = "full_day"


def build_run(index: Index, run_id: str, name: str, source: str, description: str, frames, use_llm=True,
              known_vehicles: list[dict] | None = None) -> dict:
    p = Pipeline(index, run_id, name, source, description, use_llm=use_llm, known_vehicles=known_vehicles)
    for f in frames:
        p.process(f)
    return p.finish()


def build_all(index: Index, live_llm: bool = False) -> list[str]:
    """live_llm=False: use only cached LLM output (instant, free boot). True: fill the cache."""
    built = []
    ctx = llm.cache_only() if not live_llm else _null()
    with ctx:
        v = load_video_frames()
        if v:
            meta, frames = v
            build_run(index, VIDEO_RUN_ID, f"Real video · {meta['video']}", "video",
                      f"{len(frames)} frames sampled every {meta['every_sec']}s, captioned by {meta['vision_model']} "
                      f"(run {meta['run_tag']}: prompt {meta.get('prompt_version', 'v1')}, "
                      f"previous-frame context {'on' if meta.get('prev_context') else 'off'}).",
                      frames)
            built.append(VIDEO_RUN_ID)
        try:
            day = fullday.build_day()
        except FileNotFoundError:
            day = None
        if day:
            n_real = sum(f.source == "video" for f in day)
            build_run(index, FULL_DAY_RUN_ID, "Full day · simulated + real clip", "mixed",
                      f"24 h on 2026-12-08: {len(day) - n_real} simulated text frames plus {n_real} real video "
                      f"frames inserted at 14:00. Each frame is labelled Simulated or Real video. "
                      f"Telemetry is simulated for every frame.", day)
            built.append(FULL_DAY_RUN_ID)
        try:
            base = replays.real_frames("v2_ctx")
        except FileNotFoundError:
            base = None
        if base:
            same = "Same 34 real frames and identical vision output in all three replays; only the clock and the allowlist differ."
            for run_id, name, start, note, known, desc in [
                ("replay_1400_known", "Replay · 14:00, sedan known", datetime(2026, 12, 8, 14), None, None,
                 "Light blue sedan on the allowlist at the assigned 14:00 clock: logged, no alert."),
                ("replay_0200_unknown", "Replay · 02:00, allowlist off", datetime(2026, 12, 8, 2),
                 "clock re-timed to 02:00 for this replay", [],
                 "Clock re-timed to 02:00 (the clip was filmed in daylight) and allowlist off: after-hours alerts with recommendations."),
                ("replay_0200_known", "Replay · 02:00, sedan known", datetime(2026, 12, 8, 2),
                 "clock re-timed to 02:00 for this replay", None,
                 "Control: 02:00 with the sedan on the allowlist. The vehicle alert disappears; the person alert stays (the allowlist covers vehicles only)."),
            ]:
                build_run(index, run_id, name, "video", f"{desc} {same}", replays.retime(base, start, note),
                          known_vehicles=known)
                built.append(run_id)
            build_run(index, "frozen_feed", "Frozen feed · simulated fault", "video",
                      "Real clip with a simulated camera-link fault: frame 26 (sedan entering the left doorway) repeats "
                      "for 10 s. Detected by identical frame hashes: a safety alert is raised, absence and presence "
                      "inference pause, and the alert clears when frames change.", replays.frozen_variant(base))
            built.append("frozen_feed")
        for s in SCENARIOS:
            build_run(index, s.id, s.name, "sim", s.description, build_frames(s.script, s.day, s.start_battery))
            built.append(s.id)
    return built


class _null:
    def __enter__(self): return self
    def __exit__(self, *a): return False
