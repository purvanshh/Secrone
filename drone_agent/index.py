"""Frame-by-frame index in SQLite (+ FTS5 full-text search over captions).

Why SQLite: zero-ops, ships inside the container, and the query surface (time ranges, object
filters, entity joins) is exactly SQL. The same schema maps 1:1 to Postgres/TimescaleDB when
it has to hold 24/7 multi-drone data (see report: scaling).

Tables: runs, frames, detections, entities, alerts, logs, frames_fts.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from . import config
from .schema import Alert, FrameEvent, LogEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, name TEXT, source TEXT, description TEXT,
  created_at TEXT, summary TEXT, summary_source TEXT, stats TEXT
);
CREATE TABLE IF NOT EXISTS frames (
  run_id TEXT, frame_id INTEGER, ts TEXT, zone TEXT, lat REAL, lon REAL, alt_m REAL,
  battery_pct REAL, wind_mps REAL, gps_ok INTEGER, mode TEXT, caption TEXT, image_path TEXT,
  n_detections INTEGER, PRIMARY KEY (run_id, frame_id)
);
CREATE INDEX IF NOT EXISTS ix_frames_ts ON frames(run_id, ts);
CREATE TABLE IF NOT EXISTS detections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, frame_id INTEGER, ts TEXT, zone TEXT,
  entity_id TEXT, obj_type TEXT, subtype TEXT, color TEXT, make TEXT, model TEXT,
  action TEXT, carrying TEXT, count INTEGER, confidence REAL, label TEXT, location_in_frame TEXT
);
CREATE INDEX IF NOT EXISTS ix_det_obj ON detections(run_id, obj_type, ts);
CREATE INDEX IF NOT EXISTS ix_det_ent ON detections(run_id, entity_id);
CREATE TABLE IF NOT EXISTS entities (
  run_id TEXT, entity_id TEXT, obj_type TEXT, label TEXT, first_seen TEXT, last_seen TEXT,
  sightings INTEGER, visit_count INTEGER, data TEXT, PRIMARY KEY (run_id, entity_id)
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, frame_id INTEGER, rule_id TEXT,
  category TEXT, severity TEXT, zone TEXT, entity_id TEXT, message TEXT,
  recommendation TEXT, recommendation_source TEXT, evidence TEXT
);
CREATE INDEX IF NOT EXISTS ix_alerts ON alerts(run_id, ts);
CREATE TABLE IF NOT EXISTS logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, frame_id INTEGER,
  entity_id TEXT, kind TEXT, message TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(run_id UNINDEXED, frame_id UNINDEXED, caption, labels);
"""

MIGRATIONS = [("detections", "location_in_frame"), ("detections", "scene_location"),
              ("frames", "camera_mode"), ("frames", "scene"), ("frames", "source"),
              ("frames", "synthetic_note")]

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


