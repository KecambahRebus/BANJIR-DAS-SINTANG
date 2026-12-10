"""Muat layer statis, ambang, prediksi model, dan seed data nyata ke Supabase PostGIS.

Schema runtime memakai `kapuas`. Tabel public existing milik tim lain tidak diubah.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.db import db  # noqa: E402

STATIC = S.DATA_PROCESSED / "static"


def wl(q: float, q_siaga: float) -> float:
    return S.STAGE["base_m"] + S.STAGE["span_m"] * (q / q_siaga)


def _json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def clear(con) -> None:
    # Hanya tabel schema kapuas; jangan pernah DELETE public.*.
    for t in [
        "readings", "alerts", "villages", "facilities", "flood_zones", "river",
        "kabupaten", "model_predictions", "source_status", "gateway_stats",
        "gateway_received", "app_meta", "stations", "forecast_daily", "artifacts",
    ]:
        con.execute(f"DELETE FROM kapuas.{t}")


def load_stations(con, summary: dict, thresholds: dict) -> None:
    for st in summary["stations"]:
        th = thresholds[st["id"]]
        con.execute(
            """INSERT INTO stations
               (station_id,name,short,lat,lon,kecamatan,nearest_village,geom,
                q_waspada,q_siaga,q_awas,wl_waspada,wl_siaga,wl_awas,source)
               VALUES (?,?,?,?,?,?,?,
                       ST_SetSRID(ST_MakePoint(?,?),4326),
                       ?,?,?,?,?,?,?)""",
            [
                st["id"], st["name"], st["short"], st["lat"], st["lon"], st["kecamatan"],
                st.get("nearest_village"),
                st["lon"], st["lat"],
                th["waspada"], th["siaga"], th["awas"],
                round(wl(th["waspada"], th["siaga"]), 3),
                round(wl(th["siaga"], th["siaga"]), 3),
                round(wl(th["awas"], th["siaga"]), 3),
                "OpenStreetMap + GloFAS (nyata); ambang dari periode latih",
            ],
        )


def load_villages(con, stations: list[dict]) -> None:
    gj = _json(STATIC / "villages.geojson")
    for f in gj["features"]:
        p = f["properties"]
        nearest = min(stations, key=lambda s: (s["lat"] - p["lat"]) ** 2 + (s["lon"] - p["lon"]) ** 2)
        con.execute(
            """INSERT INTO villages
               (village_id,name,lat,lon,geom,boundary_source,station_id)
               VALUES (?,?,?,?,ST_SetSRID(ST_GeomFromGeoJSON(?),4326),?,?)""",
            [
                p["id"], p["name"], p["lat"], p["lon"], json.dumps(f["geometry"]),
                p["boundary_source"], nearest["id"],
            ],
        )


def load_facilities(con) -> None:
    gj = _json(STATIC / "facilities.geojson")
    for f in gj["features"]:
        p = f["properties"]
        con.execute(
            """INSERT INTO facilities
               (facility_id,name,type,type_label,critical,lat,lon,geom,source)
               VALUES (?,?,?,?,?,?,?,ST_SetSRID(ST_MakePoint(?,?),4326),?)""",
            [
                p["id"], p["name"], p["type"], p["type_label"], p["critical"],
                p["lat"], p["lon"], p["lon"], p["lat"], p["source"],
            ],
        )


def load_flood(con) -> None:
    for level in ["waspada", "siaga", "awas"]:
        gj = _json(STATIC / f"flood_{level}.geojson")
        for f in gj["features"]:
            con.execute(
                """INSERT INTO flood_zones
                   (zone_id,level,scenario_width_m,geom,label)
                   VALUES (?,?,?,ST_SetSRID(ST_GeomFromGeoJSON(?),4326),?)""",
                [
                    f"FZ-{level.upper()}", level, f["properties"]["scenario_width_m"],
                    json.dumps(f["geometry"]), "SIMULASI",
                ],
            )


def load_river_kab(con) -> None:
    r = _json(STATIC / "river.geojson")["features"][0]
    con.execute(
        """INSERT INTO river (id,name,geom)
           VALUES ('RIV-KAPUAS','Sungai Kapuas',
                   ST_SetSRID(ST_GeomFromGeoJSON(?),4326))""",
        [json.dumps(r["geometry"])],
    )
    k = _json(STATIC / "kabupaten.geojson")["features"][0]
    con.execute(
        """INSERT INTO kabupaten (id,name,geom)
           VALUES ('KAB-SINTANG','Kabupaten Sintang',
                   ST_SetSRID(ST_GeomFromGeoJSON(?),4326))""",
        [json.dumps(k["geometry"])],
    )


def load_predictions(con, metrics: dict) -> None:
    for p in metrics["latest_predictions"]:
        con.execute(
            """INSERT INTO model_predictions
               (station_id,generated_at,as_of_date,probability_3d,forecast_max_3d,
                level,reason,model_name,threshold)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            [
                p["station_id"], metrics["generated_at_utc"], p["as_of_date"],
                p["probability_3d"], p["forecast_max_3d"], p["level"], p["reason"],
                metrics["selected"]["model"], metrics["selected"]["threshold"],
            ],
        )


