"""Freeze the current VLM outputs for the sampled frames as a named, write-once baseline.

Usage:  python scripts/freeze_run.py <tag> [--prev-context]
  v1 was frozen from prompt v1 (before the Phase 2 schema); later tags come from the current prompt.

Writes data/eval/runs/<tag>/ with:
  raw_vlm.json    raw VLM output + token usage per frame (before any normalisation)
  analysis.json   copy of data/video/analysis.json (the FrameEvents the pipeline consumes)
  captions.md     copy of the Phase 1 caption table, if present
  meta.json       provider, model, prompt hash, frame count, token totals
It also adds <tag> to each frame's cache entry "run_tags". Refuses to overwrite an existing tag, so a
baseline can never be silently replaced; eval scripts compare tags against each other.
"""
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from drone_agent import config, llm  # noqa: E402
from drone_agent.video import PROMPT_VERSION, VLM_SYSTEM, VLMFrame, frame_cache_key, prev_summary  # noqa: E402

FRAMES = ROOT / "data" / "video" / "frames"


def main(tag: str, prev_context: bool = False):
    out = ROOT / "data" / "eval" / "runs" / tag
    if out.exists():
        sys.exit(f"{out.relative_to(ROOT)} already exists; baselines are write-once. Pick a new tag.")
    frames, tin, tout, prev = [], 0, 0, None
    for i, p in enumerate(sorted(FRAMES.glob("f_*.jpg")), start=1):
        key = frame_cache_key(p.read_bytes(), prev_summary(prev) if (prev_context and prev) else None)
        entry = llm.cache_get(key)
        if entry is None:
            sys.exit(f"frame {i} ({p.name}) not in cache for {llm.PROVIDER}/{config.VISION_MODEL}; run the VLM first.")
        # an identical request can belong to several runs (e.g. frame 1 has no previous frame, so the
        # with-context run shares it with the no-context run): tags accumulate, nothing is overwritten
        tags = set(entry.get("run_tags", [])) | ({entry["run_tag"]} if entry.get("run_tag") else set())
        entry = {k: v for k, v in entry.items() if k != "run_tag"}
        llm.cache_put(key, {**entry, "run_tags": sorted(tags | {tag})})
        prev = VLMFrame.model_validate(entry["frame"])
        u = entry.get("usage", {})
        tin += u.get("input_tokens", 0)
        tout += u.get("output_tokens", 0)
        frames.append({"frame": i, "t_sec": i - 1, "image": p.name, "cache_key": key,
                       "image_sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                       "usage": u, "output": entry["frame"]})
    out.mkdir(parents=True)
    (out / "raw_vlm.json").write_text(json.dumps(frames, indent=1))
    shutil.copy(config.VIDEO_ANALYSIS_PATH, out / "analysis.json")
    cap = ROOT / "data" / "video" / f"captions_{PROMPT_VERSION}{'_ctx' if prev_context else ''}.md"
    if cap.exists():
        shutil.copy(cap, out / "captions.md")
    meta = {"tag": tag, "frozen_at": datetime.now().isoformat(timespec="seconds"), "provider": llm.PROVIDER,
            "vision_model": config.VISION_MODEL, "prompt_version": PROMPT_VERSION, "prev_context": prev_context,
            "prompt_sha256": hashlib.sha256(VLM_SYSTEM.encode()).hexdigest(),
            "prompt": VLM_SYSTEM, "frames": len(frames), "input_tokens": tin, "output_tokens": tout}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(f"froze {len(frames)} frames as {tag!r} -> {out.relative_to(ROOT)} (in={tin} out={tout} tokens)")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0] if args else sys.exit("usage: freeze_run.py <tag> [--prev-context]"), "--prev-context" in sys.argv)
