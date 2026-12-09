"""Alert recommendations: the LLM explains, it never decides.

Every alert gets a deterministic template recommendation immediately (so nothing waits on an
API). If an LLM is available, it rewrites that into a context-aware recommendation using the
entity's history across the whole feed (visits, dwell, zones) — which is where an LLM adds
value over a template. The rule engine's decision is passed in as fact, not up for debate.
"""
from __future__ import annotations

from . import config, llm
from .schema import Alert

# What a guard or operator can actually do with THIS system. Recommendations may use only these.
CAPABILITIES = ("review the recorded frames and logs, dispatch a guard to a zone, contact the property owner, "
                "check a vehicle against the known-vehicles allowlist, keep the drone on station over an area, and "
                "for drone safety alerts command the drone (return to dock, hold position, lower altitude, shorten "
                "the patrol)")

TEMPLATES = {
    "LOITERING": "Dispatch a guard to {zone} to check on the individual; keep the drone on station over the area.",
    "AFTER_HOURS_PERSON": "Contact the owner to confirm whether anyone is expected; if not, dispatch a guard to {zone}.",
    "PERIMETER_BREACH": "Treat as intrusion: dispatch security to {zone} immediately, hold drone overhead to track, notify the owner.",
    "AFTER_HOURS_VEHICLE": "Check the vehicle against the allowlist and contact the owner; if it is unexpected, send a guard to {zone}.",
    "REPEAT_VEHICLE": "Check the vehicle against the allowlist; if it is not on it, review its visits and contact the owner.",
    "UNATTENDED_OBJECT": "Keep people away from the object at {zone} and have security inspect it.",
    "GROUP_AFTER_HOURS": "Dispatch security to {zone}; keep drone tracking the group and record.",
    "BATTERY_LOW": "Plan return-to-dock after the current waypoint; skip low-priority zones.",
    "BATTERY_CRITICAL": "Return to dock now; note the coverage gap and have a guard cover priority zones until recharged.",
    "WIND_HIGH": "Lower altitude and shorten the patrol loop; be ready to return to dock.",
    "WIND_CRITICAL": "Abort patrol and return to dock; resume when wind drops below limit.",
    "GPS_LOSS": "Command the drone to hold position, then return to dock if GPS does not recover within 30 s.",
    "ALTITUDE_LIMIT": "Descend below the regulatory ceiling immediately.",
    "FEED_FROZEN": "Treat the latest observations as unreliable; dispatch a guard to {zone} or keep the drone on station until live frames resume.",
    "FEED_RECOVERED": "Review the frames recorded just before and after the freeze; send a guard to {zone} if anything changed.",
}

SYSTEM = (
    "You are the duty analyst for a drone-based property security system. A deterministic rule "
    "engine has ALREADY decided this alert fires; do not question whether it should. Write ONE "
    "concise recommendation (max 2 sentences, under 45 words) for the on-site guard or owner: what "
    "to do now and why, using the context given (history, dwell time, repeat visits, time of day, "
    "drone state). No preamble, no markdown. Recommend ONLY actions possible with this system: "
    + CAPABILITIES + ". Never mention licence plates, facial recognition, access lists, other cameras or any "
    "capability not in that list."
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
                        effort="low", cache_tag="explain-v2")


def recommend(alert: Alert, context: dict, use_llm: bool = True) -> tuple[str, str]:
    """Returns (recommendation, source) where source is 'llm' or 'template'."""
    if use_llm:
        txt = llm_recommendation(alert, context)
        if txt:
            return txt, "llm"
    return template_recommendation(alert), "template"