def load_forecast(con) -> int:
    """Prakiraan debit harian per stasiun -> kapuas.forecast_daily.

    Dashboard membaca tabel ini, bukan CSV lokal, supaya satu sumber data.
    """
    n = 0
    for st in S.STATIONS:
        p = S.DATA_RAW / "hydro" / f"{st['id']}_forecast.csv"
        if not p.exists():
            continue
        d = pd.read_csv(p, parse_dates=["date"])
        rows = []
        for _, r in d.iterrows():
            rows.append([
                st["id"], pd.Timestamp(r["date"]).date(),
                None if pd.isna(r.get("discharge_m3s")) else float(r["discharge_m3s"]),
                None if pd.isna(r.get("discharge_mean")) else float(r["discharge_mean"]),
                None if pd.isna(r.get("discharge_max")) else float(r["discharge_max"]),
                r.get("kind") or "forecast",
            ])
        con.executemany(
            """INSERT INTO forecast_daily
               (station_id,date,discharge_m3s,discharge_mean,discharge_max,kind)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT (station_id,date) DO UPDATE SET
                   discharge_m3s=excluded.discharge_m3s,
                   discharge_mean=excluded.discharge_mean,
                   discharge_max=excluded.discharge_max,
                   kind=excluded.kind""",
            rows,
        )
        n += len(rows)
    return n


def load_artifacts(con, metrics: dict) -> int:
    """Simpan payload JSON (metrik model, cache BMKG) -> kapuas.artifacts."""
    rows = [("model:metrics", metrics)]
    bmkg = S.DATA_RAW / "bmkg" / "prakiraan_sintang.json"
    if bmkg.exists():
        rows.append(("bmkg:sintang", _json(bmkg)))
    for name, payload in rows:
        con.execute(
            """INSERT INTO artifacts (name,payload,updated_at)
               VALUES (?,CAST(? AS jsonb),now())
               ON CONFLICT (name) DO UPDATE SET
                   payload=excluded.payload, updated_at=now()""",
            [name, json.dumps(payload, ensure_ascii=False, default=str)],
        )
    return len(rows)


def seed_readings(con, thresholds: dict) -> int:
    """90 hari terakhir debit GloFAS nyata sebagai riwayat awal grafik."""
    n = 0
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    for st in S.STATIONS:
        d = pd.read_csv(S.DATA_RAW / "hydro" / f"{st['id']}_daily.csv", parse_dates=["date"])
        d = d[d["date"] >= today - pd.Timedelta(days=90)].dropna(subset=["discharge_m3s"])
        for _, r in d.iterrows():
            q = float(r["discharge_m3s"])
            ts = pd.Timestamp(r["date"]).tz_localize("UTC").to_pydatetime()
            con.execute(
                """INSERT INTO readings
                   (msg_id,station_id,ts_utc,seq,water_level_m,discharge_m3s,
                    battery_pct,rssi_dbm,source,received_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (msg_id) DO NOTHING""",
                [
                    f"glofas-{st['id']}-{ts.date()}", st["id"], ts, 0,
                    round(wl(q, thresholds[st["id"]]["siaga"]), 3), q, None, None,
                    "GloFAS (nyata)", ts,
                ],
            )
            n += 1
    return n


