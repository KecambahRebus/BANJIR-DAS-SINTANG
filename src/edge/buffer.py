"""Buffer lokal offline-first (SQLite WAL) untuk satu node.

Aturan:
  - tulis ke disk SEBELUM publish (write-ahead)
  - alarm tidak pernah dibuang saat buffer penuh
  - hapus dari outbox hanya setelah ACK (QoS 1)
  - id unik (msg_id) untuk idempotensi penerima
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import settings as S

EDGE_DIR = S.DATA_PROCESSED / "edge"
EDGE_DIR.mkdir(parents=True, exist_ok=True)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now_utc()).isoformat(timespec="milliseconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    msg_id TEXT PRIMARY KEY,
    station_id TEXT, seq INTEGER, ts_utc TEXT,
    sim_minute INTEGER, water_level_m REAL, discharge_m3s REAL,
    battery_pct REAL, rssi_dbm REAL, payload TEXT,
    sent INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS outbox (
    msg_id TEXT PRIMARY KEY,
    station_id TEXT, kind TEXT, priority INTEGER,
    ts_utc TEXT, payload TEXT, attempts INTEGER DEFAULT 0, created_at TEXT,
    last_attempt_utc TEXT
);
CREATE TABLE IF NOT EXISTS alarms (
    alert_id TEXT PRIMARY KEY,
    station_id TEXT, level TEXT, ts_utc TEXT,
    payload TEXT, sent INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS node_state (
    station_id TEXT PRIMARY KEY,
    seq INTEGER DEFAULT 0,
    battery_pct REAL DEFAULT 92.0,
    last_level TEXT DEFAULT 'NORMAL',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS event_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT, station_id TEXT, event TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_outbox_order ON outbox(priority, ts_utc);
CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts_utc);
"""


