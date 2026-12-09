"""Scripted scenarios = the test harness with known ground truth.

Each scenario is a list of text frames (time | zone | description | telemetry overrides) plus
the alerts a human analyst would expect. `expected` drives both the pytest suite and the
precision/recall numbers in the report. Times crossing midnight roll the date forward.

The same line format powers the dashboard's "custom feed" box, so reviewers can type their
own frames ("00:01 | main_gate | person standing at the gate") and watch the agent react.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .perception import parse_caption
from .schema import FrameEvent
from .telemetry import TelemetrySimulator


@dataclass
class Scenario:
    id: str
    name: str
    description: str
    day: date
    script: str                      # one frame per line: HH:MM | zone | caption | k=v,k=v
    expected: list[tuple[str, str]] = field(default_factory=list)   # (rule_id, "HH:MM")
    expected_visits: dict[str, int] = field(default_factory=dict)   # entity label -> visits
    notes: str = ""
    start_battery: float = 100.0


def _coerce(v: str):
    v = v.strip()
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return float(v)
    except ValueError:
        return v


def parse_script(script: str, day: date, start_frame: int = 1) -> list[dict]:
    """Parse 'HH:MM | zone | caption | k=v' lines into raw frame dicts (rolls date at midnight)."""
    rows, prev, cur_day = [], None, day
    for line in script.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            raise ValueError(f"bad frame line (need 'HH:MM | zone | caption'): {line!r}")
        hh, mm = (int(x) for x in parts[0].split(":")[:2])
        t = datetime.combine(cur_day, datetime.min.time()).replace(hour=hh, minute=mm)
        if prev and t < prev:
            cur_day += timedelta(days=1)
            t += timedelta(days=1)
        prev = t
        overrides = {}
        if len(parts) > 3 and parts[3]:
            for kv in parts[3].split(","):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    overrides[k.strip()] = _coerce(v)
        rows.append({"ts": t, "zone": parts[1], "caption": parts[2], "telemetry": overrides})
    return rows


def build_frames(script: str, day: date, start_battery: float = 100.0, seed: int = 7) -> list[FrameEvent]:
    sim = TelemetrySimulator(seed=seed, start_battery=start_battery)
    frames = []
    for i, row in enumerate(parse_script(script, day), start=1):
        tel = sim.step(row["ts"], row["zone"], row["telemetry"])
        frames.append(FrameEvent(frame_id=i, ts=row["ts"], source="sim", telemetry=tel,
                                 caption=row["caption"], detections=parse_caption(row["caption"]),
                                 fixture_census=False))
    return frames


D = date(2026, 12, 7)

SCENARIOS: list[Scenario] = [
    Scenario(
        id="day_patrol", name="Business day · repeat vehicle",
        description="Normal daytime traffic. A blue Ford F150 visits twice; a parked sedan is seen on "
                    "several passes but never leaves (must NOT count as repeat visits). No security alerts expected.",
        day=D,
        script="""
08:55 | main_gate | White Toyota sedan entering through the main gate
08:57 | parking   | White Toyota sedan parked; a man in blue shirt walking to the warehouse
10:30 | warehouse | Delivery van unloading boxes at the warehouse; a worker in orange vest standing nearby
10:41 | main_gate | Delivery van exiting through the main gate
12:00 | garage    | Blue Ford F150 parked at the garage
12:01 | garage    | Blue Ford F150 exiting the garage
12:03 | main_gate | Blue Ford F150 exiting through the main gate
12:20 | garage    | No activity at the garage
13:05 | parking   | White Toyota sedan parked, no people around
14:30 | main_gate | Blue Ford F150 entering through the main gate
14:33 | garage    | Blue Ford F150 parked at the garage and a man in grey jacket unloading a box
16:10 | parking   | White Toyota sedan parked; a dog running across the parking lot
17:45 | parking   | White Toyota sedan exiting the parking lot
""",
        expected=[("REPEAT_VEHICLE", "14:30")],
        expected_visits={"Blue Ford F150": 2, "White Toyota sedan": 1},
    ),
    Scenario(
        id="midnight_loiter", name="Midnight loiterer at main gate",
        description="One person arrives at the main gate just after midnight and stays for several minutes.",
        day=D,
        script="""
