"""Behaviour tests. Run: pytest -q   (no API key needed; LLM paths fall back to templates)."""
import os
from datetime import date, datetime

os.environ["LLM_ENABLED"] = "0"

import pytest

from drone_agent import config
from drone_agent.entities import EntityMemory
from drone_agent.evaluate import evaluate, run_scenario, score_scenario
from drone_agent.index import Index
from drone_agent.perception import parse_caption
from drone_agent.pipeline import Pipeline
from drone_agent.scenarios import SCENARIOS, SCENARIOS_BY_ID, build_frames

D = date(2026, 12, 7)


def run_script(script: str, start_battery: float = 100.0):
    idx = Index(":memory:")
    p = Pipeline(idx, "t", "test", "sim", use_llm=False)
    for f in build_frames(script, D, start_battery):
        p.process(f)
    p.finish()
    return p, idx


# ---------------------------------------------------------------- perception
def test_truck_parsed_with_make_model_color():
    [d] = parse_caption("Blue Ford F150 entering through the main gate")
    assert (d.obj_type, d.color, d.make, d.model, d.subtype, d.action) == \
        ("vehicle", "blue", "Ford", "F150", "truck", "entering")


def test_subject_is_first_noun():
    [d] = parse_caption("two men loading boxes into the van")
    assert d.obj_type == "person" and d.count == 2


def test_negation_does_not_hide_other_objects():
    dets = parse_caption("White Toyota sedan parked, no people around")
    assert [d.obj_type for d in dets] == ["vehicle"]
    assert parse_caption("No activity at the main gate") == []


# ---------------------------------------------------------------- logging + index
def test_truck_logged_correctly():
    p, idx = run_script("12:00 | garage | Blue Ford F150 parked at the garage")
    assert any(l.message == "Blue Ford F150 spotted at garage yard, 12:00." for l in p.logs)
    rows = idx.detections("t", obj_type="vehicle", subtype="truck")
    assert len(rows) == 1 and rows[0]["zone"] == "garage" and rows[0]["ts"].endswith("12:00:00")


def test_index_query_by_time_and_object():
    p, idx = run_script("""
        09:00 | main_gate | White van entering through the main gate
        12:00 | garage    | Blue Ford F150 parked at the garage
        15:00 | parking   | Person in red jacket walking
    """)
    assert [f["frame_id"] for f in idx.frames("t", start="11:00", end="13:00")] == [2]
    assert {d["label"] for d in idx.detections("t", obj_type="vehicle")} == {"White van", "Blue Ford F150"}
    assert idx.search("t", "truck")[0]["frame_id"] == 2


# ---------------------------------------------------------------- entity memory
def test_blue_f150_entered_twice():
    p = run_scenario(SCENARIOS_BY_ID["day_patrol"])
    f150 = next(e for e in p.memory.snapshot() if e["label"] == "Blue Ford F150")
    assert f150["visit_count"] == 2
    assert any(a.rule_id == "REPEAT_VEHICLE" and "twice" in a.message for a in p.alerts)


def test_parked_car_seen_on_many_passes_is_one_visit():
    p = run_scenario(SCENARIOS_BY_ID["day_patrol"])
    toyota = next(e for e in p.memory.snapshot() if e["label"] == "White Toyota sedan")
    assert toyota["visit_count"] == 1 and toyota["sightings"] >= 4


def test_two_identical_cars_in_one_frame_are_two_entities():
    m = EntityMemory()
    dets = parse_caption("White sedan parked and a white sedan parked next to it")
    res = m.resolve_frame(dets, datetime(2026, 12, 7, 11), "parking", 1)
    assert len({r.entity.entity_id for r in res}) == 2


def test_different_colour_is_different_vehicle():
    p, _ = run_script("""
        10:00 | main_gate | Blue Ford F150 entering through the main gate
        10:01 | main_gate | Red Ford F150 entering through the main gate
    """)
    assert len([e for e in p.memory.snapshot() if e["obj_type"] == "vehicle"]) == 2


# ---------------------------------------------------------------- alerts
def test_alert_raised_at_midnight_for_loitering():
    p = run_scenario(SCENARIOS_BY_ID["midnight_loiter"])
    rules = [(a.rule_id, a.ts.strftime("%H:%M")) for a in p.alerts]
    assert ("AFTER_HOURS_PERSON", "00:01") in rules
    assert ("LOITERING", "00:04") in rules
    loiter = next(a for a in p.alerts if a.rule_id == "LOITERING")
    assert loiter.message.startswith("Person loitering at main gate") and loiter.severity == "high"


def test_no_security_alert_for_daytime_person():
    p, _ = run_script("10:00 | parking | Person in blue shirt walking to the warehouse")
    assert p.alerts == []


def test_perimeter_breach_is_critical():
    p = run_scenario(SCENARIOS_BY_ID["perimeter_breach"])
    breach = [a for a in p.alerts if a.rule_id == "PERIMETER_BREACH"]
    assert breach and breach[0].severity == "critical"
    assert not any(a.rule_id == "AFTER_HOURS_PERSON" for a in p.alerts)  # suppressed by breach


def test_cooldown_suppresses_repeat_alerts():
    p, _ = run_script("\n".join(f"00:{m:02d} | main_gate | Person standing at the gate" for m in range(1, 9)))
    assert sum(a.rule_id == "LOITERING" for a in p.alerts) == 1


def test_drone_safety_alerts():
    p = run_scenario(SCENARIOS_BY_ID["drone_safety"])
    assert {"BATTERY_LOW", "WIND_HIGH", "GPS_LOSS", "BATTERY_CRITICAL"} <= {a.rule_id for a in p.alerts}
    assert all(a.category == "safety" for a in p.alerts)


def test_every_alert_has_recommendation():
    for s in SCENARIOS:
        assert all(a.recommendation for a in run_scenario(s).alerts)


# ---------------------------------------------------------------- scenario ground truth
@pytest.mark.parametrize("s", [s for s in SCENARIOS if s.id != "lookalike_vehicles"], ids=lambda s: s.id)
def test_scenario_matches_ground_truth(s):
    r = score_scenario(s, run_scenario(s))
    assert r["fn"] == [] and r["fp"] == [], r


def test_lookalike_limitation_is_documented():
    """Known failure: a third identical sedan is merged into an earlier one (false repeat visit)."""
    r = score_scenario(SCENARIOS_BY_ID["lookalike_vehicles"], run_scenario(SCENARIOS_BY_ID["lookalike_vehicles"]))
    assert r["fp"] == ["REPEAT_VEHICLE@16:00"]


def test_eval_numbers():
    ev = evaluate()
    assert ev["recall"] == 1.0 and ev["fp"] == 1
