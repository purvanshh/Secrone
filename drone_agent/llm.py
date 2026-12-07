"""Thin wrapper around the Anthropic SDK.

* Disk cache keyed by request hash: anything computed offline (video captions, alert
  explanations, summaries) ships with the deploy, so the public link doesn't re-spend tokens
  and works even if the API is unreachable.
* Daily cap on *live* calls (cache hits are free) to protect the public demo's spend.
* `available()` lets every caller fall back to deterministic output when there's no key.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from contextlib import contextmanager
from datetime import date
from typing import Any

from . import config

_lock = threading.Lock()
_cache: dict[str, Any] | None = None
_calls_today = {"day": date.today().isoformat(), "n": 0}
_client = None

_state = threading.local()


@contextmanager
def cache_only():
    """Inside this block, only cached LLM results are used (no network). Used at app startup so
    boots are instant and free; the cache is filled offline by scripts/precompute.py."""
    prev = getattr(_state, "cache_only", False)
    _state.cache_only = True
    try:
        yield
    finally:
        _state.cache_only = prev


def live_allowed() -> bool:
    return not getattr(_state, "cache_only", False)


# Server-side refusal fallback (beta): if the model declines, the API reruns on a fallback model.
FALLBACK_KW = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(config.LLM_CACHE_PATH.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            _cache = {}
    return _cache


def _save_cache() -> None:
    config.LLM_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.LLM_CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(_cache, indent=1, sort_keys=True))
    tmp.replace(config.LLM_CACHE_PATH)


def cache_key(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:24]


def cache_get(key: str):
    with _lock:
        return _load_cache().get(key)


def cache_put(key: str, value: Any) -> None:
    with _lock:
        _load_cache()[key] = value
        _save_cache()


def available() -> bool:
    if not config.LLM_ENABLED:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def budget_ok() -> bool:
    with _lock:
        today = date.today().isoformat()
        if _calls_today["day"] != today:
            _calls_today.update(day=today, n=0)
        return _calls_today["n"] < config.MAX_LIVE_LLM_CALLS_PER_DAY


def count_call() -> None:
    with _lock:
        _calls_today["n"] += 1


def client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(max_retries=2, timeout=90.0)
    return _client


def text_of(message) -> str:
    return "".join(b.text for b in message.content if getattr(b, "type", None) == "text").strip()


def complete(prompt: str, *, system: str, model: str, max_tokens: int = 1024,
             effort: str = "low", cache_tag: str = "complete") -> str | None:
    """Single-turn text completion with disk cache. Returns None if unavailable/failed."""
    key = cache_key(cache_tag, model, system, prompt)
    hit = cache_get(key)
    if hit is not None:
        return hit
    if not live_allowed() or not available() or not budget_ok():
        return None
    try:
        count_call()
        msg = client().beta.messages.create(
            model=model, max_tokens=max_tokens, system=system,
            output_config={"effort": effort},
            messages=[{"role": "user", "content": prompt}],
            **FALLBACK_KW,
        )
        if msg.stop_reason == "refusal":
            return None
        out = text_of(msg)
    except Exception as exc:  # network/auth/rate-limit: degrade to deterministic output
        print(f"[llm] complete failed: {type(exc).__name__}: {exc}")
        return None
    if out:
        cache_put(key, out)
    return out