23:50 | main_gate | No activity at the main gate
23:55 | parking   | Parking lot empty
00:01 | main_gate | Person in dark hoodie standing near the main gate
00:02 | main_gate | Person in dark hoodie pacing near the gate
00:03 | main_gate | Person standing at the gate, looking at the keypad
00:04 | main_gate | Person in dark hoodie still standing by the main gate
00:06 | parking   | Person in dark hoodie walking toward the parking lot
00:09 | parking   | No activity, parking lot is empty
""",
        expected=[("AFTER_HOURS_PERSON", "00:01"), ("LOITERING", "00:04")],
    ),
    Scenario(
        id="perimeter_breach", name="Perimeter breach + unattended bag",
        description="Two people climb the north fence at 02:10, move to the warehouse and leave a bag behind.",
        day=D,
        script="""
02:05 | perimeter_east  | No activity along the east fence
02:10 | perimeter_north | Two people climbing the north fence
02:11 | perimeter_north | Two people walking toward the warehouse, one carrying a bag
02:13 | warehouse       | Two people tampering with the warehouse door
02:15 | warehouse       | Black backpack left unattended near the warehouse door
02:17 | main_gate       | No activity at the main gate
""",
        expected=[("PERIMETER_BREACH", "02:10"), ("UNATTENDED_OBJECT", "02:15")],
    ),
    Scenario(
        id="drone_safety", name="Drone safety: battery, wind, GPS",
        description="Afternoon patrol on an ageing battery with a wind gust and a GPS dropout.",
        day=D, start_battery=45,
        script="""
15:00 | dock            | Drone launching from dock
15:02 | main_gate       | No activity at the main gate
15:05 | parking         | Dog running across the parking lot
15:08 | garage          | No activity at the garage | battery_pct=27
15:10 | warehouse       | Worker in orange vest loading a truck | battery_pct=24
15:12 | perimeter_east  | No activity along the east fence | wind_mps=11.5
15:14 | perimeter_north | No activity along the north fence | gps_ok=false,mode=hold
15:16 | main_gate       | No activity at the main gate | battery_pct=14,wind_mps=6
15:18 | dock            | Drone docked | mode=docked
""",
        expected=[("BATTERY_LOW", "15:10"), ("WIND_HIGH", "15:12"), ("GPS_LOSS", "15:14"),
                  ("BATTERY_CRITICAL", "15:16")],
    ),
    Scenario(
        id="after_hours_vehicle", name="After-hours van + group at gate",
        description="A white van makes an unscheduled late-night pickup at the warehouse; later a group gathers at the gate.",
        day=D,
        script="""
21:50 | main_gate | No activity at the main gate
23:15 | main_gate | White van entering through the main gate
23:17 | warehouse | White van parked at the warehouse while two men loading boxes into the van
23:25 | main_gate | White van exiting through the main gate
23:50 | main_gate | A group of four people standing near the main gate
23:52 | main_gate | Group of four people standing at the gate
23:53 | main_gate | Group of four people still standing at the main gate
""",
        expected=[("AFTER_HOURS_VEHICLE", "23:15"), ("AFTER_HOURS_PERSON", "23:17"),
                  ("AFTER_HOURS_PERSON", "23:50"), ("GROUP_AFTER_HOURS", "23:50"), ("LOITERING", "23:53")],
    ),
    Scenario(
        id="lookalike_vehicles", name="Known limitation: look-alike sedans",
        description="Two identical white sedans park together and leave; hours later a THIRD white sedan arrives. "
                    "Without plates, attribute matching can't tell them apart. Kept in the eval on purpose.",
        day=D,
        script="""
11:00 | parking   | White sedan parked and a white sedan parked next to it
11:02 | parking   | White sedan parked and a white sedan parked beside it
13:30 | parking   | No activity, parking lot is empty
16:00 | main_gate | White sedan entering through the main gate
""",
        expected=[],  # ground truth: the 16:00 car is a different vehicle -> any REPEAT_VEHICLE is a false positive
        notes="Expected failure: system merges the third sedan into an earlier one and reports a repeat visit.",
    ),
]

SCENARIOS_BY_ID = {s.id: s for s in SCENARIOS}
