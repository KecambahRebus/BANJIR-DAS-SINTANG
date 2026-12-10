"""Ambil geometri & fasilitas nyata dari OpenStreetMap (Overpass + Nominatim).

Semua hasil di-cache ke data/raw/osm/ beserta metadata atribusi ODbL.
Jika Overpass sedang sibuk, skrip tetap menyelesaikan sumber lain dan
melaporkan sumber yang gagal (dashboard akan memakai cache/fallback).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.ingest import http_util as H  # noqa: E402

OUT = H.ensure_dir(S.DATA_RAW / "osm")
_lon0, _lat0, _lon1, _lat1 = S.STUDY_BBOX
BBOX = f"{_lat0},{_lon0},{_lat1},{_lon1}"  # Overpass: south,west,north,east
ATTR = "© OpenStreetMap contributors (ODbL 1.0) — via Overpass/Nominatim"

QUERIES = {
    "river": f'[out:json][timeout:150];way["waterway"="river"]["name"~"Kapuas",i]({BBOX});out geom;',
    "places": f'[out:json][timeout:150];node["place"~"^(city|town|village|hamlet)$"]({BBOX});out;',
    "facilities": (f'[out:json][timeout:150];'
                   f'node["amenity"~"^(hospital|clinic|doctors|school|police|fire_station)$"]({BBOX});out;'),
}


def run() -> dict:
    report = {}
    for name, q in QUERIES.items():
        try:
            print(f"[osm] {name} ...", flush=True)
            j = H.overpass(q)
            H.save_json(OUT / f"{name}.json", j, source=f"OpenStreetMap Overpass ({name})",
                        url=S.OVERPASS_URL, attribution=ATTR,
                        extra={"license": "ODbL-1.0", "bbox": S.STUDY_BBOX,
                               "elements": len(j.get("elements", []))})
            report[name] = {"ok": True, "n": len(j.get("elements", []))}
            print(f"[osm] {name}: {report[name]['n']} elemen", flush=True)
        except Exception as e:  # noqa: BLE001
            report[name] = {"ok": False, "error": str(e)[:200]}
            print(f"[osm] {name} GAGAL: {e}", flush=True)
        time.sleep(3)

    # Rumah sakit utama (way, tidak muncul pada query node) via Nominatim
    try:
        j = H.get_json(S.NOMINATIM_URL, params={
            "q": "rumah sakit Sintang Kalimantan Barat", "format": "json",
            "limit": 5, "addressdetails": 0,
        })
        H.save_json(OUT / "hospital_nominatim.json", j, source="OpenStreetMap Nominatim",
                    url=S.NOMINATIM_URL, attribution=ATTR, extra={"license": "ODbL-1.0"})
        report["hospital_nominatim"] = {"ok": True, "n": len(j)}
    except Exception as e:  # noqa: BLE001
        report["hospital_nominatim"] = {"ok": False, "error": str(e)[:200]}

    (OUT / "fetch_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
