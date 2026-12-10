"""Ambil prakiraan cuaca per desa dari BMKG (API publik) + batas kabupaten."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.ingest import http_util as H  # noqa: E402

OUT = H.ensure_dir(S.DATA_RAW / "bmkg")
BMKG_ATTR = "Badan Meteorologi, Klimatologi, dan Geofisika (BMKG) — data.bmkg.go.id"


def fetch_bmkg() -> dict:
    j = H.get_json(S.BMKG_URL, params={"adm4": S.BMKG_ADM4}, tries=4)
    H.save_json(OUT / "prakiraan_sintang.json", j, source="BMKG prakiraan-cuaca",
                url=S.BMKG_URL, attribution=BMKG_ATTR,
                extra={"license": "Data publik BMKG", "adm4": S.BMKG_ADM4})
    loc = (j.get("data") or [{}])[0].get("lokasi", {})
    print("[bmkg] lokasi:", loc.get("desa"), loc.get("kecamatan"), loc.get("kotkab"))
    return j


def fetch_boundary() -> dict:
    idx = H.get_json(S.GEOBOUNDARIES_ADM2, tries=4)
    url = idx["simplifiedGeometryGeoJSON"]
    gj = H.get_json(url, tries=4, timeout=180)
    feats = gj.get("features", [])
    picked = [f for f in feats if str(f["properties"].get("shapeName", "")).lower() == "sintang"]
    if not picked:
        names = sorted({f["properties"].get("shapeName") for f in feats})
        raise RuntimeError(f"Sintang tidak ditemukan. Contoh: {names[:10]}")
    out = {"type": "FeatureCollection", "features": picked}
    H.save_json(
        OUT / "kabupaten_sintang.geojson", out,
        source="geoBoundaries ADM2 Indonesia", url=url,
        attribution="geoBoundaries (CC BY 4.0) — batas administratif",
        extra={"license": "CC-BY-4.0", "boundarySource": idx.get("boundarySource")},
    )
    print(f"[boundary] Sintang: {len(picked)} fitur, properti={list(picked[0]['properties'].keys())[:8]}")
    return out


if __name__ == "__main__":
    report = {}
    for name, fn in [("bmkg", fetch_bmkg), ("boundary", fetch_boundary)]:
        try:
            fn()
            report[name] = "ok"
        except Exception as e:  # noqa: BLE001
            print(f"[{name}] GAGAL: {e}")
            report[name] = f"error: {e}"
    print(json.dumps(report, indent=2))
