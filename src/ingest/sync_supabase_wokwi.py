"""Sync node Wokwi + Supabase existing -> schema kapuas readings.

Source actual teman:
  public.simulated_telemetry
    id bigint, msg_id uuid, node_id text, water_level_cm double precision,
    battery_pct, recorded_at timestamptz, received_at timestamptz,
    data_label='SIMULASI', geom POINT 4326, ...
  public.simulated_alert_results (pelengkap riwayat)
    telemetry_id bigint, alert_status text, water_level_cm double precision,
    battery_pct, source_recorded_at timestamptz, source_received_at timestamptz, ...

Target kami:
  kapuas.readings
    msg_id, station_id, ts_utc, seq, water_level_m, discharge_m3s,
    battery_pct, rssi_dbm, source, received_at

Conversion: water_level_cm / 100.0 -> water_level_m.
Mapping default POS-SINTANG-01 -> STA-KPS-02 (Sintang).
Idempotent msg_id = 'wokwi-' + source msg_id.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from src.db import db  # noqa: E402

NODE_ID = os.getenv("WOKWI_NODE_ID", "POS-SINTANG-01")
STATION_ID = os.getenv("WOKWI_STATION_ID", "STA-KPS-02")
SOURCE_TABLE = os.getenv("WOKWI_SOURCE_TABLE", "public.simulated_telemetry")
ALERT_TABLE = os.getenv("WOKWI_ALERT_TABLE", "public.simulated_alert_results")
LIMIT = max(1, min(int(os.getenv("WOKWI_SYNC_LIMIT", "500")), 5000))

COLUMNS = [
    "msg_id", "station_id", "ts_utc", "seq", "water_level_m",
    "discharge_m3s", "battery_pct", "rssi_dbm", "source", "received_at",
]


def _number(v: Any, name: str) -> float:
    if v is None:
        raise ValueError(f"{name} kosong")
    x = float(v)
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError(f"{name} bukan angka")
    return x


def fetch_source(limit: int = LIMIT) -> list[dict]:
    con = psycopg.connect(db.database_url(), connect_timeout=15, autocommit=True)
    try:
        con.execute("SET timezone = 'UTC'")
        rows = con.execute(
            f"""SELECT id, msg_id::text, node_id, water_level_cm, battery_pct,
                       recorded_at, received_at, data_label
                FROM {SOURCE_TABLE}
                WHERE node_id = %s
                ORDER BY recorded_at DESC
                LIMIT %s""",
            (NODE_ID, limit),
        ).fetchall()
    finally:
        con.close()
    out = []
    for row in reversed(rows):
        out.append(
            {
                "id": row[0],
                "msg_id": row[1],
                "node_id": row[2],
                "water_level_cm": row[3],
                "battery_pct": row[4],
                "recorded_at": row[5],
                "received_at": row[6],
                "data_label": row[7],
            }
        )
    return out


def normalize(rows: list[dict]) -> tuple[list[list], list[str]]:
    readings: list[list] = []
    skipped: list[str] = []
    for r in rows:
        try:
            source_msg_id = str(r.get("msg_id") or "").strip()
            if not source_msg_id:
                skipped.append(f"id={r.get('id')} msg_id kosong")
                continue
            water_cm = _number(r.get("water_level_cm"), "water_level_cm")
            ts_utc = r.get("recorded_at")
            if ts_utc is None:
                skipped.append(f"id={r.get('id')} recorded_at kosong")
                continue
            if isinstance(ts_utc, str):
                ts_utc = datetime.fromisoformat(ts_utc.replace("Z", "+00:00"))
            if ts_utc.tzinfo is None:
                ts_utc = ts_utc.replace(tzinfo=timezone.utc)
            received_at = r.get("received_at") or ts_utc
            if isinstance(received_at, str):
                received_at = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
            if received_at.tzinfo is None:
                received_at = received_at.replace(tzinfo=timezone.utc)
            battery = r.get("battery_pct")
            battery = None if battery is None else _number(battery, "battery_pct")
            readings.append(
                [
                    f"wokwi-{source_msg_id}",
                    STATION_ID,
                    ts_utc.astimezone(timezone.utc),
                    int(r.get("id") or 0) or None,
                    round(water_cm / 100.0, 4),
                    None,   # discharge_m3s tidak disediakan Wokwi
                    battery,
                    None,   # rssi_dbm tidak disediakan
                    "SIMULASI (Wokwi)",
                    received_at.astimezone(timezone.utc),
                ]
            )
        except Exception as e:  # noqa: BLE001
            skipped.append(f"id={r.get('id')} {type(e).__name__}: {e}")
    return readings, skipped


def fetch_alert_results(limit: int = LIMIT) -> list[dict]:
    """Riwayat telemetri Wokwi yang sudah dievaluasi (tabel public teman).

    Dipakai sebagai pelengkap saat public.simulated_telemetry kosong, supaya
    data sensor simulasi tetap sampai ke dashboard.
    """
    con = psycopg.connect(db.database_url(), connect_timeout=15, autocommit=True)
    try:
        con.execute("SET timezone = 'UTC'")
        rows = con.execute(
            f"""SELECT telemetry_id, alert_status, local_alarm_triggered,
                       water_level_cm, battery_pct, data_label,
                       source_recorded_at, source_received_at
                FROM {ALERT_TABLE}
                ORDER BY telemetry_id
                LIMIT %s""",
            (limit,),
        ).fetchall()
    finally:
        con.close()
    return [
        {
            "telemetry_id": r[0], "alert_status": r[1], "local_alarm": r[2],
            "water_level_cm": r[3], "battery_pct": r[4], "data_label": r[5],
            "recorded_at": r[6], "received_at": r[7],
        }
        for r in rows
    ]


def normalize_alert_results(rows: list[dict]) -> tuple[list[list], list[str]]:
    """public.simulated_alert_results -> kapuas.readings (idempoten)."""
    readings: list[list] = []
    skipped: list[str] = []
    for r in rows:
        try:
            tid = int(r.get("telemetry_id") or 0)
            if not tid:
                skipped.append("telemetry_id kosong")
                continue
            water_cm = _number(r.get("water_level_cm"), "water_level_cm")
            ts_utc = r.get("recorded_at")
            if ts_utc is None:
                skipped.append(f"telemetry_id={tid} recorded_at kosong")
                continue
            if isinstance(ts_utc, str):
                ts_utc = datetime.fromisoformat(ts_utc.replace("Z", "+00:00"))
            if ts_utc.tzinfo is None:
                ts_utc = ts_utc.replace(tzinfo=timezone.utc)
            received_at = r.get("received_at") or ts_utc
            if isinstance(received_at, str):
                received_at = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
            if received_at.tzinfo is None:
                received_at = received_at.replace(tzinfo=timezone.utc)
            battery = r.get("battery_pct")
            battery = None if battery is None else _number(battery, "battery_pct")
            readings.append([
                f"wokwi-alert-{tid}", STATION_ID, ts_utc.astimezone(timezone.utc),
                tid, round(water_cm / 100.0, 4), None, battery, None,
                "SIMULASI (Wokwi)", received_at.astimezone(timezone.utc),
            ])
        except Exception as e:  # noqa: BLE001
            skipped.append(f"telemetry_id={r.get('telemetry_id')} {type(e).__name__}: {e}")
    return readings, skipped


def register_source(con=None) -> None:
    own = con is None
    if own:
        con = db.connect()
    try:
        con.execute(
            """INSERT INTO source_status
               (source,status,last_success_utc,last_error,latency_ms,records,attribution,url)
               VALUES ('Wokwi -> Supabase (SIMULASI)','ok',?,?,NULL,NULL,
                       'SIMULASI - Wokwi + Supabase tim; sensor buatan; bukan sistem resmi',
                       'Supabase read-only public.simulated_telemetry + public.simulated_alert_results')
               ON CONFLICT (source) DO UPDATE SET
                   status='ok', last_success_utc=excluded.last_success_utc, last_error=NULL""",
            [datetime.now(timezone.utc), None],
        )
    finally:
        if own:
            con.close()


def sync_once(limit: int = LIMIT) -> dict:
    source_rows = fetch_source(limit)
    readings, skipped = normalize(source_rows)
    # Pelengkap: riwayat telemetri Wokwi yang sudah dievaluasi (public teman).
    alert_rows = fetch_alert_results(limit)
    alert_readings, alert_skipped = normalize_alert_results(alert_rows)
    seen = {r[0] for r in readings}
    if alert_readings:
        known = set(
            db.query_df("SELECT msg_id FROM readings WHERE msg_id LIKE 'wokwi-alert-%'")["msg_id"]
        )
    else:
        known = set()
    extra = [r for r in alert_readings if r[0] not in seen and r[0] not in known]
    readings.extend(extra)
    skipped.extend(alert_skipped)
    inserted = db.insert_ignore("readings", COLUMNS, readings, key="msg_id") if readings else 0
    con = db.connect()
    try:
        register_source(con)
    finally:
        con.close()
    return {
        "source_table": SOURCE_TABLE,
        "alert_table": ALERT_TABLE,
        "node_id": NODE_ID,
        "station_id": STATION_ID,
        "scanned": len(source_rows),
        "scanned_alert_results": len(alert_rows),
        "from_alert_results": len(extra),
        "normalized": len(readings),
        "inserted_new": inserted,
        "already_present": max(0, len(readings) - inserted),
        "skipped": skipped[:20],
        "sim_label": "SIMULASI",
    }


def periodic_wokwi_sync(stop, interval_s: float = 5.0) -> None:
    while not stop.wait(max(1.0, interval_s)):
        try:
            result = sync_once()
            if result["inserted_new"]:
                print(f"[wokwi-supabase] inserted_new={result['inserted_new']}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[wokwi-supabase] ERROR {type(e).__name__}: {e}", flush=True)


def main() -> None:
    result = sync_once(max(LIMIT, 1000))
    print(result)
    db.close_pool()


if __name__ == "__main__":
    main()
