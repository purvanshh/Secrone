"""Evaluate frozen VLM runs of the real clip against hand labels.

Usage:
  python scripts/eval_real.py                      # runs v1, v2, v2_ctx against data/eval/labels.csv
  python scripts/eval_real.py --runs v2 --labels path/to/labels.csv
  python scripts/eval_real.py --snapshot eval_before_fixes   # also freeze table, wrong frames and logs (write-once)

For each frozen run (data/eval/runs/<tag>/raw_vlm.json) the raw VLM outputs are replayed through the
CURRENT pipeline (entity memory, scene tracker, rules), with the same telemetry and camera plan for
every run, so the runs differ only in perception. No API calls are made.

Metrics (numbers are reported exactly as computed; percentages are truncated, never rounded up):
  * per-field accuracy over frames you labelled (empty label cells are skipped):
      car_present, car_location, person_present, left_door_state, right_door_state
    car_location uses what the pipeline believes, including object permanence: if the car is not
    visible and entity memory presumes it inside a garage, the prediction is inside_garage.
    v1 has no door or location fields in its schema, so those are reported as n/a for v1.
  * vehicle entities created (correct answer for this clip: 1)
  * fixture false alarms: UNATTENDED_OBJECT alerts. Assumes the clip contains no real unattended
    object; an alert on a frame whose fixture_change label is not "none" is counted separately.
  * missing-fixture false logs: "Fixture missing" logs with no labelled fixture change within
    +/- PERSIST_SECONDS of that frame.
Writes data/eval/results_real_latest.md (table) and data/eval/results_real_frames.csv (per-frame detail).
"""
import argparse
import csv
import json
import math
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

os.environ["LLM_ENABLED"] = "0"  # replay only: never call a model
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from drone_agent import config  # noqa: E402
from drone_agent.index import Index  # noqa: E402
from drone_agent.pipeline import Pipeline  # noqa: E402
from drone_agent.schema import Detection, FrameEvent  # noqa: E402
from drone_agent.telemetry import TelemetrySimulator  # noqa: E402
from drone_agent.video import VLMFrame, scene_of, to_detection  # noqa: E402

RUNS_DIR = ROOT / "data" / "eval" / "runs"
START = datetime.fromisoformat("2026-12-08T14:00:00")
CAMERA_MOVE_FROM_FRAME = 28          # measured on the clip (see scripts/phase1_captions.py)
FIELDS = ["car_present", "car_location", "person_present", "left_door_state", "right_door_state"]
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}


