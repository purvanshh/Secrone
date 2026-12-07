"""Alert recommendations: the LLM explains, it never decides.

Every alert gets a deterministic template recommendation immediately (so nothing waits on an
API). If an LLM is available, it rewrites that into a context-aware recommendation using the
entity's history across the whole feed (visits, dwell, zones) — which is where an LLM adds
value over a template. The rule engine's decision is passed in as fact, not up for debate.
"""
from __future__ import annotations

from . import config, llm
from .schema import Alert

TEMPLATES = {
    "LOITERING": "Dispatch a guard to {zone} to check on the individual; keep the drone on station and record.",
    "AFTER_HOURS_PERSON": "Verify against the after-hours access list; if unknown, dispatch a guard to {zone}.",
    "PERIMETER_BREACH": "Treat as intrusion: dispatch security to {zone} immediately, hold drone overhead to track, notify the owner.",
    "AFTER_HOURS_VEHICLE": "Check plate/vehicle against expected deliveries; if unexpected, send a guard to {zone}.",
    "REPEAT_VEHICLE": "Confirm whether this vehicle is a known staff/delivery vehicle; flag for review if not.",
    "UNATTENDED_OBJECT": "Keep people away from the object at {zone} and have security inspect it.",
    "GROUP_AFTER_HOURS": "Dispatch security to {zone}; keep drone tracking the group and record.",
    "BATTERY_LOW": "Plan return-to-dock after the current waypoint; skip low-priority zones.",
    "BATTERY_CRITICAL": "Return to dock now; hand over coverage to fixed cameras until recharged.",
    "WIND_HIGH": "Lower altitude and shorten the patrol loop; be ready to return to dock.",
    "WIND_CRITICAL": "Abort patrol and return to dock; resume when wind drops below limit.",
    "GPS_LOSS": "Switch to hold/vision-positioning, climb to safe altitude and return to dock if GPS doesn't recover within 30 s.",
    "ALTITUDE_LIMIT": "Descend below the regulatory ceiling immediately.",
}

SYSTEM = (
    "You are the duty analyst for a drone-based property security system. A deterministic rule "
    "engine has ALREADY decided this alert fires; do not question whether it should. Write ONE "
    "concise recommendation (max 2 sentences, under 45 words) for the on-site guard or owner: what "
    "to do now and why, using the context given (history, dwell time, repeat visits, time of day, "
    "drone state). No preamble, no markdown."
)


def template_recommendation(alert: Alert) -> str:
    return TEMPLATES.get(alert.rule_id, "Review the footage and decide on follow-up.").format(
        zone=config.zone_label(alert.zone))


def llm_recommendation(alert: Alert, context: dict) -> str | None:
    prompt = (
        f"ALERT: {alert.message}\nRule: {alert.rule_id} | category {alert.category} | severity {alert.severity}\n"
        f"Evidence: {alert.evidence}\nContext: {context}\n"
        f"Default playbook step: {template_recommendation(alert)}"
    )
    return llm.complete(prompt, system=SYSTEM, model=config.EXPLAIN_MODEL, max_tokens=400,
                        effort="low", cache_tag="explain-v1")


def recommend(alert: Alert, context: dict, use_llm: bool = True) -> tuple[str, str]:
    """Returns (recommendation, source) where source is 'llm' or 'template'."""
    if use_llm:
        txt = llm_recommendation(alert, context)
        if txt:
            return txt, "llm"
    return template_recommendation(alert), "template"
