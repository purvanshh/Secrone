"""Build the index: every scripted scenario + the precomputed real video (if present)."""
from __future__ import annotations

from . import llm
from .index import Index
from .pipeline import Pipeline
from .scenarios import SCENARIOS, build_frames
from .video import load_video_frames

VIDEO_RUN_ID = "video"


def build_run(index: Index, run_id: str, name: str, source: str, description: str, frames, use_llm=True) -> dict:
    p = Pipeline(index, run_id, name, source, description, use_llm=use_llm)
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
        for s in SCENARIOS:
            build_run(index, s.id, s.name, "sim", s.description, build_frames(s.script, s.day, s.start_battery))
            built.append(s.id)
    return built


class _null:
    def __enter__(self): return self
    def __exit__(self, *a): return False
