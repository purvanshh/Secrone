"""Provider layer: the ONE place that talks to an LLM API.

video.py, explain.py, pipeline.py and agent.py call this interface, never a vendor SDK directly.
LLM_PROVIDER=openai (default) or anthropic (kept working behind the flag, not polished).

* Disk cache keyed by request hash (provider + model are part of every key, so results from
  different models never mix): anything computed offline (video captions, alert explanations,
  summaries) ships with the deploy, so the public link doesn't re-spend tokens.
* Daily cap on *live* calls (cache hits are free) to protect the public demo's spend.
* `available()` lets every caller fall back to deterministic output when there's no key.
* Token usage is logged per call and totalled in `usage_totals`.
API keys are read from the environment (.env via config.py) and are never printed or logged.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import threading
from contextlib import contextmanager
from datetime import date
from typing import Any

from pydantic import BaseModel

from . import config

PROVIDER = config.LLM_PROVIDER

_lock = threading.Lock()
_cache: dict[str, Any] | None = None
_calls_today = {"day": date.today().isoformat(), "n": 0}
_client = None
usage_totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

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


# Anthropic only: server-side refusal fallback (beta).
FALLBACK_KW = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


# ------------------------------------------------------------------ cache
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
    """Every key is namespaced by provider; callers include the model id in `parts`."""
    return hashlib.sha256(json.dumps([PROVIDER, *parts], sort_keys=True, default=str).encode()).hexdigest()[:24]


def cache_get(key: str):
    with _lock:
        return _load_cache().get(key)


def cache_put(key: str, value: Any) -> None:
    with _lock:
        _load_cache()[key] = value
        _save_cache()


# ------------------------------------------------------------------ availability / budget
def key_env_name() -> str:
    return "OPENAI_API_KEY" if PROVIDER == "openai" else "ANTHROPIC_API_KEY"


def available() -> bool:
    if not config.LLM_ENABLED:
        return False
    if PROVIDER == "openai":
        return bool(os.environ.get("OPENAI_API_KEY"))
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
        if PROVIDER == "openai":
            import openai
            _client = openai.OpenAI(max_retries=2, timeout=120.0)
        else:
            import anthropic
            _client = anthropic.Anthropic(max_retries=2, timeout=90.0)
    return _client


def record_usage(tag: str, model: str, input_tokens: int, output_tokens: int, quiet: bool = False) -> dict:
    u = {"input_tokens": int(input_tokens or 0), "output_tokens": int(output_tokens or 0)}
    with _lock:
        usage_totals["calls"] += 1
        usage_totals["input_tokens"] += u["input_tokens"]
        usage_totals["output_tokens"] += u["output_tokens"]
    if not quiet:
        print(f"[llm] {tag} {PROVIDER}/{model}: in={u['input_tokens']} out={u['output_tokens']} tokens")
    return u


def _openai_usage(resp) -> tuple[int, int]:
    u = getattr(resp, "usage", None)
    return (getattr(u, "prompt_tokens", 0), getattr(u, "completion_tokens", 0)) if u else (0, 0)


def text_of(message) -> str:
    """Anthropic message -> text."""
    return "".join(b.text for b in message.content if getattr(b, "type", None) == "text").strip()


# ------------------------------------------------------------------ strict JSON schema
def strict_json_schema(model: type[BaseModel]) -> dict:
    """Pydantic model -> JSON schema valid for OpenAI strict structured outputs:
    every object lists ALL its properties as required, additionalProperties is false, and
    defaults are dropped. Optional fields stay nullable (anyOf [..., null]), so the model must
    send an explicit null instead of omitting the key."""
    schema = copy.deepcopy(model.model_json_schema())

    def fix(node):
        if isinstance(node, dict):
            node.pop("default", None)
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"].keys())
                node["additionalProperties"] = False
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)

    fix(schema)
    return schema


# ------------------------------------------------------------------ text completion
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
        if PROVIDER == "openai":
            resp = client().chat.completions.create(
                model=model, reasoning_effort=effort,
                # reasoning tokens count against this budget, so leave headroom above the answer length
                max_completion_tokens=max_tokens + 2000,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            )
            record_usage(cache_tag, model, *_openai_usage(resp))
            choice = resp.choices[0]
            if getattr(choice.message, "refusal", None):
                return None
            out = (choice.message.content or "").strip()
        else:
            msg = client().beta.messages.create(
                model=model, max_tokens=max_tokens, system=system,
                output_config={"effort": effort},
                messages=[{"role": "user", "content": prompt}],
                **FALLBACK_KW,
            )
            record_usage(cache_tag, model, msg.usage.input_tokens, msg.usage.output_tokens)
            if msg.stop_reason == "refusal":
                return None
            out = text_of(msg)
    except Exception as exc:  # network/auth/rate-limit: degrade to deterministic output
        print(f"[llm] complete failed: {type(exc).__name__}")
        return None
    if out:
        cache_put(key, out)
    return out


# ------------------------------------------------------------------ vision -> structured JSON
def vision_json(image: bytes, *, system: str, user_text: str, schema_model: type[BaseModel],
                model: str, effort: str = "low", max_tokens: int = 2000) -> tuple[dict, dict]:
    """One image + instruction -> output that validates against `schema_model`.
    Returns (parsed_dict, usage). Raises on API failure (offline batch job: fail loudly)."""
    b64 = base64.standard_b64encode(image).decode()
    count_call()
    if PROVIDER == "openai":
        resp = client().chat.completions.create(
            model=model, reasoning_effort=effort, max_completion_tokens=max_tokens + 4000,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                    {"type": "text", "text": user_text},
                ]},
            ],
            response_format={"type": "json_schema", "json_schema": {
                "name": schema_model.__name__, "strict": True, "schema": strict_json_schema(schema_model)}},
        )
        usage = record_usage("vision", model, *_openai_usage(resp))
        msg = resp.choices[0].message
        if getattr(msg, "refusal", None):
            raise RuntimeError(f"model refused: {msg.refusal}")
        return schema_model.model_validate_json(msg.content).model_dump(), usage
    resp = client().messages.parse(
        model=model, max_tokens=max_tokens, system=system, output_config={"effort": effort},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
            {"type": "text", "text": user_text},
        ]}],
        output_format=schema_model,
    )
    usage = record_usage("vision", model, resp.usage.input_tokens, resp.usage.output_tokens)
    return resp.parsed_output.model_dump(), usage