class EdgeBuffer:
    def __init__(self, station_id: str, path: Path | None = None,
                 max_rows: int | None = None):
        self.station_id = station_id
        self.path = path or (EDGE_DIR / f"edge_{station_id}.db")
        self.max_rows = max_rows or int(S.BUFFER_ALLOC_MB * 1_000_000 / S.SENSOR_MESSAGE_BYTES)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30,
                                   isolation_level=None)
        self.con.row_factory = sqlite3.Row
        with self.lock:
            self.con.execute("PRAGMA journal_mode=WAL")
            self.con.execute("PRAGMA synchronous=FULL")
            self.con.execute("PRAGMA busy_timeout=5000")
            self.con.executescript(SCHEMA)
            # migrasi ringan untuk buffer yang dibuat sebelum kolom ACK ada
            cols = {r[1] for r in self.con.execute("PRAGMA table_info(outbox)").fetchall()}
            if "last_attempt_utc" not in cols:
                self.con.execute("ALTER TABLE outbox ADD COLUMN last_attempt_utc TEXT")
            self.con.execute(
                "INSERT OR IGNORE INTO node_state(station_id,seq,battery_pct,last_level,updated_at) VALUES (?,0,92.0,'NORMAL',?)",
                [station_id, iso()])
            self.con.commit()

    # ---------------------------------------------------------------- state
    def state(self) -> dict:
        with self.lock:
            r = self.con.execute("SELECT * FROM node_state WHERE station_id=?", [self.station_id]).fetchone()
            return dict(r) if r else {}

    def set_state(self, **kw) -> None:
        if not kw:
            return
        cols = ", ".join(f"{k}=?" for k in kw)
        with self.lock:
            self.con.execute(f"UPDATE node_state SET {cols}, updated_at=? WHERE station_id=?",
                             [*kw.values(), iso(), self.station_id])
            self.con.commit()

    # ---------------------------------------------------------------- write
    def enqueue_reading(self, payload: dict, priority: int = 1) -> str:
        msg_id = payload["msg_id"]
        p = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self.lock:
            self.con.execute("BEGIN IMMEDIATE")
            self.con.execute(
                """INSERT OR IGNORE INTO readings
                   (msg_id,station_id,seq,ts_utc,sim_minute,water_level_m,discharge_m3s,
                    battery_pct,rssi_dbm,payload,sent,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,0,?)""",
                [msg_id, payload["station_id"], payload.get("seq"), payload["ts_utc"],
                 payload.get("sim_minute"), payload.get("water_level_m"),
                 payload.get("discharge_m3s"), payload.get("battery_pct"),
                 payload.get("rssi_dbm"), p, iso()])
            self.con.execute(
                """INSERT OR IGNORE INTO outbox
                   (msg_id,station_id,kind,priority,ts_utc,payload,attempts,created_at)
                   VALUES (?,?,?,?,?,?,0,?)""",
                [msg_id, payload["station_id"], "telemetry", priority,
                 payload["ts_utc"], p, iso()])
            self.con.commit()
        return msg_id

    def enqueue_alarm(self, payload: dict) -> str:
        alert_id = payload["alert_id"]
        p = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self.lock:
            self.con.execute("BEGIN IMMEDIATE")
            self.con.execute(
                "INSERT OR IGNORE INTO alarms(alert_id,station_id,level,ts_utc,payload,sent) VALUES (?,?,?,?,?,0)",
                [alert_id, payload["station_id"], payload["level"], payload["ts_utc"], p])
            self.con.execute(
                """INSERT OR IGNORE INTO outbox
                   (msg_id,station_id,kind,priority,ts_utc,payload,attempts,created_at)
                   VALUES (?,?,?,0,?,?,0,?)""",
                [alert_id, payload["station_id"], "alarm", payload["ts_utc"], p, iso()])
            self.con.commit()
        return alert_id

    # ---------------------------------------------------------------- queue
    def drain_batch(self, limit: int = 20, retry_after_s: int = 5) -> list[dict]:
        """Alarm dulu, lalu telemetri terbaru, lalu riwayat.

        Hanya ambil pesan yang belum dicoba dalam `retry_after_s` detik agar
        pesan yang sedang menunggu ACK tidak dibanjiri duplikat.
        """
        cutoff = iso(now_utc() - timedelta(minutes=5))
        retry_cutoff = iso(now_utc() - timedelta(seconds=retry_after_s))
        with self.lock:
            self.con.execute(
                "UPDATE outbox SET priority=2 WHERE kind='telemetry' AND priority=1 AND ts_utc < ?",
                [cutoff])
            rows = self.con.execute(
                """SELECT * FROM outbox
                   WHERE last_attempt_utc IS NULL OR last_attempt_utc < ?
                   ORDER BY priority ASC,
                            CASE WHEN priority=1 THEN ts_utc END DESC,
                            ts_utc ASC
                   LIMIT ?""", [retry_cutoff, limit]).fetchall()
            self.con.commit()
        return [dict(r) for r in rows]

    def mark_sent(self, msg_id: str) -> None:
        with self.lock:
            self.con.execute("BEGIN IMMEDIATE")
            self.con.execute("DELETE FROM outbox WHERE msg_id=?", [msg_id])
            self.con.execute("UPDATE readings SET sent=1 WHERE msg_id=?", [msg_id])
            self.con.execute("UPDATE alarms SET sent=1 WHERE alert_id=?", [msg_id])
            self.con.commit()

    def note_attempt(self, msg_id: str) -> None:
        with self.lock:
            self.con.execute(
                "UPDATE outbox SET attempts=attempts+1, last_attempt_utc=? WHERE msg_id=?",
                [iso(), msg_id])
            self.con.commit()

    # ---------------------------------------------------------------- limit
    def enforce_limit(self) -> int:
        """Buang telemetri tertua lebih dulu; alarm yang belum terkirim tidak disentuh."""
        dropped = 0
        with self.lock:
            n = self.con.execute("SELECT count(*) FROM outbox").fetchone()[0]
            if n <= self.max_rows:
                return 0
            overflow = n - self.max_rows
            rows = self.con.execute(
                """SELECT msg_id FROM outbox
                   WHERE kind='telemetry' ORDER BY ts_utc ASC LIMIT ?""", [overflow]).fetchall()
            ids = [r[0] for r in rows]
            if ids:
                q = ",".join("?" * len(ids))
                self.con.execute(f"DELETE FROM outbox WHERE msg_id IN ({q})", ids)
                self.con.execute(f"DELETE FROM readings WHERE msg_id IN ({q}) AND sent=0", ids)
                dropped = len(ids)
                self.log("BUFFER_FULL_DROP", f"{dropped} telemetri tertua dibuang; alarm dipertahankan")
                self.con.commit()
        return dropped

    # ---------------------------------------------------------------- misc
    def log(self, event: str, detail: str = "") -> None:
        with self.lock:
            self.con.execute("INSERT INTO event_log(ts_utc,station_id,event,detail) VALUES (?,?,?,?)",
                             [iso(), self.station_id, event, detail])
            self.con.commit()

    def stats(self) -> dict:
        with self.lock:
            def one(sql, args=()):
                return self.con.execute(sql, args).fetchone()[0]
            outbox = one("SELECT count(*) FROM outbox")
            alarms_q = one("SELECT count(*) FROM outbox WHERE kind='alarm'")
            return {
                "station_id": self.station_id,
                "path": str(self.path),
                "db_bytes": self.path.stat().st_size if self.path.exists() else 0,
                "readings": one("SELECT count(*) FROM readings"),
                "readings_sent": one("SELECT count(*) FROM readings WHERE sent=1"),
                "outbox": outbox,
                "outbox_alarms": alarms_q,
                "outbox_telemetry": outbox - alarms_q,
                "alarms_total": one("SELECT count(*) FROM alarms"),
                "alarms_sent": one("SELECT count(*) FROM alarms WHERE sent=1"),
                "unsent_alarms": one("SELECT count(*) FROM alarms WHERE sent=0"),
                "oldest_outbox_utc": one("SELECT min(ts_utc) FROM outbox") if outbox else None,
                "last_reading_utc": one("SELECT max(ts_utc) FROM readings"),
                "max_rows": self.max_rows,
                "level": self.state().get("last_level"),
                "seq": self.state().get("seq"),
                "battery_pct": self.state().get("battery_pct"),
            }

    def recent_events(self, limit: int = 30) -> list[dict]:
        with self.lock:
            rows = self.con.execute(
                "SELECT * FROM event_log ORDER BY id DESC LIMIT ?", [limit]).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self.lock:
            self.con.close()


def aggregate_stats() -> dict:
    files = sorted(EDGE_DIR.glob("edge_*.db"))
    nodes = []
    for f in files:
        sid = f.stem.replace("edge_", "")
        try:
            b = EdgeBuffer(sid, path=f)
            nodes.append(b.stats())
            b.close()
        except Exception as e:  # noqa: BLE001
            nodes.append({"station_id": sid, "error": str(e)[:120]})
    return {
        "nodes": nodes,
        "total_outbox": sum(n.get("outbox", 0) for n in nodes),
        "total_unsent_alarms": sum(n.get("unsent_alarms", 0) for n in nodes),
        "total_readings": sum(n.get("readings", 0) for n in nodes),
        "max_outbox_age_s": max([0.0] + [
            (now_utc() - datetime.fromisoformat(n["oldest_outbox_utc"])).total_seconds()
            for n in nodes if n.get("oldest_outbox_utc")
        ]),
    }