class Index:
    def __init__(self, path: Path | str = config.DB_PATH):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False) if self.path == ":memory:" else None
        self.conn.executescript(SCHEMA)
        for table, col in MIGRATIONS:  # add columns to DBs created before they existed
            try:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
            except sqlite3.OperationalError:
                pass  # column already present

    @property
    def conn(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, check_same_thread=False)
            c.row_factory = sqlite3.Row
            self._local.conn = c
        return c

    def _rows(self, sql: str, args=()) -> list[dict]:
        cur = self.conn.execute(sql, args)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ------------------------------------------------------------------ writes
    def reset_run(self, run_id: str) -> None:
        for t in ("runs", "frames", "detections", "entities", "alerts", "logs", "frames_fts"):
            self.conn.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))
        self.conn.commit()

    def add_run(self, run_id: str, name: str, source: str, description: str = "") -> None:
        self.conn.execute("INSERT OR REPLACE INTO runs(run_id,name,source,description,created_at) VALUES (?,?,?,?,?)",
                          (run_id, name, source, description, datetime.now().isoformat(timespec="seconds")))
        self.conn.commit()

    def set_run_summary(self, run_id: str, summary: str, source: str, stats: dict) -> None:
        self.conn.execute("UPDATE runs SET summary=?, summary_source=?, stats=? WHERE run_id=?",
                          (summary, source, json.dumps(stats), run_id))
        self.conn.commit()

    def add_frame(self, run_id: str, f: FrameEvent) -> None:
        t = f.telemetry
        self.conn.execute(
            "INSERT OR REPLACE INTO frames(run_id,frame_id,ts,zone,lat,lon,alt_m,battery_pct,wind_mps,gps_ok,mode,"
            "caption,image_path,n_detections,camera_mode,scene,source,synthetic_note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, f.frame_id, f.ts.isoformat(), t.zone, t.lat, t.lon, t.alt_m, t.battery_pct,
             t.wind_mps, int(t.gps_ok), t.mode, f.caption, f.image_path, len(f.detections), t.camera_mode,
             f.scene.model_dump_json() if f.scene else None, f.source, f.synthetic_note))
        for d in f.detections:
            self.conn.execute(
                "INSERT INTO detections(run_id,frame_id,ts,zone,entity_id,obj_type,subtype,color,make,model,"
                "action,carrying,count,confidence,label,location_in_frame,scene_location) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, f.frame_id, f.ts.isoformat(), d.zone or t.zone, d.entity_id, d.obj_type, d.subtype, d.color,
                 d.make, d.model, d.action, d.carrying, d.count, d.confidence, d.label(), d.location_in_frame,
                 d.scene_location))
        labels = " ".join(f"{d.label()} {d.obj_type} {d.subtype or ''} {d.action or ''} {d.carrying or ''}"
                          for d in f.detections)
        self.conn.execute("INSERT INTO frames_fts(run_id,frame_id,caption,labels) VALUES (?,?,?,?)",
                          (run_id, f.frame_id, f.caption, labels))

    def add_alert(self, run_id: str, a: Alert, rec_source: str) -> None:
        self.conn.execute(
            "INSERT INTO alerts(run_id,ts,frame_id,rule_id,category,severity,zone,entity_id,message,"
            "recommendation,recommendation_source,evidence) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, a.ts.isoformat(), a.frame_id, a.rule_id, a.category, a.severity, a.zone, a.entity_id,
             a.message, a.recommendation, rec_source, json.dumps(a.evidence, default=str)))

    def add_log(self, run_id: str, e: LogEvent) -> None:
        self.conn.execute("INSERT INTO logs(run_id,ts,frame_id,entity_id,kind,message) VALUES (?,?,?,?,?,?)",
                          (run_id, e.ts.isoformat(), e.frame_id, e.entity_id, e.kind, e.message))

    def upsert_entities(self, run_id: str, entities: list[dict]) -> None:
        for e in entities:
            self.conn.execute("INSERT OR REPLACE INTO entities VALUES (?,?,?,?,?,?,?,?,?)",
                              (run_id, e["entity_id"], e["obj_type"], e["label"], e["first_seen"],
                               e["last_seen"], e["sightings"], e["visit_count"], json.dumps(e)))

    def commit(self) -> None:
        self.conn.commit()

    # ------------------------------------------------------------------ reads
    def runs(self) -> list[dict]:
        # dashboard tab order: the real-video run (default tab), the full day, replays, sims, custom; then build order
        rows = self._rows("SELECT * FROM runs ORDER BY CASE WHEN run_id = 'video' THEN 0 WHEN source = 'mixed' THEN 1 "
                          "WHEN source = 'video' THEN 2 WHEN source = 'sim' THEN 3 ELSE 4 END, rowid")
        for r in rows:
            r["stats"] = json.loads(r["stats"]) if r.get("stats") else {}
        return rows

    def run(self, run_id: str) -> dict | None:
        rows = [r for r in self.runs() if r["run_id"] == run_id]
        return rows[0] if rows else None

    def frames(self, run_id: str, start: str | None = None, end: str | None = None,
               zone: str | None = None, limit: int = 500) -> list[dict]:
        sql, args = "SELECT * FROM frames WHERE run_id=?", [run_id]
        if start:
            sql += " AND ts >= ?"; args.append(_norm_time(run_id, start, self))
        if end:
            sql += " AND ts <= ?"; args.append(_norm_time(run_id, end, self, end=True))
        if zone:
            sql += " AND zone = ?"; args.append(zone)
        sql += " ORDER BY ts, frame_id LIMIT ?"; args.append(limit)
        frames = self._rows(sql, args)
        if frames:
            ids = [f["frame_id"] for f in frames]
            dets = self._rows(f"SELECT * FROM detections WHERE run_id=? AND frame_id IN ({','.join('?' * len(ids))})",
                              [run_id, *ids])
            fixture_ids = {e["entity_id"] for e in self.entities(run_id) if e.get("fixture")}
            by = {}
            for d in dets:
                d["fixture"] = d["entity_id"] in fixture_ids   # display tag: background scenery, not a visitor
                by.setdefault(d["frame_id"], []).append(d)
            for f in frames:
                f["detections"] = by.get(f["frame_id"], [])
        return frames

    def detections(self, run_id: str, obj_type: str | None = None, color: str | None = None,
                   make: str | None = None, subtype: str | None = None, entity_id: str | None = None,
                   start: str | None = None, end: str | None = None, limit: int = 500) -> list[dict]:
        sql, args = "SELECT * FROM detections WHERE run_id=?", [run_id]
        for col, val in (("obj_type", obj_type), ("color", color), ("make", make), ("entity_id", entity_id)):
            if val:
                sql += f" AND lower({col}) = lower(?)"; args.append(val)
        if subtype:
            sql += " AND (lower(subtype) = lower(?) OR lower(label) LIKE ?)"; args += [subtype, f"%{subtype.lower()}%"]
        if start:
            sql += " AND ts >= ?"; args.append(_norm_time(run_id, start, self))
        if end:
            sql += " AND ts <= ?"; args.append(_norm_time(run_id, end, self, end=True))
        sql += " ORDER BY ts LIMIT ?"; args.append(limit)
        return self._rows(sql, args)

    def entities(self, run_id: str, obj_type: str | None = None) -> list[dict]:
        sql, args = "SELECT data FROM entities WHERE run_id=?", [run_id]
        if obj_type:
            sql += " AND obj_type=?"; args.append(obj_type)
        sql += " ORDER BY first_seen"
        return [json.loads(r["data"]) for r in self._rows(sql, args)]

    def entity(self, run_id: str, entity_id: str) -> dict | None:
        rows = self._rows("SELECT data FROM entities WHERE run_id=? AND entity_id=?", (run_id, entity_id))
        return json.loads(rows[0]["data"]) if rows else None

    def alerts(self, run_id: str, severity: str | None = None, category: str | None = None,
               rule_id: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM alerts WHERE run_id=?", [run_id]
        for col, val in (("severity", severity), ("category", category), ("rule_id", rule_id)):
            if val:
                sql += f" AND {col}=?"; args.append(val)
        sql += " ORDER BY ts, id"
        rows = self._rows(sql, args)
        for r in rows:
            r["evidence"] = json.loads(r["evidence"] or "{}")
        return rows

    def logs(self, run_id: str, limit: int = 1000) -> list[dict]:
        return self._rows("SELECT * FROM logs WHERE run_id=? ORDER BY ts, id LIMIT ?", (run_id, limit))

    def search(self, run_id: str, query: str, limit: int = 30) -> list[dict]:
        """Full-text search over captions + detection labels (BM25 ranked)."""
        terms = [t for t in "".join(c if c.isalnum() else " " for c in query.lower()).split()
                 if t not in STOPWORDS]
        if not terms:
            return []
        expanded = []
        for t in terms:
            alts = {t, t.rstrip("s")} | SYNONYMS.get(t, set()) | SYNONYMS.get(t.rstrip("s"), set())
            expanded.append("(" + " OR ".join(f'"{a}"*' for a in sorted(alts) if a) + ")")
        q = " OR ".join(expanded)
        rows = self._rows(
            "SELECT frame_id, bm25(frames_fts) AS score FROM frames_fts WHERE frames_fts MATCH ? AND run_id=? "
            "ORDER BY score LIMIT ?", (q, run_id, limit))
        if not rows:
            return []
        frames = {f["frame_id"]: f for f in self.frames(run_id, limit=100000)}
        return [dict(frames[r["frame_id"]], score=round(-r["score"], 3)) for r in rows if r["frame_id"] in frames]


STOPWORDS = {"the", "a", "an", "any", "anyone", "is", "was", "were", "are", "there", "show", "me", "all",
             "events", "event", "with", "of", "in", "at", "on", "who", "what", "did", "do", "find", "frames"}
SYNONYMS = {
    "truck": {"pickup", "f150", "lorry"}, "car": {"sedan", "suv", "hatchback", "vehicle"},
    "vehicle": {"car", "truck", "van", "sedan", "suv"}, "person": {"man", "woman", "people", "individual"},
    "people": {"person", "man", "woman", "group"}, "bag": {"backpack", "suitcase"},
    "fence": {"perimeter", "climbing"}, "intruder": {"person", "climbing"},
}


def _norm_time(run_id: str, value: str, idx: Index, end: bool = False) -> str:
    """Accept full ISO timestamps or bare 'HH:MM' (resolved against the run's first frame date)."""
    v = value.strip()
    if len(v) <= 5 and ":" in v:
        row = idx._rows("SELECT min(ts) AS t FROM frames WHERE run_id=?", (run_id,))
        day = (row[0]["t"] or datetime.now().isoformat())[:10]
        v = f"{day}T{v.zfill(5)}:{'59' if end else '00'}"
    return v
