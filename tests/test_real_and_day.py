"""Behaviour tests on the real clip (frozen v2/v2_ctx perception, replayed: no API calls) and the
simulated full day with the real clip inside it."""
import os
from datetime import datetime

os.environ["LLM_ENABLED"] = "0"

import pytest

from drone_agent import config, fullday, replays
from drone_agent.index import Index
from drone_agent.pipeline import Pipeline

RUNS = config.DATA_DIR / "eval" / "runs"
needs_runs = pytest.mark.skipif(not (RUNS / "v2_ctx" / "analysis.json").exists(), reason="frozen runs not present")


def run(frames, known=None):
    p = Pipeline(Index(":memory:"), "t", "t", "video", use_llm=False, known_vehicles=known)
    for f in frames:
        p.process(f)
    return p


def vehicles(p):
    return [e for e in p.memory.entities.values() if e.obj_type == "vehicle"]


# ---------------------------------------------------------------- full day
@pytest.fixture(scope="module")
def day():
    return run(fullday.build_day())


@needs_runs
def test_full_day_raises_exactly_the_expected_alerts(day):
    got = sorted((a.rule_id, a.ts.strftime("%H:%M")) for a in day.alerts)
    assert got == sorted(fullday.EXPECTED)


@needs_runs
def test_midnight_loitering_in_full_day(day):
    loiter = [a for a in day.alerts if a.rule_id == "LOITERING"]
    assert [(a.ts.strftime("%H:%M"), a.zone, a.severity) for a in loiter] == [("00:04", "main_gate", "high")]
    assert any(a.rule_id == "AFTER_HOURS_PERSON" and a.ts.strftime("%H:%M") == "00:01" for a in day.alerts)


@needs_runs
def test_1830_exit_links_to_real_video_car_with_dwell(day):
    sedans = [e for e in vehicles(day) if e.attrs.get("color") == "light blue"]
    assert len(sedans) == 1, "real-clip sedan and 18:30 simulated exit must be ONE entity"
    car = sedans[0]
    assert car.visit_count == 1
    assert car.stays == [{"zone": "left_garage", "from": "2026-12-08T14:00:26", "to": "2026-12-08T18:30:00",
                          "minutes": 269.6}]
    msg = next(l.message for l in day.logs if l.entity_id == car.entity_id and l.ts.strftime("%H:%M") == "18:30")
    assert "last seen 14:00:26" in msg and "4 h 29 min" in msg
    # the link crosses sources: first seen in a real frame, re-seen in a simulated one
    srcs = {f.source for f in day.frames for d in f.detections if d.entity_id == car.entity_id}
    assert srcs == {"video", "sim"}


# ---------------------------------------------------------------- real clip
@needs_runs
@pytest.mark.parametrize("tag", ["v2", "v2_ctx"])
def test_object_permanence_car_inside_garage_not_departed(tag):
    p = run(replays.real_frames(tag))
    [car] = vehicles(p)
    assert car.status == "inside_garage (presumed)"
    assert car.absent_since is None and car.presumed_zone == "left_garage"
    assert car.presumed_since.strftime("%H:%M:%S") == "14:00:26"


@needs_runs
@pytest.mark.parametrize("tag", ["v2", "v2_ctx"])
def test_person_continuity_one_person_entity(tag):
    p = run(replays.real_frames(tag))
    assert sum(e.obj_type == "person" for e in p.memory.entities.values()) == 1


# ---------------------------------------------------------------- allowlist replay
@needs_runs
def test_allowlist_replay_same_frames_different_outcome():
    base = replays.real_frames("v2_ctx")
    day_known = replays.retime(base, datetime(2026, 12, 8, 14))
    night_unknown = replays.retime(base, datetime(2026, 12, 8, 2), note="re-timed")
    assert replays.perception_hash(day_known) == replays.perception_hash(night_unknown)

    known = run(day_known)                       # site allowlist on
    unknown = run(night_unknown, known=[])       # allowlist off
    assert known.alerts == []
    assert any("known vehicle on the allowlist" in l.message for l in known.logs)
    rules = {a.rule_id for a in unknown.alerts}
    assert "AFTER_HOURS_VEHICLE" in rules

    control = run(night_unknown)                 # 02:00 with allowlist on: only the vehicle alert goes
    assert "AFTER_HOURS_VEHICLE" not in {a.rule_id for a in control.alerts}


# ---------------------------------------------------------------- frozen feed
@needs_runs
def test_frozen_feed_raised_suppressed_and_cleared():
    frames = replays.frozen_variant(replays.real_frames("v2_ctx"))
    p = run(frames)
    by_rule = {a.rule_id: a for a in p.alerts}
    frozen, recovered = by_rule["FEED_FROZEN"], by_rule["FEED_RECOVERED"]
    assert frozen.category == "safety" and "observations unreliable" in frozen.message
    assert recovered.frame_id > frozen.frame_id
    assert sum(a.rule_id == "FEED_FROZEN" for a in p.alerts) == 1
    # repeated frames = frames 27..36; no presumption or absence inferred from them
    frozen_ids = {f.frame_id for f in frames if f.synthetic_note and f.synthetic_note.startswith("simulated fault")}
    assert frozen_ids == set(range(27, 37))
    assert not any(l.kind == "presumed" and l.frame_id in frozen_ids for l in p.logs)
    # once live frames resume, permanence still works
    [car] = vehicles(p)
    assert car.status == "inside_garage (presumed)"


# ---------------------------------------------------------------- explicit negatives (premise check in the tools)
@needs_runs
def test_tools_return_explicit_negative_for_events_that_did_not_happen():
    from drone_agent.agent import Tools
    from drone_agent.build import build_all
    idx = Index(":memory:")
    build_all(idx)
    t = Tools(idx, "full_day")
    r = t.list_alerts(rule="FEED_FROZEN")
    assert r["message"] == "No FEED_FROZEN alerts in this run." and "GPS_LOSS" in r["alert_types_that_did_fire"]
    assert t.query_by_object("vehicle", color="red", subtype="truck") == {"message": "No red truck events recorded in this run."}
    assert isinstance(t.list_alerts(rule="GPS_LOSS"), list)  # positive case still returns rows
