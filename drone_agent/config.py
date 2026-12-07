"""Central configuration: property zones, rule thresholds, model choices.

Everything a site operator would tune lives here so the rule engine stays deterministic
and auditable (no thresholds hidden inside prompts).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("DB_PATH", DATA_DIR / "index.sqlite"))
LLM_CACHE_PATH = Path(os.environ.get("LLM_CACHE_PATH", DATA_DIR / "llm_cache.json"))
VIDEO_ANALYSIS_PATH = Path(os.environ.get("VIDEO_ANALYSIS_PATH", DATA_DIR / "video" / "analysis.json"))

# --- Models -----------------------------------------------------------------
# Defaults to the current Opus; override per role via env (e.g. a cheaper model for the public demo).
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-opus-5-5")
VISION_MODEL = os.environ.get("VISION_MODEL", "claude-opus-5-5")
EXPLAIN_MODEL = os.environ.get("EXPLAIN_MODEL", "claude-opus-5-5")
# Set LLM_ENABLED=0 to force the deterministic fallbacks (useful for tests / no key).
LLM_ENABLED = os.environ.get("LLM_ENABLED", "1") == "1"
# Hard cap on live LLM calls per process per day (protects the public link's API spend).
MAX_LIVE_LLM_CALLS_PER_DAY = int(os.environ.get("MAX_LIVE_LLM_CALLS_PER_DAY", "300"))

# --- Property layout ----------------------------------------------------------
# A fictional fenced site. lat/lon are zone centres; the drone patrols them in order.
SITE_ORIGIN = (18.5204, 73.8567)
ZONES: dict[str, dict] = {
    "dock":            {"label": "drone dock",       "lat": 18.52040, "lon": 73.85670, "restricted": False},
    "main_gate":       {"label": "main gate",        "lat": 18.52095, "lon": 73.85640, "restricted": True},
    "parking":         {"label": "parking lot",      "lat": 18.52070, "lon": 73.85700, "restricted": False},
    "garage":          {"label": "garage",           "lat": 18.52020, "lon": 73.85720, "restricted": False},
    "warehouse":       {"label": "warehouse",        "lat": 18.51990, "lon": 73.85680, "restricted": True},
    "perimeter_north": {"label": "north perimeter fence", "lat": 18.52130, "lon": 73.85690, "restricted": True},
    "perimeter_east":  {"label": "east perimeter fence",  "lat": 18.52050, "lon": 73.85770, "restricted": True},
}
PATROL_ROUTE = ["dock", "main_gate", "parking", "garage", "warehouse",
                "perimeter_east", "perimeter_north", "main_gate", "dock"]
PERIMETER_ZONES = {"perimeter_north", "perimeter_east"}


def zone_label(zone: str | None) -> str:
    if not zone:
        return "unknown location"
    return ZONES.get(zone, {}).get("label", zone.replace("_", " "))


# --- Rule thresholds ----------------------------------------------------------
AFTER_HOURS_START = 22  # 22:00
AFTER_HOURS_END = 6     # 06:00
LOITER_MINUTES = 3.0            # person continuously in one zone this long => loitering
VISIT_GAP_MINUTES = 10.0        # absence longer than this => next sighting is a new visit
ALERT_COOLDOWN_MINUTES = 10.0   # same rule + same subject won't re-fire inside this window
GROUP_SIZE = 3                  # >= this many people in one frame after hours => group alert
BATTERY_WARN_PCT = 25.0
BATTERY_CRIT_PCT = 15.0
WIND_WARN_MPS = 10.0
WIND_CRIT_MPS = 14.0
MAX_ALT_M = 120.0               # regulatory ceiling
