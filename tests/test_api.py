import os

os.environ["LLM_ENABLED"] = "0"
os.environ.setdefault("DB_PATH", "/tmp/drone_agent_test.sqlite")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

c = TestClient(app)


def test_runs_and_alerts():
    runs = {r["run_id"] for r in c.get("/api/runs").json()}
    assert {"day_patrol", "midnight_loiter"} <= runs
    alerts = c.get("/api/runs/midnight_loiter/alerts").json()
    assert any(a["rule_id"] == "LOITERING" for a in alerts)


def test_query_truck_events():
    rows = c.get("/api/runs/day_patrol/detections", params={"obj_type": "vehicle", "subtype": "truck"}).json()
    assert rows and all("F150" in r["label"] for r in rows)


def test_ask_fallback_uses_tools():
    r = c.post("/api/runs/day_patrol/ask", json={"question": "Show all truck events"}).json()
    assert r["tool_calls"] and "14:30" in r["answer"]


def test_custom_feed():
    script = "00:01 | main_gate | Person standing at the gate\n00:05 | main_gate | Person standing at the gate"
    r = c.post("/api/custom", json={"script": script}).json()
    alerts = c.get(f"/api/runs/{r['run_id']}/alerts").json()
    assert {"AFTER_HOURS_PERSON", "LOITERING"} <= {a["rule_id"] for a in alerts}


def test_bad_zone_rejected():
    assert c.post("/api/custom", json={"script": "00:01 | moon | person"}).status_code == 400
