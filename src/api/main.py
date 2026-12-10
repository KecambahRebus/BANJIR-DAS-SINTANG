"""API Command Center (FastAPI) + gateway MQTT tertanam.

Menjalankan: python -m src.api.main
Dashboard:   http://127.0.0.1:8090/   (port dari API_PORT, default 8090)
"""
from __future__ import annotations

import math
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.errors import UndefinedTable

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.db import db, queries  # noqa: E402
from src.edge.broker import Broker  # noqa: E402
from src.edge.buffer import aggregate_stats  # noqa: E402
from src.edge.gateway import start_gateway_thread  # noqa: E402

WIB = timezone(timedelta(hours=7))
RANK = {"NORMAL": 0, "ALARM": 1, "WASPADA": 1, "SIAGA": 2, "AWAS": 3}
LEVEL_ORDER = {"AWAS": 0, "SIAGA": 1, "WASPADA": 2, "NORMAL": 3}
GLOFAS_SOURCE_API = "Open-Meteo Flood (GloFAS)"
GLOFAS_LOCATION_BY_STATION = {
    "STA-KPS-01": "Kapuas Kanan Hulu",
    "STA-KPS-02": "Sungai Kapuas - Sintang",
    "STA-KPS-03": "Tanjung Perada",
    "STA-KPS-04": "Nanga Sepauk",
}
IT_BANJIR_GLOFAS_STATION = "STA-KPS-02"
WOKWI_NODE_ID = os.getenv("WOKWI_NODE_ID", "POS-SINTANG-01")
WOKWI_DISCHARGE_THRESHOLDS = {
    "waspada": 1700.0,
    "siaga": 2765.0,
    "awas": 3200.0,
}
INSTRUCTIONS = {
    "WASPADA": "Pantau muka air tiap 15 menit. Periksa jalur evakuasi dan stok logistik posko.",
    "SIAGA": "Aktifkan posko siaga. Siapkan evakuasi desa bantaran dan cek kelompok rentan.",
    "AWAS": "Evakuasi segera desa bantaran. Buka posko pengungsian. Hentikan aktivitas sungai.",
}

STATE = {"gateway": None, "broker": Broker(), "last_refresh": None}


