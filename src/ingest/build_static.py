"""Bangun layer spasial statis dari data nyata + skenario genangan berlabel SIMULASI.

Output (data/processed/static/):
  stations.geojson, villages.geojson, facilities.geojson, river.geojson,
  kabupaten.geojson, flood_waspada.geojson, flood_siaga.geojson, flood_awas.geojson

Kejujuran data:
  - Batas kabupaten: geoBoundaries (nyata)
  - Geometri sungai, nama & titik desa, fasilitas: OpenStreetMap (nyata)
  - Poligon desa: Voronoi dari titik desa OSM  -> SIMULASI
  - Poligon genangan: buffer sungai per skenario -> SIMULASI
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import shapely
from shapely.geometry import (GeometryCollection, LineString, MultiLineString,
                              MultiPoint, MultiPolygon, Point, Polygon, mapping, shape)
from shapely.ops import nearest_points, transform, unary_union, voronoi_diagram
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402

RAW = S.DATA_RAW
OUT = S.DATA_PROCESSED / "static"
OUT.mkdir(parents=True, exist_ok=True)

TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32749", always_xy=True)  # UTM 49S
TO_WGS = Transformer.from_crs("EPSG:32749", "EPSG:4326", always_xy=True)


def load_geojson(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def to_utm(geom):
    return transform(TO_UTM.transform, geom)


def to_wgs(geom):
    return transform(TO_WGS.transform, geom)


def only_polygons(geom):
    """Ambil komponen poligon saja dari hasil union."""
    if geom.is_empty:
        return geom
    if isinstance(geom, Polygon):
        return geom
    if isinstance(geom, MultiPolygon):
        return geom
    if isinstance(geom, GeometryCollection):
        polys = [g for g in geom.geoms if isinstance(g, (Polygon, MultiPolygon))]
        return unary_union(polys) if polys else Polygon()
    return Polygon()


def make_kabupaten() -> Polygon:
    gj = load_geojson(RAW / "bmkg" / "kabupaten_sintang.geojson")
    geom = unary_union([shape(f["geometry"]) for f in gj["features"]])
    return only_polygons(geom)


def make_river() -> LineString | MultiLineString:
    gj = load_geojson(RAW / "osm" / "river.json")
    lines = []
    for e in gj["elements"]:
        pts = [(p["lon"], p["lat"]) for p in e.get("geometry", [])]
        if len(pts) >= 2:
            lines.append(LineString(pts))
    return unary_union(lines)


def make_stations(river) -> list[dict]:
    out = []
    for st in S.STATIONS:
        p = Point(st["lon"], st["lat"])
        snapped = nearest_points(river, p)[0]
        out.append({**st, "lon": round(snapped.x, 6), "lat": round(snapped.y, 6)})
    return out


def load_places() -> list[dict]:
    gj = load_geojson(RAW / "osm" / "places.json")
    rows = []
    seen = set()
    for e in gj["elements"]:
        t = e.get("tags", {})
        if "lat" not in e or not t.get("name"):
            continue
        key = (t["name"].strip().lower(), round(e["lat"], 4), round(e["lon"], 4))
        if key in seen:
            continue
        seen.add(key)
        rows.append({"name": t["name"].strip(), "place": t.get("place"),
                     "lat": e["lat"], "lon": e["lon"]})
    return rows


def make_villages(places: list[dict], kab: Polygon, river) -> list[dict]:
    """Voronoi dari titik desa nyata, dipotong batas kabupaten & koridor sungai."""
    lon0, lat0, lon1, lat1 = S.STUDY_BBOX
    corridor = shape({
        "type": "Polygon",
        "coordinates": [[[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]],
    })
    river_utm = to_utm(river)
    picked = []
    for p in places:
        if p["place"] not in ("village", "town", "city"):
            continue
        pt = Point(p["lon"], p["lat"])
        if not kab.contains(pt) and not kab.buffer(0.001).contains(pt):
            continue
        if to_utm(pt).distance(river_utm) > 12_000:   # hanya desa dekat sungai
            continue
        picked.append(p)

    # dedupe nama
    uniq = {}
    for p in picked:
        uniq.setdefault(p["name"].lower(), p)
    picked = list(uniq.values())
    if len(picked) < 3:
        raise RuntimeError("Titik desa terlalu sedikit untuk Voronoi")

    pts = MultiPoint([(p["lon"], p["lat"]) for p in picked])
    clip = only_polygons(kab.intersection(corridor))
    cells = voronoi_diagram(pts, envelope=clip.envelope.buffer(0.05), edges=False)
    out = []
    for p in picked:
        pt = Point(p["lon"], p["lat"])
        cell = None
        for g in cells.geoms:
            if g.contains(pt) or g.distance(pt) < 1e-9:
                cell = g
                break
        if cell is None:
            cell = pt.buffer(0.01)
        poly = only_polygons(cell.intersection(clip))
        if poly.is_empty:
            poly = only_polygons(cell.intersection(kab))
        if poly.is_empty:
            continue
        out.append({
            "id": f"DS-{len(out)+1:03d}",
            "name": p["name"],
            "place": p["place"],
            "lat": p["lat"], "lon": p["lon"],
            "boundary_source": "SIMULASI — Voronoi dari titik desa OSM",
            "geometry": poly,
        })
    return out


def organic_flood(river, kab: Polygon, width_m: float, seed_phase: float) -> Polygon:
    """Buffer sungai dengan lebar bervariasi -> poligon genangan skenario (SIMULASI)."""
    line = to_utm(river)
    total = line.length
    step = 250.0
    circles = []
    n = max(2, int(total // step))
    for i in range(n + 1):
        d = min(total, i * step)
        pt = line.interpolate(d)
        # variasi halus + variasi lokal, deterministik
        w = width_m * (0.72 + 0.28 * math.sin(i * 0.21 + seed_phase)
                       + 0.12 * math.sin(i * 0.83 + seed_phase * 2.1))
        w = max(80.0, w)
        circles.append(pt.buffer(w, quad_segs=12))
    poly = unary_union(circles)
    poly = only_polygons(to_wgs(poly).intersection(kab))
    return poly


def make_facilities(kab: Polygon) -> list[dict]:
    type_label = {
        "hospital": "Rumah Sakit", "clinic": "Puskesmas/Klinik",
        "doctors": "Praktik Dokter", "school": "Sekolah",
        "police": "Kantor Polisi", "fire_station": "Pemadam Kebakaran",
    }
    critical = {"hospital", "clinic", "doctors", "fire_station", "police"}
    out, seen = [], set()

    def add(name, amenity, lat, lon, src):
        key = (round(lat, 5), round(lon, 5))
        if key in seen:
            return
        seen.add(key)
        out.append({
            "id": f"FAS-{len(out)+1:03d}",
            "name": name or type_label.get(amenity, "Fasilitas"),
            "type": amenity,
            "type_label": type_label.get(amenity, amenity),
            "critical": amenity in critical,
            "lat": lat, "lon": lon,
            "source": src,
        })

    gj = load_geojson(RAW / "osm" / "facilities.json")
    for e in gj["elements"]:
        t = e.get("tags", {})
        if "lat" not in e:
            continue
        add(t.get("name"), t.get("amenity"), e["lat"], e["lon"], "OpenStreetMap")
    hosp = load_geojson(RAW / "osm" / "hospital_nominatim.json")
    for h in hosp:
        add(h.get("display_name", "").split(",")[0], "hospital",
            float(h["lat"]), float(h["lon"]), "OpenStreetMap/Nominatim")
    return [f for f in out if kab.buffer(0.01).contains(Point(f["lon"], f["lat"]))]


def fc(features: list[dict], meta: dict) -> dict:
    return {"type": "FeatureCollection",
            "metadata": meta,
            "features": features}


def feat(props: dict, geom) -> dict:
    return {"type": "Feature", "properties": props, "geometry": mapping(geom)}


def main() -> dict:
    kab = make_kabupaten()
    river_full = make_river()
    lon0, lat0, lon1, lat1 = S.STUDY_BBOX
    corridor = shape({
        "type": "Polygon",
        "coordinates": [[[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]],
    })
    river = river_full.intersection(corridor.buffer(0.01))
    stations = make_stations(river)
    places = load_places()
    villages = make_villages(places, kab, river)
    facilities = make_facilities(kab)

    # stasiun -> desa terdekat (untuk label alert)
    for st in stations:
        p = Point(st["lon"], st["lat"])
        nearest = min(villages, key=lambda v: p.distance(Point(v["lon"], v["lat"]))) if villages else None
        st["nearest_village"] = nearest["name"] if nearest else None

    # simpan
    fc_meta = {
        "kabupaten": {"source": "geoBoundaries ADM2 (CC BY 4.0)", "real": True},
        "river": {"source": "OpenStreetMap waterway=river (ODbL)", "real": True},
        "stations": {"source": "OpenStreetMap river geometry, snapped", "real": True},
        "villages": {"source": "Nama/titik desa OSM (ODbL); poligon Voronoi",
                     "real": False, "label": "SIMULASI"},
        "flood": {"source": "Buffer sungai per skenario debit", "real": False, "label": "SIMULASI"},
        "facilities": {"source": "OpenStreetMap amenity (ODbL)", "real": True},
    }

    (OUT / "kabupaten.geojson").write_text(json.dumps(fc(
        [feat({"name": "Kabupaten Sintang", "source": "geoBoundaries"}, kab)], fc_meta["kabupaten"]),
        ensure_ascii=False), encoding="utf-8")
    (OUT / "river.geojson").write_text(json.dumps(fc(
        [feat({"name": "Sungai Kapuas", "source": "OpenStreetMap"}, river)], fc_meta["river"]),
        ensure_ascii=False), encoding="utf-8")
    (OUT / "stations.geojson").write_text(json.dumps(fc(
        [feat(st, Point(st["lon"], st["lat"])) for st in stations], fc_meta["stations"]),
        ensure_ascii=False), encoding="utf-8")
    (OUT / "villages.geojson").write_text(json.dumps(fc(
        [feat({k: v for k, v in x.items() if k != "geometry"}, x["geometry"]) for x in villages],
        fc_meta["villages"]), ensure_ascii=False), encoding="utf-8")
    (OUT / "facilities.geojson").write_text(json.dumps(fc(
        [feat(f, Point(f["lon"], f["lat"])) for f in facilities], fc_meta["facilities"]),
        ensure_ascii=False), encoding="utf-8")

    flood_meta = []
    for level, width, phase in [("waspada", 300, 0.0), ("siaga", 750, 1.7), ("awas", 1500, 3.4)]:
        poly = organic_flood(river, kab, width, phase)
        meta = {"level": level, "scenario_width_m": width, "label": "SIMULASI",
                "description": f"Skenario genangan {level.upper()} — buffer sungai bervariasi (SIMULASI)"}
        (OUT / f"flood_{level}.geojson").write_text(json.dumps(fc(
            [feat({"level": level, "label": "SIMULASI", "scenario_width_m": width}, poly)], meta),
            ensure_ascii=False), encoding="utf-8")
        flood_meta.append({"level": level, "width_m": width, "area_km2": round(poly.area * 111.32 * 111.32 * math.cos(math.radians(0.15)), 2)})

    summary = {
        "kabupaten_area_deg2": round(kab.area, 6),
        "river_length_km": round(to_utm(river).length / 1000, 1),
        "n_stations": len(stations), "n_villages": len(villages),
        "n_facilities": len(facilities),
        "n_critical_facilities": sum(1 for f in facilities if f["critical"]),
        "flood_scenarios": flood_meta,
        "villages": [{"id": v["id"], "name": v["name"], "lat": v["lat"], "lon": v["lon"]} for v in villages],
        "stations": stations,
        "label_note": "Poligon desa & genangan = SIMULASI; titik/nama desa, sungai, fasilitas, batas kabupaten = nyata.",
    }
    (OUT / "static_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ["river_length_km", "n_stations", "n_villages",
                                              "n_facilities", "n_critical_facilities", "flood_scenarios"]},
                     indent=2, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    main()