# ---------------------------------------------------------------- labels
def norm_label(field: str, v: str) -> str | None:
    v = (v or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not v:
        return None
    if field in ("car_present", "person_present"):
        return "yes" if v in YES else "no" if v in NO else v
    return v


def load_labels(path: Path) -> dict[int, dict]:
    with open(path, newline="") as f:
        return {int(r["frame"]): r for r in csv.DictReader(f)}


# ---------------------------------------------------------------- replay
def v1_detection(o: dict) -> Detection:
    """v1 outputs used free text; normalise lightly, no landmark zone (v1 had none)."""
    low = lambda v: v.strip().lower() if isinstance(v, str) and v.strip() and v.lower() not in ("unknown", "none", "null") else None
    return Detection(obj_type=o["obj_type"], subtype=low(o.get("subtype")), color=low(o.get("color")),
                     action=low(o.get("action")), carrying=low(o.get("carrying")), count=max(1, o.get("count") or 1),
                     location_in_frame=low(o.get("location_in_frame")))


def build_frames(tag: str) -> tuple[list[FrameEvent], bool]:
    raw = json.loads((RUNS_DIR / tag / "raw_vlm.json").read_text())
    has_scene = "left_door" in raw[0]["output"]
    sim = TelemetrySimulator(seed=11)
    frames = []
    for r in raw:
        n = r["frame"]
        ts = START + timedelta(seconds=n - 1)
        zone = "garage" if n < CAMERA_MOVE_FROM_FRAME else "left_garage_doorway"
        if has_scene:
            vf = VLMFrame.model_validate(r["output"])
            dets = [to_detection(o) for o in vf.objects]
            scene, caption = scene_of(vf, dets), vf.caption
        else:
            dets, scene, caption = [v1_detection(o) for o in r["output"]["objects"]], None, r["output"]["caption"]
        frames.append(FrameEvent(frame_id=n, ts=ts, source="video", telemetry=sim.step(ts, zone), caption=caption,
                                 detections=dets, scene=scene, sample_interval_s=1.0))
    return frames, has_scene


def replay(tag: str) -> dict:
    frames, has_scene = build_frames(tag)
    p = Pipeline(Index(":memory:"), f"eval_{tag}", tag, "video", use_llm=False)
    preds = {}
    for f in frames:
        out = p.process(f)
        car_visible = any(d.obj_type == "vehicle" for d in f.detections)
        if not has_scene:
            loc = None
        elif car_visible:
            loc = f.scene.vehicle_location
        else:
            presumed = [e for e in p.memory.entities.values() if e.obj_type == "vehicle" and e.presumed_zone]
            loc = "inside_garage" if any(e.presumed_zone in config.GARAGE_INTERIORS for e in presumed) else "unknown"
        preds[f.frame_id] = {
            "car_present": "yes" if car_visible else "no",
            "car_location": loc,
            "person_present": "yes" if any(d.obj_type == "person" for d in f.detections) else "no",
            "left_door_state": f.scene.left_door if has_scene else None,
            "right_door_state": f.scene.right_door if has_scene else None,
            "unattended_alerts": sum(a.rule_id == "UNATTENDED_OBJECT" for a in out["alerts"]),
            "missing_logs": sum(l.kind == "fixture" and l.message.startswith("Fixture missing") for l in out["logs"]),
        }
    vehicles = sum(e.obj_type == "vehicle" for e in p.memory.entities.values())
    persons = sum(e.obj_type == "person" for e in p.memory.entities.values())
    log = [f"f{l.frame_id:02d} [{l.kind}] {l.message}" for l in p.logs] + \
          [f"f{a.frame_id:02d} ALERT {a.rule_id} ({a.severity}): {a.message}" for a in p.alerts] + \
          ["entities: " + ", ".join(f"{e['entity_id']} {e['label']} ({e['status']})"
                                    for e in p.memory.snapshot() if e["obj_type"] != "object")]
    return {"preds": preds, "vehicles": vehicles, "persons": persons, "has_scene": has_scene, "log": log}


# ---------------------------------------------------------------- scoring
def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({math.floor(1000 * a / b) / 10:.1f}%)" if b else "no labels"


def score(res: dict, labels: dict[int, dict]) -> dict:
    out = {}
    for field in FIELDS:
        pairs = [(norm_label(field, labels[n].get(field, "")), p[field]) for n, p in res["preds"].items() if n in labels]
        pairs = [(g, pr) for g, pr in pairs if g is not None]
        if all(pr is None for _, pr in pairs) and pairs:
            out[field] = "n/a (not in this run's schema)"
            continue
        out[field] = pct(sum(g == pr for g, pr in pairs), len(pairs))
    change_frames = {n for n, r in labels.items() if norm_label("x", r.get("fixture_change", "")) not in (None, "none")}
    window = math.ceil(config.PERSIST_SECONDS)
    near_change = lambda n: any(abs(n - c) <= window for c in change_frames)
    ua = [(n, p["unattended_alerts"]) for n, p in res["preds"].items() if p["unattended_alerts"]]
    ml = [(n, p["missing_logs"]) for n, p in res["preds"].items() if p["missing_logs"]]
    out["vehicle_entities"] = f"{res['vehicles']} (correct: 1)"
    out["person_entities"] = f"{res['persons']} (correct: 1)"
    out["fixture_false_alarms"] = str(sum(k for n, k in ua if n not in change_frames))
    out["unattended_on_labelled_change"] = str(sum(k for n, k in ua if n in change_frames))
    out["missing_false_logs"] = str(sum(k for n, k in ml if not near_change(n)))
    out["missing_true_logs"] = str(sum(k for n, k in ml if near_change(n)))
    return out


ROWS = [("car_present", "car_present accuracy"), ("car_location", "car_location accuracy"),
        ("person_present", "person_present accuracy"), ("left_door_state", "left_door_state accuracy"),
        ("right_door_state", "right_door_state accuracy"), ("vehicle_entities", "vehicle entities created"),
        ("person_entities", "person entities created"),
        ("fixture_false_alarms", "fixture false alarms (UNATTENDED_OBJECT)"),
        ("missing_false_logs", "missing-fixture false logs"),
        ("missing_true_logs", "missing-fixture logs near a labelled change"),
        ("unattended_on_labelled_change", "UNATTENDED_OBJECT on a labelled change frame")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="v1,v2,v2_ctx")
    ap.add_argument("--labels", type=Path, default=ROOT / "data" / "eval" / "labels.csv")
    ap.add_argument("--snapshot", default="", help="freeze outputs under data/eval/<name>/ (write-once)")
    a = ap.parse_args()
    tags = a.runs.split(",")
    labels = load_labels(a.labels)
    n_labelled = sum(any(norm_label(f, r.get(f, "")) for f in FIELDS) for r in labels.values())
    results = {t: replay(t) for t in tags}
    scores = {t: score(results[t], labels) for t in tags}

    meta = {t: json.loads((RUNS_DIR / t / "meta.json").read_text()) for t in tags}
    desc = {t: f"prompt {meta[t].get('prompt_version', 'v1')}, prev_context={meta[t].get('prev_context', False)}"
            for t in tags}
    lines = [f"Real clip, {len(labels)} sampled frames (1 fps), {n_labelled} with at least one label. "
             f"Model {meta[tags[0]]['vision_model']}. Raw VLM outputs replayed through the current pipeline.", "",
             "| metric | " + " | ".join(f"{t} ({desc[t]})" for t in tags) + " |",
             "|---|" + "---|" * len(tags)]
    for key, name in ROWS:
        lines.append(f"| {name} | " + " | ".join(scores[t][key] for t in tags) + " |")
    lines += ["", "Caveat: prompt, site file and fixture inventory were developed on this same clip; there is no "
                  "held-out set. The v2 prompt was frozen before labelling."]
    table = "\n".join(lines)
    (ROOT / "data" / "eval" / "results_real_latest.md").write_text(table + "\n")

    with open(ROOT / "data" / "eval" / "results_real_frames.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "field", "label"] + tags)
        for n in sorted(labels):
            for field in FIELDS:
                w.writerow([n, field, norm_label(field, labels[n].get(field, "")) or ""]
                           + [results[t]["preds"][n][field] or "" for t in tags])
    print(table)
    if a.snapshot:
        snapshot(a.snapshot, table, tags, results, labels)


def wrong_frames(tags, results, labels) -> str:
    out = []
    for t in tags:
        out.append(f"== {t}")
        for field in FIELDS:
            preds = results[t]["preds"]
            if all(preds[n][field] is None for n in preds):
                out.append(f"  {field}: n/a")
                continue
            wrong = [f"{n}: {g} vs {preds[n][field]}" for n in sorted(labels)
                     if (g := norm_label(field, labels[n].get(field, ""))) and preds[n][field] != g]
            out.append(f"  {field}: {'; '.join(wrong) or 'all correct'}")
    return "\n".join(out)


def snapshot(name: str, table: str, tags, results, labels) -> None:
    import shutil
    d = ROOT / "data" / "eval" / name
    if d.exists():
        sys.exit(f"{d.relative_to(ROOT)} already exists; snapshots are write-once.")
    d.mkdir(parents=True)
    (d / "results_real.md").write_text(table + "\n")
    shutil.copy(ROOT / "data" / "eval" / "results_real_frames.csv", d / "results_real_frames.csv")
    shutil.copy(ROOT / "data" / "eval" / "labels.csv", d / "labels_used.csv")
    (d / "wrong_frames.txt").write_text(wrong_frames(tags, results, labels) + "\n")
    (d / "logs.txt").write_text("\n\n".join(f"===== {t}\n" + "\n".join(results[t]["log"]) for t in tags) + "\n")
    print(f"snapshot -> {d.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