# --------------------------------------------------------------------------- util
def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if math.isnan(float(o)) else float(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if o is None:
        return None
    try:
        if pd.isna(o):
            return None
    except Exception:  # noqa: BLE001
        pass
    return o


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(s) -> datetime | None:
    if s is None:
        return None
    try:
        dt = pd.Timestamp(s)
        return dt.to_pydatetime() if dt.tzinfo else dt.tz_localize("UTC").to_pydatetime()
    except Exception:  # noqa: BLE001
        return None


def meta() -> dict:
    try:
        df = db.query_df("SELECT key, value FROM app_meta")
        return dict(zip(df["key"], df["value"]))
    except Exception:  # noqa: BLE001
        return {}


def level_from_wl(wl, row) -> str:
    if wl is None:
        return "NORMAL"
    if wl >= row["wl_awas"]:
        return "AWAS"
    if wl >= row["wl_siaga"]:
        return "SIAGA"
    if wl >= row["wl_waspada"]:
        return "WASPADA"
    return "NORMAL"


def level_from_wokwi_discharge(discharge, alarm_active: bool = False) -> str:
    if discharge is not None and not pd.isna(discharge):
        q = float(discharge)
        if q >= WOKWI_DISCHARGE_THRESHOLDS["awas"]:
            return "AWAS"
        if q >= WOKWI_DISCHARGE_THRESHOLDS["siaga"]:
            return "SIAGA"
        if q >= WOKWI_DISCHARGE_THRESHOLDS["waspada"]:
            return "WASPADA"
    return "WASPADA" if alarm_active else "NORMAL"


def reading_source_pattern(source: str) -> str:
    if source == "glofas":
        return "GloFAS%"
    if source == "node":
        return "SIMULASI (node)%"
    raise HTTPException(400, "source harus 'glofas' atau 'node'")


def it_banjir_prediction(source: str) -> dict:
    if source not in ("glofas", "node"):
        raise HTTPException(400, "source harus 'glofas' atau 'node'")
    from src.model.it_banjir import artifact, predict_latest, predict_wokwi_latest

    if source == "node":
        return predict_wokwi_latest(WOKWI_NODE_ID)
    prediction = artifact()
    if prediction is None:
        prediction = predict_latest(sync=True)
    return prediction


def is_source_stale(age_s: float | None, source: str) -> bool:
    max_age_s = 48 * 60 * 60 if source == "glofas" else 120
    return age_s is None or age_s > max_age_s


def has_fresh_node_data(received_at) -> bool:
    received = parse_ts(received_at)
    if received is None:
        return False
    age_s = (now_utc() - received).total_seconds()
    return age_s >= 0 and not is_source_stale(age_s, "node")


def refresh_forecast_alerts() -> int:
    """Create an idempotent forecast alert from the IT_Banjir prediction."""
    prediction = it_banjir_prediction("glofas")
    if not prediction.get("available", True):
        return 0
    level = str(prediction.get("tier", "NORMAL")).upper()
    if level not in ("WASPADA", "SIAGA", "AWAS"):
        return 0

    station_id = "STA-KPS-02"
    alert_id = f"FC-{station_id}-ITB-{level}-{prediction.get('as_of_date', 'latest')}"
    if db.query_one("SELECT 1 FROM alerts WHERE alert_id=?", [alert_id]):
        return 0
    station = db.query_one(
        "SELECT name, kecamatan, nearest_village FROM stations WHERE station_id=?",
        [station_id],
    )
    if not station:
        return 0
    valid_until = now_utc() + timedelta(days=S.HORIZON_DAYS)
    probability = float(prediction["probability_3d"])
    forecast_max = prediction.get("forecast_max_3d_m3s")
    forecast_text = (
        f"{float(forecast_max):.0f} m³/s"
        if forecast_max is not None else "tidak tersedia"
    )
    db.execute(
        """INSERT INTO alerts
           (alert_id,station_id,level,headline,area_desc,certainty,instruction,
            valid_from,valid_until,probability,created_at,sim_label,source)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (alert_id) DO NOTHING""",
        [alert_id, station_id, level,
         f"Prakiraan 3 hari IT_Banjir: risiko debit melewati ambang {level} di {station[0]}",
         f"{station[0]}, Kec. {station[1]}; desa terdekat {station[2] or '-'}",
         f"{prediction.get('model', 'IT_Banjir')} (P={probability:.2f}); "
         f"prakiraan debit maksimum {forecast_text}",
         INSTRUCTIONS[level], now_utc().isoformat(), valid_until.isoformat(),
         probability, now_utc().isoformat(), S.SIM_LABEL, "forecast"],
    )
    STATE["last_refresh"] = now_utc().isoformat()
    return 1


def periodic_refresh(stop: threading.Event) -> None:
    while not stop.wait(300):
        try:
            from src.model.it_banjir import sync_to_db
            sync_to_db()
            refresh_forecast_alerts()
        except Exception as e:  # noqa: BLE001
            print(f"[api] refresh alert gagal: {e}", flush=True)


# --------------------------------------------------------------------------- lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    # Broker dimiliki API agar uji gangguan bisa stop/start lewat endpoint.
    if not STATE["broker"].start():
        print("[api] PERINGATAN: broker MQTT tidak dapat dijalankan", flush=True)
    # Model tim IT_Banjir (flood_model.pkl) dijalankan pada data GloFAS di database.
    try:
        from src.model.it_banjir import sync_to_db as sync_it_banjir
        sync_it_banjir()
        print("[api] model IT_Banjir tersinkron", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[api] model IT_Banjir dilewati: {e}", flush=True)
    try:
        refresh_forecast_alerts()
    except Exception as e:  # noqa: BLE001
        print(f"[api] pembuatan alert IT_Banjir gagal: {e}", flush=True)
    STATE["gateway"] = start_gateway_thread()
    stop = threading.Event()
    t = threading.Thread(target=periodic_refresh, args=(stop,), daemon=True)
    t.start()
    # Opsional: sumber teman Wokwi -> Supabase -> kapuas.readings.
    if os.getenv("WOKWI_SUPABASE_SYNC", "").strip().lower() in ("1", "true", "yes", "on"):
        from src.ingest.sync_supabase_wokwi import periodic_wokwi_sync, sync_once
        try:
            result = sync_once()
            print(f"[wokwi-supabase] initial inserted_new={result['inserted_new']}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[wokwi-supabase] initial sync ERROR {e}", flush=True)
        wokwi_t = threading.Thread(
            target=periodic_wokwi_sync,
            args=(stop, float(os.getenv("WOKWI_SYNC_S", "5"))),
            daemon=True,
            name="wokwi-supabase-sync",
        )
        wokwi_t.start()
    print(f"[api] siap di http://{S.API_HOST}:{S.API_PORT}", flush=True)
    yield
    stop.set()
    if STATE["gateway"]:
        STATE["gateway"].stop()
    STATE["broker"].stop()
    db.close_pool()


app = FastAPI(title="SIGAP KAPUAS — Command Center (Prototipe)", lifespan=lifespan)


# --------------------------------------------------------------------------- routes
@app.get("/api/health")
def health():
    return {"ok": True, "time_utc": now_utc().isoformat(), "sim": S.SIM_LABEL}


@app.get("/api/meta")
def api_meta():
    return clean(meta())


@app.get("/api/status")
def api_status(source: str = "glofas"):
    source_pattern = reading_source_pattern(source)
    m = meta()
    stats = db.query_df("SELECT key, value FROM gateway_stats")
    gs = dict(zip(stats["key"], stats["value"])) if len(stats) else {}
    buf = aggregate_stats()

    latest = db.query_one(
        "SELECT max(received_at) FROM readings WHERE source LIKE ?", ["SIMULASI (node)%"]
    )
    last_sim = parse_ts(latest[0]) if latest else None
    if source == "node":
        latest_wokwi = db.query_one("""
            SELECT max(received_at) FROM public.simulated_telemetry
            WHERE node_id=? AND data_label='SIMULASI'
        """, [WOKWI_NODE_ID])
        last_wokwi = parse_ts(latest_wokwi[0]) if latest_wokwi else None
        last_any = last_wokwi
        last_sim = last_wokwi
    else:
        latest_selected = db.query_one("""
            SELECT max(observed_at)
            FROM public.external_api_observations
            WHERE source_api=? AND record_type='observation'
              AND forecast_horizon_days=0
        """, [GLOFAS_SOURCE_API])
        last_any = parse_ts(latest_selected[0]) if latest_selected else None
    age = (now_utc() - last_any).total_seconds() if last_any else None
    stale = is_source_stale(age, source)

    sources = db.query_df("SELECT * FROM source_status ORDER BY source").to_dict("records")
    return clean({
        "now_utc": now_utc().isoformat(),
        "now_wib": now_utc().astimezone(WIB).isoformat(),
        "sim_label": S.SIM_LABEL,
        "project": m.get("project"), "subtitle": m.get("subtitle"), "region": m.get("region"),
        "disclaimer": m.get("disclaimer"),
        "mqtt_connected": gs.get("mqtt_connected") == "true",
        "gateway": gs,
        "last_data_utc": last_any.isoformat() if last_any else None,
        "last_sim_utc": last_sim.isoformat() if last_sim else None,
        "selected_source": source,
        "data_age_s": round(age, 1) if age is not None else None,
        "stale": stale,
        "data_status": "TIDAK ADA DATA" if age is None else ("DATA TERAKHIR" if stale else "LIVE"),
        "buffer": buf,
        "sources": sources,
        "model_generated_at": m.get("model_generated_at"),
        "horizon_days": int(m.get("horizon_days", 3)),
    })


@app.get("/api/kpi")
def api_kpi(source: str = "glofas"):
    reading_source_pattern(source)
    station_response = api_stations(source)
    stations = station_response["stations"]
    prediction = station_response["prediction"]
    levels = [s["level"] for s in stations]
    if (
        prediction.get("available", True)
        and prediction.get("tier")
        and source == "glofas"
    ):
        levels.append(prediction["tier"])
    status = max(levels, key=lambda x: RANK.get(x, -1)) if levels else "TIDAK ADA DATA"
    scenario = status.lower() if status.lower() in queries.LEVELS else "normal"
    bundle = (
        queries.spatial_bundle(scenario)
        if scenario in queries.LEVELS
        else {"villages_affected": 0, "facilities_within_3km": 0, "facilities": []}
    )

    last_dt = max(
        (
            dt for dt in (
                parse_ts(s["received_at"] if source == "node" else s["ts_utc"])
                for s in stations
            ) if dt is not None
        ),
        default=None,
    )
    if source == "node":
        latest = db.query_one("""
            SELECT max(received_at) FROM public.simulated_telemetry
            WHERE node_id=? AND data_label='SIMULASI'
        """, [WOKWI_NODE_ID])
        latest_dt = parse_ts(latest[0]) if latest else None
        if latest_dt is not None:
            last_dt = latest_dt
    age = (now_utc() - last_dt).total_seconds() if last_dt else None
    stale = is_source_stale(age, source)
    probability = prediction.get("probability_3d")
    probs = (
        [float(probability)]
        if prediction.get("available", True)
        and probability is not None
        and not pd.isna(probability)
        else []
    )
    return clean({
        "status_level": status,
        "selected_source": source,
        "scenario": scenario,
        "n_stations": 1 if source == "node" else len(stations),
        "n_stations_active": len(stations),
        "n_stations_alert": sum(1 for s in stations if RANK.get(s["level"], 0) >= 1),
        "n_stations_siaga": sum(1 for s in stations if RANK.get(s["level"], 0) >= 2),
        "n_villages_affected": bundle["villages_affected"],
        "n_facilities_within_3km": bundle["facilities_within_3km"],
        "n_critical_facilities": sum(1 for f in bundle["facilities"] if f["critical"]),
        "max_probability_3d": round(max(probs), 3) if probs else None,
        "last_data_utc": last_dt.isoformat() if last_dt else None,
        "data_age_s": round(age, 1) if age is not None else None,
        "stale": stale,
        "data_status": "TIDAK ADA DATA" if age is None else ("DATA TERAKHIR" if stale else "LIVE"),
    })


@app.get("/api/stations")
def api_stations(
    source: str = "glofas",
    include_stale_wokwi: bool = False,
):
    source_pattern = reading_source_pattern(source)
    prediction = it_banjir_prediction(source)
    df = (
        db.query_df("""
            SELECT * FROM (
                SELECT s.station_id, s.name, s.short, s.kecamatan, s.nearest_village,
                       s.lat, s.lon, s.q_waspada, s.q_siaga, s.q_awas,
                       s.wl_waspada, s.wl_siaga, s.wl_awas,
                       r.ts_utc, r.received_at, r.water_level_m, r.discharge_m3s, r.battery_pct,
                       r.rssi_dbm, r.source, r.seq,
                       row_number() OVER (PARTITION BY s.station_id
                                          ORDER BY r.received_at DESC NULLS LAST,
                                                   r.ts_utc DESC NULLS LAST) AS rn
                FROM stations s LEFT JOIN readings r
                  ON r.station_id = s.station_id AND r.source LIKE ?
            ) WHERE rn = 1 ORDER BY station_id
        """, [source_pattern])
        if source == "glofas"
        else pd.DataFrame()
    )
    public_observations = {}
    if source == "glofas":
        rows = db.query_df("""
            SELECT DISTINCT ON (location_name)
                   id, location_name, observed_at, river_discharge_m3s,
                   estimated_water_level_m
            FROM public.external_api_observations
            WHERE source_api=? AND record_type='observation'
              AND forecast_horizon_days=0 AND observed_at <= now()
            ORDER BY location_name, observed_at DESC, id DESC
        """, [GLOFAS_SOURCE_API])
        public_observations = {row["location_name"]: row for row in rows.to_dict("records")}
    out = []
    for _, r in df.iterrows():
        if source == "node" and not has_fresh_node_data(r["received_at"]):
            continue
        if source == "glofas":
            observation = public_observations.get(
                GLOFAS_LOCATION_BY_STATION.get(r["station_id"])
            )
            r["ts_utc"] = observation["observed_at"] if observation else pd.NaT
            r["water_level_m"] = observation["estimated_water_level_m"] if observation else None
            r["discharge_m3s"] = observation["river_discharge_m3s"] if observation else None
            r["source"] = GLOFAS_SOURCE_API if observation else None
            r["seq"] = observation["id"] if observation else None
            r["battery_pct"] = None
            r["rssi_dbm"] = None
        has_reading = pd.notna(r["ts_utc"])
        lvl = level_from_wl(r["water_level_m"], r) if has_reading else "TIDAK ADA DATA"
        p = (
            prediction
            if source == "glofas"
            and r["station_id"] == IT_BANJIR_GLOFAS_STATION
            and prediction.get("available", True)
            else {}
        )
        model_level = p.get("tier")
        lvl_final = (
            max([lvl, model_level or "NORMAL"], key=lambda x: RANK.get(x, -1))
            if has_reading or p else "TIDAK ADA DATA"
        )
        out.append(clean({
            "station_id": r["station_id"], "name": r["name"], "short": r["short"],
            "kecamatan": r["kecamatan"], "nearest_village": r["nearest_village"],
            "lat": r["lat"], "lon": r["lon"],
            "ts_utc": r["ts_utc"], "water_level_m": r["water_level_m"],
            "received_at": r["received_at"],
            "discharge_m3s": r["discharge_m3s"], "battery_pct": r["battery_pct"],
            "rssi_dbm": r["rssi_dbm"], "source": r["source"],
            "level_sensor": lvl, "level_model": model_level,
            "level": lvl_final,
            "thresholds": {"waspada": r["wl_waspada"], "siaga": r["wl_siaga"], "awas": r["wl_awas"]},
            "q_thresholds": {"waspada": r["q_waspada"], "siaga": r["q_siaga"], "awas": r["q_awas"]},
            "model": {
                "probability_3d": p.get("probability_3d"),
                "forecast_max_3d": p.get("forecast_max_3d_m3s"),
                "reason": p.get("note"), "as_of_date": p.get("as_of_date"),
                "model_name": p.get("model"), "experimental": p.get("experimental"),
                "data_days_available": p.get("data_days_available"),
                "imputed_feature_count": p.get("imputed_feature_count"),
            },
        }))
    if source == "node":
        node_prediction = prediction if prediction.get("available", False) else {}
        nodes = db.query_df("""
            SELECT DISTINCT ON (node_id)
                   node_id, water_level_cm, discharge_m3s, rainfall_mm_per_hour,
                   battery_pct, local_alarm_triggered,
                   data_label, received_at, ST_Y(geom) AS lat, ST_X(geom) AS lon
            FROM public.simulated_telemetry
            WHERE data_label='SIMULASI' AND geom IS NOT NULL AND received_at IS NOT NULL
              AND node_id=?
              AND (? OR received_at >= now() - INTERVAL '120 seconds')
            ORDER BY node_id, received_at DESC, id DESC
        """, [WOKWI_NODE_ID, include_stale_wokwi])
        for _, node in nodes.iterrows():
            is_live = has_fresh_node_data(node["received_at"])
            if not is_live and not include_stale_wokwi:
                continue
            lat, lon = node["lat"], node["lon"]
            nearest = db.query_one("""
                SELECT v.name, s.kecamatan
                FROM villages v LEFT JOIN stations s ON s.station_id=v.station_id
                ORDER BY v.geom <-> ST_SetSRID(ST_MakePoint(?,?),4326)
                LIMIT 1
            """, [float(lon), float(lat)])
            alarm = node["local_alarm_triggered"]
            alarm_active = not pd.isna(alarm) and bool(alarm)
            discharge = node["discharge_m3s"]
            if pd.isna(discharge) and pd.isna(alarm):
                sensor_status = level = "TIDAK ADA DATA"
            else:
                sensor_status = level = level_from_wokwi_discharge(discharge, alarm_active)
            model_level = node_prediction.get("tier")
            water_cm = node["water_level_cm"]
            out.append(clean({
                "station_id": node["node_id"],
                "name": "Wokwi (simulasi)",
                "short": "Wokwi (simulasi)",
                "kecamatan": nearest[1] if nearest else None,
                "nearest_village": nearest[0] if nearest else None,
                "lat": lat, "lon": lon,
                "ts_utc": node["received_at"],
                "received_at": node["received_at"],
                "water_level_m": round(float(water_cm) / 100.0, 2) if pd.notna(water_cm) else None,
                "discharge_m3s": discharge if pd.notna(discharge) else None,
                "rainfall_mm_per_hour": (
                    node["rainfall_mm_per_hour"]
                    if pd.notna(node["rainfall_mm_per_hour"])
                    else None
                ),
                "battery_pct": node["battery_pct"],
                "rssi_dbm": None, "source": "SIMULASI (Wokwi)", "seq": None,
                "is_live": is_live,
                "level_sensor": sensor_status, "level_model": model_level,
                "level": sensor_status,
                "thresholds": {}, "q_thresholds": WOKWI_DISCHARGE_THRESHOLDS,
                "model": {
                    "probability_3d": node_prediction.get("probability_3d"),
                    "forecast_max_3d": node_prediction.get("forecast_max_3d_m3s"),
                    "reason": node_prediction.get("note"),
                    "as_of_date": node_prediction.get("as_of_date"),
                    "model_name": node_prediction.get("model"),
                    "experimental": node_prediction.get("experimental"),
                    "data_days_available": node_prediction.get("data_days_available"),
                    "imputed_feature_count": node_prediction.get("imputed_feature_count"),
                },
            }))
    out.sort(key=lambda station: station["station_id"])
    return {
        "stations": out,
        "count": len(out),
        "sim_label": S.SIM_LABEL,
        "prediction": {
            "available": prediction.get("available", True),
            "tier": prediction.get("tier"),
            "probability_3d": prediction.get("probability_3d"),
        },
    }


@app.get("/api/timeseries/{station_id}")
def api_timeseries(station_id: str, days: int = Query(30, ge=1, le=120)):
    st = db.query_df("SELECT * FROM stations WHERE station_id=?", [station_id])
    if st.empty:
        node = db.query_one("""
            SELECT 1 FROM public.simulated_telemetry
            WHERE node_id=? AND data_label='SIMULASI'
            LIMIT 1
        """, [station_id])
        if not node:
            raise HTTPException(404, "stasiun tidak ditemukan")
        series = db.query_df("""
            SELECT received_at AS ts_utc,
                   water_level_cm / 100.0 AS water_level_m,
                   discharge_m3s,
                   'SIMULASI (Wokwi)' AS source, id AS seq
            FROM public.simulated_telemetry
            WHERE node_id=? AND data_label='SIMULASI'
              AND received_at >= now() - (? * INTERVAL '1 day')
            ORDER BY received_at
        """, [station_id, days])
        if len(series) > 2500:
            step = max(1, len(series) // 2500)
            series = pd.concat([series.iloc[::step], series.iloc[[-1]]]).drop_duplicates(
                subset=["seq"], keep="last"
            )
        if series.empty:
            latest = db.query_df("""
                SELECT received_at AS ts_utc,
                       water_level_cm / 100.0 AS water_level_m,
                       discharge_m3s,
                       'SIMULASI (Wokwi)' AS source, id AS seq
                FROM public.simulated_telemetry
                WHERE node_id=? AND data_label='SIMULASI'
                ORDER BY received_at DESC, id DESC
                LIMIT 1
            """, [station_id])
            last_reading = latest.iloc[0].to_dict() if not latest.empty else None
        else:
            last_reading = series.iloc[-1].to_dict()
        return clean({
            "station_id": station_id, "name": f"Node Wokwi {station_id}",
            "metric": "discharge_m3s", "unit": "m³/s", "metric_label": "Debit air",
            "thresholds": {}, "q_thresholds": WOKWI_DISCHARGE_THRESHOLDS,
            "series": series.to_dict("records"), "last_reading": last_reading,
            "forecast": [], "sim_label": S.SIM_LABEL,
            "note": "Debit dan waktu penerimaan dibaca langsung dari public.simulated_telemetry.",
        })
    s = st.iloc[0]
    df = db.query_df(f"""
        SELECT ts_utc, water_level_m, discharge_m3s, source, seq
        FROM readings WHERE station_id=?
          AND source NOT LIKE 'GloFAS%'
          AND source <> 'SIMULASI (Wokwi)'
          AND ts_utc >= now() - INTERVAL '{days} days'
        ORDER BY ts_utc
    """, [station_id])
    # batasi titik agar browser ringan
    if len(df) > 2500:
        df = df.iloc[:: max(1, len(df) // 2500)]
    location = GLOFAS_LOCATION_BY_STATION.get(station_id)
    if location:
        glofas_series = db.query_df("""
            SELECT observed_at AS ts_utc,
                   estimated_water_level_m AS water_level_m,
                   river_discharge_m3s AS discharge_m3s,
                   'GloFAS (Supabase)' AS source, id AS seq
            FROM public.external_api_observations
            WHERE source_api=? AND location_name=? AND record_type='observation'
              AND forecast_horizon_days=0
              AND observed_at >= now() - (? * INTERVAL '1 day')
              AND observed_at <= now()
            ORDER BY observed_at
        """, [GLOFAS_SOURCE_API, location, days])
        df = pd.concat([df, glofas_series], ignore_index=True).sort_values("ts_utc")
        forecast = db.query_df("""
            SELECT observed_at::date AS date,
                   river_discharge_m3s AS discharge_max,
                   estimated_water_level_m AS water_level_m
            FROM public.external_api_observations
            WHERE source_api=? AND location_name=? AND record_type='observation'
              AND forecast_horizon_days BETWEEN 1 AND ?
              AND observed_at::date >= ?
            ORDER BY observed_at
        """, [GLOFAS_SOURCE_API, location, S.HORIZON_DAYS, now_utc().date()])
    else:
        forecast = pd.DataFrame()
    fc_rows = [
        {
            "date": str(pd.Timestamp(row["date"]).date()),
            "discharge_max": float(row["discharge_max"]) if pd.notna(row["discharge_max"]) else None,
            "water_level_m": float(row["water_level_m"]) if pd.notna(row["water_level_m"]) else None,
        }
        for _, row in forecast.iterrows()
    ]
    ordered_series = df.sort_values("ts_utc")
    last_reading = ordered_series.iloc[-1].to_dict() if not ordered_series.empty else None
    return clean({
        "station_id": station_id, "name": s["name"],
        "metric": "discharge_m3s", "unit": "m³/s", "metric_label": "Debit air",
        "thresholds": {},
        "q_thresholds": {"waspada": s["q_waspada"], "siaga": s["q_siaga"], "awas": s["q_awas"]},
        "series": df.to_dict("records"), "last_reading": last_reading,
        "forecast": fc_rows,
        "sim_label": S.SIM_LABEL,
        "note": "GloFAS dari public.external_api_observations; pembacaan node dari Supabase kapuas.readings.",
    })


@app.get("/api/alerts")
def api_alerts(limit: int = Query(30, ge=1, le=100), source: str = "glofas"):
    reading_source_pattern(source)
    if source == "node":
        try:
            df = db.query_df("""
                SELECT id AS alert_id, area_where AS station_id, severity AS level,
                       event_what AS headline, area_where AS area_desc,
                       certainty_how_sure AS certainty, action_what_to_do AS instruction,
                       issued_at AS valid_from, expires_at AS valid_until,
                       issued_at AS created_at,
                       CASE WHEN is_simulated THEN 'SIMULASI' ELSE 'OBSERVASI' END AS sim_label,
                       source_layer AS source
                FROM public.alerts
                WHERE source_layer='SIMULATED_TELEMETRY'
                  AND is_simulated=true AND is_active=true AND expires_at > now()
                ORDER BY issued_at DESC
                LIMIT ?
            """, [limit])
        except UndefinedTable as exc:
            raise HTTPException(
                status_code=503,
                detail="Tabel public.alerts belum tersedia pada database Supabase yang digunakan.",
            ) from exc
    else:
        df = db.query_df("""
            SELECT * FROM alerts
            WHERE (valid_until > now() OR created_at > now() - INTERVAL '12 hours')
              AND source = 'forecast'
              AND certainty LIKE 'IT_Banjir%'
            ORDER BY created_at DESC
            LIMIT ?
        """, [limit])
    # dedupe per stasiun+level, ambil yang terbaru
    seen, rows = set(), []
    for r in df.to_dict("records"):
        k = (r["station_id"], r["level"])
        if k in seen:
            continue
        seen.add(k)
        rows.append(r)
    rows.sort(key=lambda r: (LEVEL_ORDER.get(r["level"], 9), str(r["created_at"])))
    rows = rows[:limit]
    for r in rows:
        r["rank"] = RANK.get(r["level"], 0)
        r["cap"] = {
            "apa": r["headline"], "di_mana": r["area_desc"],
            "kepastian": r["certainty"], "tindakan": r["instruction"],
            "berlaku_sampai": r["valid_until"],
        }
    counts = {lv: sum(1 for r in rows if r["level"] == lv) for lv in ["AWAS", "SIAGA", "WASPADA"]}
    agg = []
    for lv in ["AWAS", "SIAGA", "WASPADA"]:
        n = counts[lv]
        if n:
            names = ", ".join(sorted({r["station_id"] for r in rows if r["level"] == lv}))
            agg.append({"level": lv, "count": n, "stations": names,
                        "text": f"{n} stasiun berstatus {lv}"})
    return clean({"alerts": rows, "counts": counts, "aggregated": agg,
                  "total": len(rows), "sim_label": S.SIM_LABEL})


@app.get("/api/geojson/{layer}")
def api_geojson(layer: str, level: str = "siaga"):
    try:
        return JSONResponse(clean(queries.layer_geojson(layer, level)))
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@app.get("/api/spatial")
def api_spatial(level: str = "siaga"):
    try:
        return clean(queries.spatial_bundle(level))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/spatial/proof")
def api_spatial_proof():
    return clean({"proof": queries.proof(),
                  "note": "Supabase PostgreSQL + PostGIS, schema kapuas; indeks GiST SRID 4326; query meter + ST_Buffer + ST_DWithin."})


@app.get("/api/model")
def api_model(source: str = "glofas"):
    return clean(it_banjir_prediction(source))


@app.get("/api/model/it-banjir")
def api_model_it_banjir(source: str = "glofas"):
    """Return a GloFAS- or Wokwi-input prediction from the IT_Banjir artifact."""
    return clean(it_banjir_prediction(source))


@app.get("/api/sources")
def api_sources():
    df = db.query_df("SELECT * FROM source_status ORDER BY source")
    rows = df.to_dict("records")
    for r in rows:
        r["is_simulated"] = "SIMULASI" in str(r.get("attribution", ""))
    return clean({"sources": rows, "count": len(rows),
                  "note": "Data nyata: Open-Meteo GloFAS/ERA5, BMKG, OSM, geoBoundaries. "
                          "Sensor & poligon genangan/desa: SIMULASI."})


@app.get("/api/bmkg")
def api_bmkg():
    row = db.query_one("SELECT payload FROM artifacts WHERE name=?", ["bmkg:sintang"])
    if not row or row[0] is None:
        raise HTTPException(404, "prakiraan BMKG tidak ditemukan di Supabase kapuas.artifacts")
    j = row[0]
    d = j["data"][0]
    items = [x for block in d["cuaca"] for x in block][:12]
    return clean({
        "lokasi": d["lokasi"],
        "forecast": [{"local_datetime": x.get("local_datetime"), "temp_c": x.get("t"),
                      "rain_mm": x.get("tp"), "humidity": x.get("hu"),
                      "weather": x.get("weather_desc")} for x in items],
        "attribution": "BMKG — api.bmkg.go.id/publik/prakiraan-cuaca",
        "fetched_at_utc": j.get("_meta", {}).get("fetched_at_utc"),
    })


@app.get("/api/fault/state")
def api_fault_state():
    return clean({"buffer": aggregate_stats(), "now_utc": now_utc().isoformat()})


@app.get("/api/fault/report")
def api_fault_report(after: int = 0, limit: int = Query(60, ge=1, le=500)):
    """Ringkasan uji gangguan (dibaca lewat API lokal, tidak memanggil DB dari browser)."""
    def one(sql, params=None):
        row = db.query_one(sql, params or [])
        return row[0] if row else None

    dup = one("SELECT value FROM gateway_stats WHERE key='duplicates'")
    recv = one("SELECT value FROM gateway_stats WHERE key='recv_order'")
    rows = db.query_df(
        """SELECT recv_order, received_at, kind, priority, station_id, msg_id
           FROM gateway_received WHERE recv_order > ? ORDER BY recv_order LIMIT ?""",
        [after, limit],
    )
    return clean({
        "now_utc": now_utc().isoformat(),
        "readings_sim": one(
            "SELECT count(*) FROM readings WHERE source LIKE ?", ["SIMULASI%"]
        ),
        "readings_sim_distinct": one(
            "SELECT count(DISTINCT msg_id) FROM readings WHERE source LIKE ?", ["SIMULASI%"]
        ),
        "alerts_node": one("SELECT count(*) FROM alerts WHERE source='node-lokal'"),
        "alerts_forecast": one("SELECT count(*) FROM alerts WHERE source='forecast'"),
        "gateway_received": one("SELECT count(*) FROM gateway_received"),
        "recv_min": one("SELECT min(recv_order) FROM gateway_received"),
        "recv_max": one("SELECT max(recv_order) FROM gateway_received"),
        "gateway_received_after": one(
            "SELECT count(*) FROM gateway_received WHERE recv_order > ?", [after]),
        "recv_min_after": one(
            "SELECT min(recv_order) FROM gateway_received WHERE recv_order > ?", [after]),
        "recv_max_after": one(
            "SELECT max(recv_order) FROM gateway_received WHERE recv_order > ?", [after]),
        "recv_order_stat": int(recv) if recv is not None else None,
        "duplicates_stat": int(dup) if dup is not None else None,
        "rows": rows.to_dict("records"),
        "buffer": aggregate_stats(),
    })


@app.post("/api/fault/broker")
def api_fault_broker(action: str = Query(..., pattern="^(start|stop|restart)$")):
    if os.getenv("DEMO_CONTROL", "1") != "1":
        raise HTTPException(403, "kontrol demo dinonaktifkan")
    b: Broker = STATE["broker"]
    if action == "stop":
        b.stop()
        ok = False
    elif action == "restart":
        ok = b.restart()
    else:
        ok = b.start()
    return clean({"action": action, "broker_up": b.is_port_open(), "started": ok,
                  "now_utc": now_utc().isoformat()})


# dashboard statis (didaftarkan terakhir agar /api tidak tertutup)
if S.DASHBOARD_DIR.exists():
    app.mount("/", StaticFiles(directory=str(S.DASHBOARD_DIR), html=True), name="dashboard")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.api.main:app", host=S.API_HOST, port=S.API_PORT, reload=False, log_level="info")
