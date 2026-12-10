"""Integrasi model prediksi tim IT_Banjir (flood_model.pkl) ke SIGAP KAPUAS.

Model tim lain dilatih pada debit GloFAS Sintang (GLOFAS-STG) dan hulu Kapuas
(GLOFAS-KH) dengan horizon 3 hari. Di sini seri Sintang dipetakan ke stasiun
kami STA-KPS-02. Tidak ada stasiun kami yang setara grid GLOFAS-KH (skala
debitnya beda jauh), jadi fitur q_kh sengaja dibiarkan kosong dan diisi oleh
imputer median milik model sendiri -- bukan diisi data stasiun lain yang
tidak sebanding.

Sumber data runtime tetap database:
  - kapuas.readings        riwayat debit GloFAS harian
  - kapuas.forecast_daily  prakiraan debit harian
  - kapuas.artifacts       hasil prediksi terakhir (model:it_banjir)

Jalankan:
  python -m src.model.it_banjir
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from threading import RLock
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.db import db  # noqa: E402

ROOT = S.ROOT
WOKWI_NODE_ID = os.getenv("WOKWI_NODE_ID", "POS-SINTANG-01")
MODEL_DIR = ROOT / "IT_Banjir-main" / "IT_Banjir-main" / "models"
MODEL_FILE = MODEL_DIR / "flood_model.pkl"
ARTIFACT_NAME = "model:it_banjir"
STG_STATION = "STA-KPS-02"   # Sintang, setara GLOFAS-STG
KH_STATION = None            # tidak ada stasiun setara GLOFAS-KH -> imputasi median
HORIZON = 3

_MODEL = None
_WOKWI_CACHE_LOCK = RLock()
_WOKWI_CACHE_KEY: tuple[str, int] | None = None
_WOKWI_CACHE_RESULT: dict | None = None


def load_model() -> dict:
    """Muat flood_model.pkl (dict berisi pipeline sklearn + metadata)."""
    global _MODEL
    if _MODEL is None:
        if not MODEL_FILE.exists():
            raise FileNotFoundError(
                f"Model IT_Banjir tidak ditemukan: {MODEL_FILE}. "
                "Pastikan folder IT_Banjir-main ada di root proyek."
            )
        _MODEL = joblib.load(MODEL_FILE)
    return _MODEL


def daily_series(station_id: str) -> pd.Series:
    """Seri debit harian GloFAS dari database (riwayat readings + forecast_daily)."""
    hist = db.query_df(
        """SELECT ts_utc::date AS date, max(discharge_m3s) AS q
           FROM readings
           WHERE station_id = ? AND discharge_m3s IS NOT NULL AND source LIKE 'GloFAS%'
           GROUP BY 1 ORDER BY 1""",
        [station_id],
    )
    fc = db.query_df(
        """SELECT date, coalesce(discharge_max, discharge_mean, discharge_m3s) AS q
           FROM forecast_daily WHERE station_id = ? ORDER BY date""",
        [station_id],
    )
    parts = []
    for frame in (hist, fc):
        if frame is not None and len(frame):
            part = frame.copy()
            part["date"] = pd.to_datetime(part["date"])
            parts.append(part.set_index("date")["q"].astype(float))
    if not parts:
        return pd.Series(dtype=float)
    # forecast_daily menang pada tanggal yang tumpang tindih (paling baru).
    s = pd.concat(parts)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s.dropna()


def _resolve_as_of(series: pd.Series, as_of: str | None) -> pd.Timestamp:
    if as_of:
        return pd.Timestamp(as_of).normalize()
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    idx = series.index
    if today in idx and (idx > today).sum() >= HORIZON and (idx < today).sum() >= 7:
        return today
    candidates = [d for d in idx if (idx < d).sum() >= 7 and (idx > d).sum() >= HORIZON]
    return max(candidates) if candidates else idx[-1]


def build_features(
    q_stg: pd.Series,
    q_kh: pd.Series | None,
    as_of: pd.Timestamp,
    *,
    allow_incomplete: bool = False,
) -> dict:
    """19 fitur model IT_Banjir pada tanggal as_of (rolling termasuk hari t)."""
    stg = q_stg.loc[:as_of].dropna()
    if not len(stg):
        raise ValueError("Tidak ada riwayat debit Sintang untuk membentuk fitur.")
    if len(stg) < 8 and not allow_incomplete:
        raise ValueError(f"Riwayat GloFAS Sintang kurang: {len(stg)} hari (butuh >= 8)")

    def parse(series: pd.Series, name: str) -> dict:
        x = series.loc[:as_of].dropna()
        def lag(offset: int) -> float:
            return float(x.iloc[-(offset + 1)]) if len(x) > offset else np.nan

        def tail(size: int) -> pd.Series:
            return x.iloc[-size:]

        out = {
            f"{name}_lag_0": lag(0),
            f"{name}_lag_1": lag(1),
            f"{name}_lag_2": lag(2),
            f"{name}_lag_3": lag(3),
            f"{name}_roll_mean_7": tail(7).mean() if len(x) else np.nan,
        }
        if name == "q_stg":
            out.update({
                "q_stg_lag_7": lag(7),
                "q_stg_roll_mean_3": tail(3).mean() if len(x) else np.nan,
                "q_stg_roll_max_7": tail(7).max() if len(x) else np.nan,
                "q_stg_roll_std_7": tail(7).std(ddof=1) if len(x) > 1 else np.nan,
                "q_stg_diff_1": lag(0) - lag(1) if len(x) > 1 else np.nan,
                "q_stg_diff_3": lag(0) - lag(3) if len(x) > 3 else np.nan,
            })
        else:
            out["q_kh_diff_2"] = lag(0) - lag(2) if len(x) > 2 else np.nan
        return out

    feats = parse(stg, "q_stg")
    if q_kh is not None and len(q_kh.loc[:as_of].dropna()):
        feats.update(parse(q_kh, "q_kh"))
    else:
        # Dibiarkan kosong: SimpleImputer(median) milik model akan mengisi.
        feats.update({
            "q_kh_lag_0": np.nan, "q_kh_lag_1": np.nan, "q_kh_lag_2": np.nan,
            "q_kh_lag_3": np.nan, "q_kh_roll_mean_7": np.nan, "q_kh_diff_2": np.nan,
        })
    doy = as_of.dayofyear
    feats["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    feats["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    return feats


def predict_wokwi_latest(node_id: str = WOKWI_NODE_ID) -> dict:
    """Run the IT_Banjir model using available Wokwi discharge as Sintang input.

    Missing lag/rolling and upstream features are left NaN for the model's
    fitted median imputer. Wokwi output is explicitly marked experimental.
    """
    global _WOKWI_CACHE_KEY, _WOKWI_CACHE_RESULT
    with _WOKWI_CACHE_LOCK:
        model = load_model()
        daily = db.query_df("""
            SELECT received_at::date AS date,
                   max(discharge_m3s) AS q,
                   max(received_at) AS latest_received_at,
                   max(id) AS latest_id
            FROM public.simulated_telemetry
            WHERE node_id=? AND data_label='SIMULASI'
              AND received_at >= now() - INTERVAL '8 days'
              AND discharge_m3s IS NOT NULL
            GROUP BY received_at::date
            ORDER BY date
        """, [node_id])
        if daily.empty:
            return {
                "available": False,
                "model": f"IT_Banjir {model.get('selected_model_name', 'Logistic Regression')}",
                "model_version": model.get("model_version"),
                "source_model_file": str(MODEL_FILE.relative_to(ROOT)).replace("\\", "/"),
                "input_source": "Wokwi SIMULASI",
                "reason": f"Tidak ada riwayat debit Wokwi untuk {node_id}.",
                "note": "Prediksi 3H belum tersedia (simulasi).",
            }

        daily["date"] = pd.to_datetime(daily["date"])
        q_wokwi = pd.Series(
            daily["q"].astype(float).to_numpy(),
            index=pd.DatetimeIndex(daily["date"]),
            dtype=float,
        )
        latest_received = pd.Timestamp(daily.iloc[-1]["latest_received_at"])
        cache_key = (latest_received.isoformat(), int(daily.iloc[-1]["latest_id"]))
        if cache_key == _WOKWI_CACHE_KEY and _WOKWI_CACHE_RESULT is not None:
            return _WOKWI_CACHE_RESULT

        as_of = pd.Timestamp(q_wokwi.index[-1]).normalize()
        feats = build_features(q_wokwi, None, as_of, allow_incomplete=True)
        feature_cols = model["feature_cols"]
        row = pd.DataFrame(
            [{column: feats.get(column, np.nan) for column in feature_cols}],
            columns=feature_cols,
        )
        probability = float(model["pipeline"].predict_proba(row)[0, 1])
        current_q = float(q_wokwi.iloc[-1])
        diff_1 = float(feats["q_stg_diff_1"])
        p90 = float(model["siaga_threshold_m3s"])
        p95 = float(model["awas_threshold_m3s"])
        tier, critical_trend = classify_tier(
            probability,
            None,
            current_q,
            diff_1,
            float(model["selected_threshold"]),
            p90,
            p95,
        )
        imputed_features = [
            column for column in feature_cols
            if pd.isna(feats.get(column, np.nan))
        ]
        age_seconds = (
            datetime.now(timezone.utc) - latest_received.to_pydatetime()
        ).total_seconds()
        result = {
            "available": True,
            "model": f"IT_Banjir {model.get('selected_model_name', 'Logistic Regression')}",
            "model_version": model.get("model_version"),
            "source_model_file": str(MODEL_FILE.relative_to(ROOT)).replace("\\", "/"),
            "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "as_of_date": str(as_of.date()),
            "probability_3d": round(probability, 4),
            "decision_threshold": round(float(model["selected_threshold"]), 4),
            "tier": tier,
            "critical_trend": critical_trend,
            "forecast_max_3d_m3s": None,
            "current_q_stg_m3s": round(current_q, 3),
            "q_stg_diff_1_m3s": (
                round(diff_1, 3) if np.isfinite(diff_1) else None
            ),
            "thresholds_m3s": {
                "waspada_p75": round(float(model["warn_threshold_m3s"]), 1),
                "siaga_p90": round(p90, 1),
                "awas_p95": round(p95, 1),
            },
            "stations": {
                "q_stg": f"{node_id} (Wokwi SIMULASI; dipakai sebagai proksi GLOFAS-STG)",
                "q_kh": "fitur hulu diimputasi median model",
            },
            "horizon_days": HORIZON,
            "data_days_available": len(q_wokwi),
            "minimum_days_for_full_history": 8,
            "imputed_feature_count": len(imputed_features),
            "imputed_features": imputed_features,
            "latest_received_at": latest_received.isoformat(),
            "data_age_s": round(age_seconds, 1) if age_seconds >= 0 else None,
            "data_live": 0 <= age_seconds <= 120,
            "input_source": "Wokwi SIMULASI",
            "experimental": True,
            "note": (
                f"Prediksi eksperimental: debit Wokwi {node_id} dipakai sebagai proksi "
                f"GLOFAS Sintang; tersedia {len(q_wokwi)} hari data dan "
                f"{len(imputed_features)} dari {len(feature_cols)} fitur diimputasi "
                "median model. Hasil tidak tervalidasi untuk sensor Wokwi (simulasi)."
            ),
        }
        _WOKWI_CACHE_KEY = cache_key
        _WOKWI_CACHE_RESULT = result
        return result


def classify_tier(probability: float, forecast_max_3d: float | None, current_q: float,
                  diff_1: float, p_star: float, p90: float, p95: float) -> tuple[str, bool]:
    critical_trend = bool(diff_1 > 0 and (current_q + HORIZON * diff_1) >= p90)
    if probability is None or probability < p_star:
        return "NORMAL", critical_trend
    guardrail = (forecast_max_3d is not None and forecast_max_3d >= p90) or critical_trend
    if not guardrail:
        return "WASPADA", critical_trend
    if forecast_max_3d is not None and forecast_max_3d >= p95:
        return "AWAS", critical_trend
    return "SIAGA", critical_trend


def predict_latest(as_of: str | None = None, sync: bool = True) -> dict:
    """Jalankan model IT_Banjir pada data terbaru dan simpan ke kapuas.artifacts."""
    model = load_model()
    q_stg = daily_series(STG_STATION)
    if q_stg.empty:
        raise ValueError("Tidak ada data debit GloFAS Sintang di database.")
    q_kh = daily_series(KH_STATION) if KH_STATION else None
    ts = _resolve_as_of(q_stg, as_of)
    feats = build_features(q_stg, q_kh, ts)

    feature_cols = model["feature_cols"]
    row = pd.DataFrame([{c: feats.get(c, np.nan) for c in feature_cols}], columns=feature_cols)
    probability = float(model["pipeline"].predict_proba(row)[0, 1])

    future = q_stg.loc[(q_stg.index > ts) & (q_stg.index <= ts + pd.Timedelta(days=HORIZON))]
    forecast_max = float(future.max()) if len(future) else None
    p90 = float(model["siaga_threshold_m3s"])
    p95 = float(model["awas_threshold_m3s"])
    current_q = float(q_stg.loc[:ts].iloc[-1])
    diff_1 = float(feats["q_stg_diff_1"])
    tier, critical_trend = classify_tier(
        probability, forecast_max, current_q, diff_1,
        float(model["selected_threshold"]), p90, p95,
    )

    result = {
        "available": True,
        "model": f"IT_Banjir {model.get('selected_model_name', 'Logistic Regression')}",
        "model_version": model.get("model_version"),
        "source_model_file": str(MODEL_FILE.relative_to(ROOT)).replace("\\", "/"),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of_date": str(ts.date()),
        "probability_3d": round(probability, 4),
        "decision_threshold": round(float(model["selected_threshold"]), 4),
        "tier": tier,
        "critical_trend": critical_trend,
        "forecast_max_3d_m3s": None if forecast_max is None else round(forecast_max, 1),
        "current_q_stg_m3s": round(current_q, 1),
        "q_stg_diff_1_m3s": round(diff_1, 1),
        "thresholds_m3s": {
            "waspada_p75": round(float(model["warn_threshold_m3s"]), 1),
            "siaga_p90": round(p90, 1),
            "awas_p95": round(p95, 1),
        },
        "stations": {
            "q_stg": f"{STG_STATION} (Sintang) = GLOFAS-STG",
            "q_kh": "diimputasi median model (tidak ada stasiun setara GLOFAS-KH)",
        },
        "horizon_days": HORIZON,
        "input_source": "GloFAS Sintang",
        "imputed_feature_count": sum(pd.isna(feats.get(c, np.nan)) for c in feature_cols),
        "imputed_features": [
            c for c in feature_cols if pd.isna(feats.get(c, np.nan))
        ],
        "experimental": False,
        "note": (
            "Model tim IT_Banjir dijalankan pada debit GloFAS Sintang yang tersimpan "
            "di database, bukan pada tinggi muka air sensor. Fitur hulu GLOFAS-KH "
            "diimputasi median karena skala debit stasiun kami tidak sebanding."
        ),
    }
    if sync:
        sync_to_db(result)
    return result


def sync_to_db(result: dict | None = None) -> dict:
    result = result or predict_latest(sync=False)
    db.execute(
        """INSERT INTO artifacts (name, payload, updated_at)
           VALUES (?, CAST(? AS jsonb), now())
           ON CONFLICT (name) DO UPDATE SET
               payload = excluded.payload, updated_at = now()""",
        [ARTIFACT_NAME, json.dumps(result, ensure_ascii=False, default=str)],
    )
    return result


def artifact() -> dict | None:
    row = db.query_one("SELECT payload FROM artifacts WHERE name = ?", [ARTIFACT_NAME])
    return row[0] if row and row[0] is not None else None


def main() -> None:
    ap = argparse.ArgumentParser(description="Prediksi 3 hari model IT_Banjir -> kapuas.artifacts")
    ap.add_argument("--as-of", help="tanggal YYYY-MM-DD (default: hari ini bila tersedia)")
    ap.add_argument("--no-sync", action="store_true", help="jangan tulis ke database")
    args = ap.parse_args()
    result = predict_latest(as_of=args.as_of, sync=not args.no_sync)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    db.close_pool()


if __name__ == "__main__":
    main()
