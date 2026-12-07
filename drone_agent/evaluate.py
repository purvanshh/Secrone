"""Alert precision / recall over the scripted scenarios (ground truth = Scenario.expected).

An expected alert counts as found if an alert with the same rule_id fires within
±TOLERANCE minutes of the expected time. Unmatched fired alerts are false positives.
"""
from __future__ import annotations

from datetime import datetime

from .index import Index
from .pipeline import Pipeline
from .scenarios import SCENARIOS, Scenario, build_frames

TOLERANCE_MIN = 2


def run_scenario(s: Scenario, index: Index | None = None, use_llm: bool = False) -> Pipeline:
    index = index or Index(":memory:")
    p = Pipeline(index, s.id, s.name, "sim", s.description, use_llm=use_llm)
    for f in build_frames(s.script, s.day, s.start_battery):
        p.process(f)
    p.finish()
    return p


def _minutes(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


def score_scenario(s: Scenario, p: Pipeline) -> dict:
    fired = [(a.rule_id, a.ts) for a in p.alerts]
    used = set()
    tp, fn = [], []
    for rule, t in s.expected:
        hit = None
        for i, (r, ts) in enumerate(fired):
            if i in used or r != rule:
                continue
            d = abs(ts.hour * 60 + ts.minute - _minutes(t))
            if min(d, 1440 - d) <= TOLERANCE_MIN:
                hit = i
                break
        if hit is None:
            fn.append(f"{rule}@{t}")
        else:
            used.add(hit)
            tp.append(f"{rule}@{t}")
    fp = [f"{r}@{ts.strftime('%H:%M')}" for i, (r, ts) in enumerate(fired) if i not in used]
    return {"scenario": s.id, "tp": tp, "fp": fp, "fn": fn}


def evaluate(use_llm: bool = False) -> dict:
    rows = [score_scenario(s, run_scenario(s, use_llm=use_llm)) for s in SCENARIOS]
    tp = sum(len(r["tp"]) for r in rows)
    fp = sum(len(r["fp"]) for r in rows)
    fn = sum(len(r["fn"]) for r in rows)
    return {
        "per_scenario": rows,
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else 1.0,
        "recall": round(tp / (tp + fn), 3) if tp + fn else 1.0,
        "computed_at": datetime.now().isoformat(timespec="seconds"),
    }
