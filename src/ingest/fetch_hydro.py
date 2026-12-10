"""Ambil data hidrologi & cuaca nyata.

- Debit harian historis + prakiraan: Open-Meteo Flood API (GloFAS, Copernicus EMS)
- Hujan harian historis: Open-Meteo Archive API (ERA5, ECMWF)
- Prakiraan cuaca operasional: Open-Meteo Forecast API
Semua disimpan per stasiun + metadata atribusi.
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.ingest import http_util as H  # noqa: E402

OUT = H.ensure_dir(S.DATA_RAW / "hydro")
FLOOD_ATTR = "Open-Meteo Flood API / GloFAS (Copernicus EMS) — CC BY 4.0"
ERA5_ATTR = "Open-Meteo Archive API / ERA5 (ECMWF) — CC BY 4.0"
FC_ATTR = "Open-Meteo Forecast API — CC BY 4.0"

DAILY_FLOOD = "river_discharge,river_discharge_mean,river_discharge_median,river_discharge_max,river_discharge_min,river_discharge_p25,river_discharge_p75"


def fetch_station(st: dict) -> dict:
    today = date.today()
    end_hist = today - timedelta(days=1)
    start = date(2015, 1, 1)

    # 1) Debit historis (GloFAS)
    flood = H.get_json(S.OPENMETEO_FLOOD_URL, params={
        "latitude": st["lat"], "longitude": st["lon"],
        "daily": DAILY_FLOOD,
        "start_date": start.isoformat(), "end_date": end_hist.isoformat(),
        "timezone": "GMT",
    }, tries=4)
    fd = flood["daily"]
    df = pd.DataFrame({"date": fd["time"], "discharge_m3s": fd["river_discharge"],
                       "discharge_mean": fd["river_discharge_mean"],
                       "discharge_max": fd["river_discharge_max"]})

    # 2) Hujan historis (ERA5) — arsip punya jeda ~5 hari
    end_era = today - timedelta(days=6)
    era = H.get_json(S.OPENMETEO_ARCHIVE_URL, params={
        "latitude": st["lat"], "longitude": st["lon"],
        "daily": "precipitation_sum",
        "start_date": start.isoformat(), "end_date": end_era.isoformat(),
        "timezone": "GMT",
    }, tries=4)
    ed = era["daily"]
    edf = pd.DataFrame({"date": ed["time"], "precip_mm": ed["precipitation_sum"]})
    df = df.merge(edf, on="date", how="left")

    # 3) Prakiraan debit 16 hari (GloFAS)
    fc = H.get_json(S.OPENMETEO_FLOOD_URL, params={
        "latitude": st["lat"], "longitude": st["lon"],
        "daily": "river_discharge,river_discharge_mean,river_discharge_max",
        "past_days": 7, "forecast_days": 16, "timezone": "GMT",
    }, tries=4)
    fdf = pd.DataFrame({"date": fc["daily"]["time"],
                        "discharge_m3s": fc["daily"]["river_discharge"],
                        "discharge_mean": fc["daily"]["river_discharge_mean"],
                        "discharge_max": fc["daily"]["river_discharge_max"]})
    fdf["kind"] = "forecast"

    # 4) Cuaca operasional (hujan, suhu) untuk dashboard
    wx = H.get_json(S.OPENMETEO_FORECAST_URL, params={
        "latitude": st["lat"], "longitude": st["lon"],
        "daily": "precipitation_sum,precipitation_probability_max,temperature_2m_max,temperature_2m_min",
        "past_days": 3, "forecast_days": 7, "timezone": "GMT",
    }, tries=4)

    st_id = st["id"]
    df.insert(0, "station_id", st_id)
    df.to_csv(OUT / f"{st_id}_daily.csv", index=False)
    fdf.insert(0, "station_id", st_id)
    fdf.to_csv(OUT / f"{st_id}_forecast.csv", index=False)
    (OUT / f"{st_id}_weather.json").write_text(json.dumps(wx, indent=2), encoding="utf-8")

    meta = {
        "station_id": st_id, "name": st["name"],
        "requested_lat": st["lat"], "requested_lon": st["lon"],
        "glofas_grid_lat": flood.get("latitude"), "glofas_grid_lon": flood.get("longitude"),
        "era5_grid_lat": era.get("latitude"), "era5_grid_lon": era.get("longitude"),
        "rows": len(df), "date_min": df["date"].min(), "date_max": df["date"].max(),
        "attribution": {"flood": FLOOD_ATTR, "rain": ERA5_ATTR, "forecast": FC_ATTR},
        "fetched_at_utc": H.iso_utc(),
        "note": "Titik grid GloFAS ±5 km dapat meleset dari lokasi stasiun sebenarnya.",
    }
    (OUT / f"{st_id}_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def run() -> list[dict]:
    metas = []
    for st in S.STATIONS:
        print(f"[hydro] {st['id']} {st['name']} ...", flush=True)
        try:
            m = fetch_station(st)
            print(f"  -> {m['rows']} hari, grid GloFAS ({m['glofas_grid_lat']}, {m['glofas_grid_lon']})", flush=True)
            metas.append(m)
        except Exception as e:  # noqa: BLE001
            print(f"  GAGAL: {e}", flush=True)
            metas.append({"station_id": st["id"], "error": str(e)[:300]})
    (OUT / "fetch_report.json").write_text(json.dumps(metas, indent=2), encoding="utf-8")
    return metas


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
