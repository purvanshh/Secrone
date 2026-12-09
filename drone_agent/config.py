"""Central configuration: property zones, rule thresholds, model choices.

Everything a site operator would tune lives here so the rule engine stays deterministic
and auditable (no thresholds hidden inside prompts).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Load secrets (OPENAI_API_KEY, or ANTHROPIC_API_KEY for that provider) from a gitignored .env at the repo root. Real environment
# variables win over .env (override=False). The key is never logged.
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
except ImportError:  # deploy images may inject env vars directly
    pass
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("DB_PATH", DATA_DIR / "index.sqlite"))
LLM_CACHE_PATH = Path(os.environ.get("LLM_CACHE_PATH", DATA_DIR / "llm_cache.json"))
VIDEO_ANALYSIS_PATH = Path(os.environ.get("VIDEO_ANALYSIS_PATH", DATA_DIR / "video" / "analysis.json"))  # process_video output
# Which frozen real-video run the dashboard shows (data/eval/runs/<tag>/analysis.json). Chosen by the
# developer after the eval: v2_ctx = prompt v2 + previous-frame context.
DASHBOARD_VIDEO_RUN = os.environ.get("DASHBOARD_VIDEO_RUN", "v2_ctx")

# --- Models -----------------------------------------------------------------
# LLM_PROVIDER=openai (default) or anthropic. Override the model per role via env.
# The OpenAI default is the dated GPT-5.4 mini snapshot (verified against the models list endpoint
# on 2026-12-08) so cached results stay tied to one fixed model.
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
_DEFAULT_MODEL = {"openai": "gpt-5.4-mini-2026-03-17", "anthropic": "claude-opus-5-5"}.get(LLM_PROVIDER, "")
AGENT_MODEL = os.environ.get("AGENT_MODEL", _DEFAULT_MODEL)
VISION_MODEL = os.environ.get("VISION_MODEL", _DEFAULT_MODEL)
EXPLAIN_MODEL = os.environ.get("EXPLAIN_MODEL", _DEFAULT_MODEL)
# Set LLM_ENABLED=0 to force the deterministic fallbacks (useful for tests / no key).
LLM_ENABLED = os.environ.get("LLM_ENABLED", "1") == "1"
# Hard cap on live LLM calls per process per day (protects the public link's API spend).
MAX_LIVE_LLM_CALLS_PER_DAY = int(os.environ.get("MAX_LIVE_LLM_CALLS_PER_DAY", "40"))  # 1 per question, 1 per live recommendation/summary

# --- Property layout ----------------------------------------------------------
# A fictional fenced site. lat/lon are zone centres; the drone patrols them in order.
SITE_ORIGIN = (18.5204, 73.8567)
ZONES: dict[str, dict] = {
    "dock":            {"label": "drone dock",       "lat": 18.52040, "lon": 73.85670, "restricted": False},
    "main_gate":       {"label": "main gate",        "lat": 18.52095, "lon": 73.85640, "restricted": True},
    "parking":         {"label": "parking lot",      "lat": 18.52070, "lon": 73.85700, "restricted": False},
    "garage":          {"label": "garage yard",      "lat": 18.52020, "lon": 73.85720, "restricted": False},
    "warehouse":       {"label": "warehouse",        "lat": 18.51990, "lon": 73.85680, "restricted": True},
    "perimeter_north": {"label": "north perimeter fence", "lat": 18.52130, "lon": 73.85690, "restricted": True},
    "perimeter_east":  {"label": "east perimeter fence",  "lat": 18.52050, "lon": 73.85770, "restricted": True},
    # Sub-zones of the garage block (the real clip). "garage" is the yard in front of the two roll-up doors.
    "left_garage_doorway":  {"label": "left garage doorway",  "lat": 18.52018, "lon": 73.85716, "restricted": False},
    "right_garage_doorway": {"label": "right garage doorway", "lat": 18.52018, "lon": 73.85724, "restricted": False},
    "left_garage":          {"label": "inside left garage",   "lat": 18.52015, "lon": 73.85716, "restricted": False},
    "right_garage":         {"label": "inside right garage",  "lat": 18.52015, "lon": 73.85724, "restricted": False},
}

# What the camera can see when the drone is at a zone. Absence ("it's gone") may only be inferred
# for zones in view, so a close-up of one doorway can't mark the yard or a parked car as gone.
# camera_mode/zoom are NOMINAL values for the clip (the video has no gimbal metadata).
CAMERA_VIEWS: dict[str, dict] = {
    "garage": {"in_view": ["garage", "left_garage_doorway", "right_garage_doorway"],
               "camera_mode": "patrol", "zoom": 1.0},
    "left_garage_doorway": {"in_view": ["left_garage_doorway"], "camera_mode": "inspect", "zoom": 2.5},
}


def camera_view(zone: str) -> dict:
    return CAMERA_VIEWS.get(zone, {"in_view": [zone], "camera_mode": "patrol", "zoom": 1.0})


# A vehicle that vanishes while its last zone was a doorway is presumed inside that garage.
GARAGE_DOORWAYS = {"left_garage_doorway": "left_garage", "right_garage_doorway": "right_garage"}
GARAGE_INTERIORS = {"left_garage", "right_garage"}

# Site file: landmark descriptions for the VLM, landmark -> zone mapping and the fixture inventory.
# The prompt template in video.py is generic; everything about this particular site lives here.
SITE_FILE = Path(os.environ.get("SITE_FILE", ROOT / "drone_agent" / "sites" / "garage_yard.json"))
SITE: dict = json.loads(SITE_FILE.read_text())
SCENE_LOCATION_ZONES = {k: v["zone"] for k, v in SITE["scene_locations"].items() if v.get("zone")}
SITE_FIXTURES: dict[str, list[dict]] = {z: f for z, f in SITE.get("fixtures", {}).items() if not z.startswith("_")}
KNOWN_VEHICLES: list[dict] = SITE.get("known_vehicles", [])   # allowlist: logged, never alerted on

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

# --- Real-video perception guards (deterministic, applied in code, not in the prompt) -------------
MAKE_MODEL_MIN_CONFIDENCE = 0.8   # VLM make/model below this confidence is dropped, not guessed
# Time-based persistence, the same rule for every feed. A frame stands for the interval since the
# previous frame, so at 1 fps an object must be in 3 consecutive frames; a sparse feed (one frame per
# patrol pass, minutes apart) needs 1. Used for unattended objects AND for missing fixtures.
PERSIST_SECONDS = float(os.environ.get("PERSIST_SECONDS", "3"))
SCENE_BASELINE_FRAMES = 3         # fixtures are also learned from the first N continuous patrol frames of a view
FROZEN_FEED_SECONDS = PERSIST_SECONDS   # identical frame hashes spanning this long = frozen feed
DOOR_CONFIRM_FRAMES = 2           # a door state must hold N consecutive frames before it is logged
# Optional: pass the previous frame's structured summary to the VLM (compare with/without in eval).
VLM_PREV_CONTEXT = os.environ.get("VLM_PREV_CONTEXT", "0") == "1"
