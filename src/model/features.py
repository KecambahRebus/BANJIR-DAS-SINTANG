"""Feature engineering bebas kebocoran (hanya informasi <= hari t)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402

HYDRO = S.DATA_RAW / "hydro"


def load_all() -> pd.DataFrame:
    frames = []
    for st in S.STATIONS:
        p = HYDRO / f"{st['id']}_daily.csv"
        if not p.exists():
            raise FileNotFoundError(p)
        d = pd.read_csv(p, parse_dates=["date"])
        d["station_id"] = st["id"]
        d["station_name"] = st["name"]
        frames.append(d)
    df = pd.concat(frames, ignore_index=True)
    df = df.sort_values(["station_id", "date"]).reset_index(drop=True)
    # hari tanpa hujan berturut-turut (dihitung dari data <= t)
    df["dry_days"] = 0
    for sid, g in df.groupby("station_id", sort=False):
        idx = g.index
        vals, run = [], 0
        for p in g["precip_mm"].fillna(0).values:
            run = run + 1 if p < 1.0 else 0
            vals.append(run)
        df.loc[idx, "dry_days"] = vals
    return df


def station_thresholds(df: pd.DataFrame, train_end: pd.Timestamp) -> dict:
    out = {}
    for st in S.STATIONS:
        q = df[(df.station_id == st["id"]) & (df.date <= train_end)]["discharge_m3s"]
        out[st["id"]] = {
            "waspada": float(np.percentile(q, S.THRESHOLD_PERCENTILES["waspada"])),
            "siaga": float(np.percentile(q, S.THRESHOLD_PERCENTILES["siaga"])),
            "awas": float(np.percentile(q, S.THRESHOLD_PERCENTILES["awas"])),
            "n_train_days": int(len(q)),
        }
    return out


def build_features(df: pd.DataFrame, thresholds: dict) -> tuple[pd.DataFrame, list[str]]:
    parts = []
    for st in S.STATIONS:
        sid = st["id"]
        g = df[df.station_id == sid].copy().sort_values("date").reset_index(drop=True)
        q = g["discharge_m3s"].astype(float)
        p = g["precip_mm"].astype(float).fillna(0.0)
        siaga = thresholds[sid]["siaga"]

        f = pd.DataFrame({"date": g["date"], "station_id": sid,
                          "station_name": st["name"]})
        f["q"] = q
        f["q_ratio"] = q / siaga
        f["precip_mm"] = p

        # lag debit (rasio terhadap ambang siaga -> skala antar stasiun seragam)
        for lag in range(1, S.LAG_DAYS + 1):
            f[f"q_ratio_lag{lag}"] = f["q_ratio"].shift(lag)
        # lag hujan
        for lag in range(1, 8):
            f[f"precip_lag{lag}"] = p.shift(lag)

        # rolling HANYA dari hari <= t-1
        base = f["q_ratio"].shift(1)
        for w in S.ROLLING_WINDOWS:
            f[f"q_roll{w}_mean"] = base.rolling(w, min_periods=max(2, w // 2)).mean()
            f[f"q_roll{w}_std"] = base.rolling(w, min_periods=max(2, w // 2)).std()
            f[f"q_roll{w}_min"] = base.rolling(w, min_periods=max(2, w // 2)).min()
            f[f"q_roll{w}_max"] = base.rolling(w, min_periods=max(2, w // 2)).max()
        pbase = p.shift(1)
        for w in S.ROLLING_WINDOWS:
            f[f"p_roll{w}_sum"] = pbase.rolling(w, min_periods=max(2, w // 2)).sum()

        f["q_change_1"] = f["q_ratio"] - f["q_ratio"].shift(1)
        f["q_change_3"] = f["q_ratio"] - f["q_ratio"].shift(3)
        f["q_change_7"] = f["q_ratio"] - f["q_ratio"].shift(7)
        f["dry_days"] = g["dry_days"].shift(1)
        doy = g["date"].dt.dayofyear
        f["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
        f["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)

        # label: max debit H+1..H+3 melewati ambang siaga (NaN bila masa depan belum ada)
        fwd = q.shift(-1).rolling(S.HORIZON_DAYS, min_periods=1).max().shift(-(S.HORIZON_DAYS - 1))
        # fwd[t] = max(q[t+1..t+3])
        f["y"] = np.where(fwd.notna(), (fwd > siaga).astype(float), np.nan)
        f["q_future_max"] = fwd
        f["threshold_siaga"] = siaga
        parts.append(f)

    allf = pd.concat(parts, ignore_index=True)
    # fitur model (q & q_future_max hanya untuk audit, tidak masuk model)
    drop = {"date", "station_id", "station_name", "y", "q", "q_future_max", "threshold_siaga", "precip_mm"}
    features = [c for c in allf.columns if c not in drop]
    # baris dengan fitur tidak lengkap dibuang (pemanasan 30 hari)
    allf = allf.dropna(subset=features).reset_index(drop=True)
    return allf, features


def chronological_split(df: pd.DataFrame) -> dict:
    """Split per tanggal (bukan per baris) + purge sebesar horizon."""
    dates = np.sort(df["date"].unique())
    n = len(dates)
    i_tr = int(n * S.TRAIN_FRAC)
    i_va = int(n * (S.TRAIN_FRAC + S.VAL_FRAC))
    train_dates = dates[:i_tr - S.PURGE_DAYS]
    val_dates = dates[i_tr:i_va - S.PURGE_DAYS]
    test_dates = dates[i_va:]
    return {
        "train": df[df.date.isin(train_dates)].copy(),
        "val": df[df.date.isin(val_dates)].copy(),
        "test": df[df.date.isin(test_dates)].copy(),
        "ranges": {
            "train": [str(pd.Timestamp(train_dates[0]).date()), str(pd.Timestamp(train_dates[-1]).date())],
            "val": [str(pd.Timestamp(val_dates[0]).date()), str(pd.Timestamp(val_dates[-1]).date())],
            "test": [str(pd.Timestamp(test_dates[0]).date()), str(pd.Timestamp(test_dates[-1]).date())],
            "purge_days": S.PURGE_DAYS,
        },
    }


def latest_feature_rows(df: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    rows = []
    for st in S.STATIONS:
        g = df[df.station_id == st["id"]].sort_values("date")
        g = g.dropna(subset=features)
        if len(g):
            rows.append(g.tail(1))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
