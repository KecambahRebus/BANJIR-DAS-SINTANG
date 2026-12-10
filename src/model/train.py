"""Latih & evaluasi model prediksi 'debit melewati ambang siaga dalam 3 hari'.

Protokol:
  - split kronologis 70/15/15 per tanggal
  - jeda (purge) 3 hari di setiap batas
  - threshold Q75/Q90/Q95 dihitung HANYA dari periode latih
  - baseline persistensi + Logistic Regression + Random Forest
  - tiga ambang probabilitas + biaya FP/FN
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.model import features as F  # noqa: E402


def metrics(y: np.ndarray, p: np.ndarray, thr: float) -> dict:
    pred = (p >= thr).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    prec = precision_score(y, pred, zero_division=0)
    rec = recall_score(y, pred, zero_division=0)
    f1 = f1_score(y, pred, zero_division=0)
    cost = float(fp * S.COST_FP + fn * S.COST_FN)
    return {
        "threshold": thr, "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
        "precision": round(float(prec), 4), "recall": round(float(rec), 4),
        "f1": round(float(f1), 4), "cost": round(cost, 2),
        "predicted_positive_rate": round(float(pred.mean()), 4),
    }


def main() -> dict:
    df = F.load_all()
    dates = np.sort(df["date"].unique())
    n = len(dates)
    i_tr = int(n * S.TRAIN_FRAC)
    i_va = int(n * (S.TRAIN_FRAC + S.VAL_FRAC))
    train_end = pd.Timestamp(dates[i_tr - S.PURGE_DAYS - 1])
    thresholds = F.station_thresholds(df, train_end)

    allf, feats = F.build_features(df, thresholds)
    split = F.chronological_split(allf)
    tr = split["train"].dropna(subset=["y"])
    va = split["val"].dropna(subset=["y"])
    te = split["test"].dropna(subset=["y"])
    Xtr, ytr = tr[feats], tr["y"].astype(int).values
    Xva, yva = va[feats], va["y"].astype(int).values
    Xte, yte = te[feats], te["y"].astype(int).values

    lr = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(max_iter=3000, class_weight="balanced",
                                   random_state=S.RANDOM_SEED)),
    ])
    rf = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("clf", RandomForestClassifier(n_estimators=500, min_samples_leaf=5,
                                       max_features="sqrt", class_weight="balanced_subsample",
                                       n_jobs=-1, random_state=S.RANDOM_SEED)),
    ])
    lr.fit(Xtr, ytr)
    rf.fit(Xtr, ytr)

    p_lr_va, p_rf_va = lr.predict_proba(Xva)[:, 1], rf.predict_proba(Xva)[:, 1]
    p_lr_te, p_rf_te = lr.predict_proba(Xte)[:, 1], rf.predict_proba(Xte)[:, 1]

    # pilih model + ambang berdasarkan biaya pada validasi
    candidates = []
    for name, p in [("logistic", p_lr_va), ("random_forest", p_rf_va)]:
        for thr in S.PROB_THRESHOLDS:
            m = metrics(yva, p, thr)
            candidates.append({"model": name, **m})
    best = min(candidates, key=lambda x: (x["cost"], -x["f1"]))
    chosen_model = best["model"]
    chosen_thr = best["threshold"]
    p_te = p_rf_te if chosen_model == "random_forest" else p_lr_te
    p_va = p_rf_va if chosen_model == "random_forest" else p_lr_va

    # baseline persistensi: debit hari ini sudah > ambang
    persistence_va = (va["q_ratio"].values >= 1.0).astype(int)
    persistence_te = (te["q_ratio"].values >= 1.0).astype(int)
    base_metrics_va = metrics(yva, persistence_va.astype(float), 0.5)
    base_metrics_te = metrics(yte, persistence_te.astype(float), 0.5)

    # tabel B1: tiga ambang pada data uji (model terpilih) + baseline
    table = []
    for thr in S.PROB_THRESHOLDS:
        table.append({"model": chosen_model, **metrics(yte, p_te, thr)})
    table.append({"model": "baseline_persistensi", **base_metrics_te})

    # metrik per stasiun pada ambang terpilih
    per_station = []
    for st in S.STATIONS:
        mask = te["station_id"].values == st["id"]
        if mask.sum() == 0:
            continue
        m = metrics(yte[mask], p_te[mask], chosen_thr)
        per_station.append({"station_id": st["id"], "name": st["name"], "n": int(mask.sum()), **m})

    rf_clf = rf.named_steps["clf"]
    imp = sorted(zip(feats, rf_clf.feature_importances_), key=lambda x: -x[1])[:20]

    # prediksi terbaru (baris terakhir yang fiturnya lengkap)
    latest = F.latest_feature_rows(allf, feats)
    latest_rows = []
    for _, row in latest.iterrows():
        sid = row["station_id"]
        x = row[feats].to_frame().T.astype(float)
        prob = float(rf.predict_proba(x)[0, 1]) if chosen_model == "random_forest" else float(lr.predict_proba(x)[0, 1])
        fc = pd.read_csv(S.DATA_RAW / "hydro" / f"{sid}_forecast.csv", parse_dates=["date"])
        fc_future = fc[fc["date"] > row["date"]].head(S.HORIZON_DAYS)
        fc_max = float(fc_future["discharge_max"].max()) if len(fc_future) else float("nan")
        th = thresholds[sid]
        if prob >= chosen_thr and fc_max >= th["awas"]:
            level, why = "AWAS", "model + prakiraan GloFAS sepakat di atas ambang awas"
        elif prob >= chosen_thr:
            level, why = "SIAGA", "model memprediksi ambang siaga terlewati"
        elif fc_max >= th["siaga"]:
            level, why = "SIAGA", "prakiraan GloFAS melewati ambang siaga (tanpa dukungan model)"
        elif fc_max >= th["waspada"]:
            level, why = "WASPADA", "prakiraan mendekati ambang waspada"
        else:
            level, why = "NORMAL", "di bawah ambang"
        latest_rows.append({
            "station_id": sid, "name": row["station_name"],
            "as_of_date": str(pd.Timestamp(row["date"]).date()),
            "q_current": round(float(row["q"]), 1),
            "q_ratio": round(float(row["q_ratio"]), 3),
            "probability_3d": round(prob, 4),
            "forecast_max_3d": round(fc_max, 1) if fc_max == fc_max else None,
            "level": level, "reason": why,
            "thresholds": {k: round(v, 1) for k, v in th.items() if k != "n_train_days"},
        })

    result = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "protocol": {
            "split": "kronologis 70/15/15 per tanggal",
            "purge_days": S.PURGE_DAYS,
            "horizon_days": S.HORIZON_DAYS,
            "threshold_percentile_siaga": S.THRESHOLD_PERCENTILES["siaga"],
            "cost_fp": S.COST_FP, "cost_fn": S.COST_FN,
            "seed": S.RANDOM_SEED,
        },
        "date_ranges": split["ranges"],
        "n_rows": {"train": len(tr), "val": len(va), "test": len(te)},
        "prevalence": {
            "train": round(float(ytr.mean()), 4),
            "val": round(float(yva.mean()), 4),
            "test": round(float(yte.mean()), 4),
        },
        "station_thresholds": thresholds,
        "validation_candidates": candidates,
        "selected": {"model": chosen_model, "threshold": chosen_thr,
                     "val": metrics(yva, p_va, chosen_thr),
                     "test": metrics(yte, p_te, chosen_thr)},
        "table_b1_test": table,
        "baseline_test": base_metrics_te,
        "per_station_test": per_station,
        "feature_importance_top20": [{"feature": f, "importance": round(float(v), 4)} for f, v in imp],
        "latest_predictions": latest_rows,
        "features": feats,
        "notes": [
            "Ambang Q90 dihitung hanya dari periode latih untuk mencegah kebocoran.",
            "Label memakai max debit H+1..H+3; baris 3 hari terakhir tidak dipakai untuk latih/uji.",
            "Data uji adalah periode paling akhir, bukan acak — performa mencerminkan kondisi masa depan.",
            "GloFAS beresolusi ±5 km sehingga dua stasiun berdekatan dapat memiliki hidrograf hampir identik.",
        ],
    }

    S.ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (S.ARTIFACTS / "thresholds.json").write_text(json.dumps(thresholds, indent=2), encoding="utf-8")
    (S.ARTIFACTS / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    joblib.dump({"model": rf if chosen_model == "random_forest" else lr,
                 "model_name": chosen_model, "features": feats,
                 "threshold": chosen_thr, "station_thresholds": thresholds},
                S.MODEL_FILE)

    # ringkasan konsol
    print("Split:", split["ranges"])
    print("Prevalence:", result["prevalence"])
    print("Terpilih:", chosen_model, "@", chosen_thr, "-> test:", result["selected"]["test"])
    print("\nTabel B1 (test):")
    for r in table:
        print(f"  {r['model']:22s} thr={r['threshold']:.2f} TP={r['tp']:4d} FP={r['fp']:4d} "
              f"FN={r['fn']:4d} TN={r['tn']:5d} P={r['precision']:.3f} R={r['recall']:.3f} "
              f"F1={r['f1']:.3f} cost={r['cost']:.0f}")
    print("\nPrediksi terbaru:")
    for r in latest_rows:
        print(f"  {r['name']:18s} P={r['probability_3d']:.3f} fc_max={r['forecast_max_3d']} -> {r['level']}")
    return result


if __name__ == "__main__":
    main()