def load_sources(con) -> None:
    rows = []
    for st in S.STATIONS:
        mp = S.DATA_RAW / "hydro" / f"{st['id']}_meta.json"
        if mp.exists():
            m = _json(mp)
            rows.append([
                f"Open-Meteo Flood (GloFAS) — {st['id']}", "ok",
                m["fetched_at_utc"], None, None, m["rows"],
                m["attribution"]["flood"], S.OPENMETEO_FLOOD_URL,
            ])
            rows.append([
                f"Open-Meteo Archive (ERA5) — {st['id']}", "ok",
                m["fetched_at_utc"], None, None, m["rows"],
                m["attribution"]["rain"], S.OPENMETEO_ARCHIVE_URL,
            ])
    bmkg = S.DATA_RAW / "bmkg" / "prakiraan_sintang.json"
    if bmkg.exists():
        m = _json(bmkg)["_meta"]
        rows.append([
            "BMKG prakiraan per desa", "ok", m["fetched_at_utc"], None, None,
            None, m["attribution"], S.BMKG_URL,
        ])
    for name, attr in [("river", "geometri sungai"), ("places", "titik & nama desa"), ("facilities", "fasilitas publik")]:
        p = S.DATA_RAW / "osm" / f"{name}.json"
        if p.exists():
            m = _json(p)["_meta"]
            rows.append([
                f"OpenStreetMap — {attr}", "ok", m["fetched_at_utc"], None, None,
                m.get("elements"), m["attribution"], S.OVERPASS_URL,
            ])
    gb = S.DATA_RAW / "bmkg" / "kabupaten_sintang.geojson"
    if gb.exists():
        m = _json(gb)["_meta"]
        rows.append([
            "geoBoundaries — batas kabupaten", "ok", m["fetched_at_utc"], None, None,
            1, m["attribution"], m["url"],
        ])
    rows.append([
        "MQTT broker (fog/posko)", "unknown", None,
        "menunggu koneksi gateway", None, None,
        "Mosquitto lokal — pesan node SIMULASI", f"mqtt://{S.MQTT_HOST}:{S.MQTT_PORT}",
    ])
    for r in rows:
        con.execute(
            """INSERT INTO source_status
               (source,status,last_success_utc,last_error,latency_ms,records,attribution,url)
               VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (source) DO UPDATE SET
                   status=excluded.status,
                   last_success_utc=excluded.last_success_utc,
                   records=excluded.records""",
            r,
        )


def main() -> dict:
    db.init_db()
    con = db.connect()
    clear(con)
    summary = _json(STATIC / "static_summary.json")
    thresholds = _json(S.ARTIFACTS / "thresholds.json")
    metrics = _json(S.ARTIFACTS / "metrics.json")

    load_stations(con, summary, thresholds)
    load_villages(con, summary["stations"])
    load_facilities(con)
    load_flood(con)
    load_river_kab(con)
    load_predictions(con, metrics)
    n_forecast = load_forecast(con)
    n_artifacts = load_artifacts(con, metrics)
    n_seed = seed_readings(con, thresholds)
    load_sources(con)

    meta = {
        "project": S.PROJECT_NAME,
        "subtitle": S.PROJECT_SUBTITLE,
        "region": S.REGION,
        "sim_label": S.SIM_LABEL,
        "disclaimer": "PROTOTIPE PEMBELAJARAN — bukan sistem resmi dan tidak boleh dipakai sebagai dasar keputusan nyata.",
        "model_name": metrics["selected"]["model"],
        "model_threshold": str(metrics["selected"]["threshold"]),
        "model_generated_at": metrics["generated_at_utc"],
        "horizon_days": str(S.HORIZON_DAYS),
        "data_note": "Debit/hujan/BMKG/OSM/batas = nyata. Sensor, poligon desa, poligon genangan = SIMULASI.",
        "loaded_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    for k, v in meta.items():
        con.execute(
            "INSERT INTO app_meta VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value=excluded.value",
            [k, v],
        )
    con.execute(
        "INSERT INTO gateway_stats VALUES ('mqtt_connected','false') "
        "ON CONFLICT (key) DO UPDATE SET value='false'"
    )
    con.execute(
        "INSERT INTO gateway_stats VALUES ('recv_order','0') "
        "ON CONFLICT (key) DO UPDATE SET value='0'"
    )

    counts = {
        t: con.execute(f"SELECT count(*) FROM kapuas.{t}").fetchone()[0]
        for t in ["stations", "villages", "facilities", "flood_zones", "readings",
                  "model_predictions", "source_status", "forecast_daily", "artifacts"]
    }
    con.close()
    db.close_pool()
    print(json.dumps({
        "seeded_readings": n_seed,
        "forecast_rows": n_forecast,
        "artifacts": n_artifacts,
        "counts": counts,
    }, indent=2))
    return counts


if __name__ == "__main__":
    main()
