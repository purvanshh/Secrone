"""Simulated drone telemetry.

Telemetry is what turns "person detected" into "person at the main gate at 00:03": the frame's
zone comes from where the drone is, not from the image. The simulator also produces the
drone's own health signals (battery, wind, GPS) that drive the *safety* alerts.
"""
from __future__ import annotations

import math
import random
from datetime import datetime

from . import config
from .schema import Telemetry


def _heading(a: str, b: str) -> float:
    za, zb = config.ZONES[a], config.ZONES[b]
    dy, dx = zb["lat"] - za["lat"], zb["lon"] - za["lon"]
    return (math.degrees(math.atan2(dx, dy)) + 360) % 360


class TelemetrySimulator:
    """Generates plausible telemetry for a given timestamp + zone.

    Battery drains with flight time; wind does a slow random walk. Any field can be
    overridden per frame by a scenario (that's how we script low-battery or GPS-loss tests).
    """

    def __init__(self, seed: int = 7, start_battery: float = 100.0, drain_per_min: float = 0.6,
                 recharge_gap_min: float = 20.0):
        self.recharge_gap_min = recharge_gap_min
        self.rng = random.Random(seed)
        self.battery = start_battery
        self.drain_per_min = drain_per_min
        self.wind = 3.0
        self.prev_ts: datetime | None = None
        self.prev_zone: str | None = None

    def step(self, ts: datetime, zone: str, overrides: dict | None = None) -> Telemetry:
        overrides = overrides or {}
        if zone not in config.ZONES:
            raise ValueError(f"unknown zone {zone!r}; known: {sorted(config.ZONES)}")
        if self.prev_ts is not None:
            minutes = max(0.0, (ts - self.prev_ts).total_seconds() / 60)
            if minutes > self.recharge_gap_min:
                self.battery = 100.0  # long gap = drone was docked and recharged between sorties
            else:
                self.battery = max(0.0, self.battery - self.drain_per_min * minutes)
        self.wind = max(0.0, self.wind + self.rng.uniform(-0.6, 0.6))
        z = config.ZONES[zone]
        heading = _heading(self.prev_zone, zone) if self.prev_zone and self.prev_zone != zone else 0.0
        fields = dict(
            ts=ts,
            lat=z["lat"] + self.rng.uniform(-0.00003, 0.00003),
            lon=z["lon"] + self.rng.uniform(-0.00003, 0.00003),
            alt_m=0.0 if zone == "dock" else 40.0 + self.rng.uniform(-2, 2),
            heading_deg=round(heading, 1),
            zone=zone,
            battery_pct=round(self.battery, 1),
            wind_mps=round(self.wind, 1),
            gps_ok=True,
            mode="docked" if zone == "dock" else "patrol",
        )
        view = config.camera_view(zone)
        fields.update(camera_mode=view["camera_mode"], zoom=view["zoom"], zones_in_view=list(view["in_view"]))
        fields.update(overrides)
        if "battery_pct" in overrides:  # keep drain continuous after a scripted jump
            self.battery = float(overrides["battery_pct"])
        if "wind_mps" in overrides:
            self.wind = float(overrides["wind_mps"])
        self.prev_ts, self.prev_zone = ts, zone
        return Telemetry(**fields)
