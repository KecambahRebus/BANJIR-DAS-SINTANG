"""Kueri spasial Command Center — Supabase PostgreSQL + PostGIS (SRID 4326).

Waktu UTC disimpan; tampilan WIB di API/dashboard. Semua query runtime membaca
schema `kapuas`, tidak memanggil API pihak ketiga dari browser.
"""
from __future__ import annotations

import copy
import json
import time
from functools import lru_cache

from src.db import db

LEVELS = ("waspada", "siaga", "awas")


def _check(level: str) -> str:
    level = level.lower()
    if level not in LEVELS:
        raise ValueError(f"level tidak valid: {level}")
    return level


def affected_villages(level: str = "siaga") -> list[dict]:
    level = _check(level)
    df = db.query_df(
        """
        SELECT v.village_id, v.name, v.station_id, v.lat, v.lon,
               ROUND((ST_Area(ST_Intersection(v.geom, z.geom)::geography) / 10000.0)::numeric, 1) AS flooded_ha,
               ROUND((ST_Area(v.geom::geography) / 10000.0)::numeric, 1) AS area_ha
        FROM villages v
        JOIN flood_zones z ON ST_Intersects(v.geom, z.geom)
        WHERE z.level = ?
        ORDER BY flooded_ha DESC, v.name
        """,
        [level],
    )
    return df.to_dict("records")


def facilities_within(level: str = "siaga", meters: int = 3000) -> list[dict]:
    level = _check(level)
    df = db.query_df(
        """
        SELECT f.facility_id, f.name, f.type_label, f.critical, f.lat, f.lon,
               ROUND((ST_Distance(f.geom::geography, z.geom::geography))::numeric, 0) AS distance_m
        FROM facilities f
        JOIN flood_zones z ON z.level = ?
        WHERE ST_DWithin(f.geom::geography, z.geom::geography, ?)
        ORDER BY f.critical DESC, distance_m
        """,
        [level, meters],
    )
    return df.to_dict("records")


def warning_zone(level: str = "siaga", buffer_m: int = 2000) -> dict:
    """Cache skenario statis; polygon per level tidak berubah sampai reload DB."""
    return copy.deepcopy(_warning_zone_cached(_check(level), int(buffer_m)))


@lru_cache(maxsize=32)
def _warning_zone_cached(level: str, buffer_m: int) -> dict:
    df = db.query_df(
        """
        WITH z AS (
            SELECT ST_Buffer(geom::geography, ?)::geometry AS geom
            FROM flood_zones WHERE level = ?
        )
        SELECT ST_AsGeoJSON(z.geom) AS geojson,
               (SELECT count(*) FROM villages v WHERE ST_Intersects(v.geom, z.geom)) AS n_villages,
               (SELECT count(*) FROM facilities f WHERE ST_Intersects(f.geom, z.geom)) AS n_facilities,
               (SELECT count(*) FROM stations s WHERE ST_Intersects(s.geom, z.geom)) AS n_stations
        FROM z
        """,
        [buffer_m, level],
    )
    if df.empty:
        return {"geojson": None, "n_villages": 0, "n_facilities": 0, "n_stations": 0}
    r = df.iloc[0].to_dict()
    r["geojson"] = json.loads(r["geojson"]) if r["geojson"] else None
    r["buffer_m"] = buffer_m
    return r


def priority_table(level: str = "siaga", meters: int = 3000) -> list[dict]:
    level = _check(level)
    df = db.query_df(
        """
        WITH affected AS (
            SELECT v.village_id, v.name, v.station_id,
                   ROUND((ST_Area(ST_Intersection(v.geom, z.geom)::geography) / 10000.0)::numeric, 1) AS flooded_ha
            FROM villages v
            JOIN flood_zones z ON ST_Intersects(v.geom, z.geom)
            WHERE z.level = ?
        ),
        fac AS (
            SELECT v.village_id,
                   count(*) AS n_facilities,
                   count(*) FILTER (WHERE f.critical) AS n_critical
            FROM villages v
            JOIN facilities f
              ON ST_DWithin(v.geom::geography, f.geom::geography, ?)
            GROUP BY v.village_id
        )
        SELECT a.village_id, a.name, a.station_id, a.flooded_ha,
               coalesce(f.n_facilities, 0) AS n_facilities,
               coalesce(f.n_critical, 0) AS n_critical,
               ROUND((a.flooded_ha + 15.0 * coalesce(f.n_critical, 0)
                     + 3.0 * coalesce(f.n_facilities, 0))::numeric, 1) AS priority_score
        FROM affected a LEFT JOIN fac f USING (village_id)
        ORDER BY priority_score DESC, a.flooded_ha DESC
        """,
        [level, meters],
    )
    return df.to_dict("records")


def layer_geojson(name: str, level: str = "siaga") -> dict:
    name = name.lower()
    if name == "villages":
        df = db.query_df(
            """
            SELECT village_id, name, station_id, boundary_source, ST_AsGeoJSON(geom) AS gj
            FROM villages ORDER BY name
            """
        )
        props = ["village_id", "name", "station_id", "boundary_source"]
    elif name == "facilities":
        df = db.query_df(
            """
            SELECT facility_id, name, type, type_label, critical, lat, lon, ST_AsGeoJSON(geom) AS gj
            FROM facilities ORDER BY critical DESC, name
            """
        )
        props = ["facility_id", "name", "type", "type_label", "critical", "lat", "lon"]
    elif name == "stations":
        df = db.query_df(
            """
            SELECT station_id, name, short, kecamatan, nearest_village,
                   q_siaga, wl_siaga, ST_AsGeoJSON(geom) AS gj
            FROM stations ORDER BY station_id
            """
        )
        props = ["station_id", "name", "short", "kecamatan", "nearest_village", "q_siaga", "wl_siaga"]
    elif name == "flood":
        level = _check(level)
        df = db.query_df(
            """
            SELECT zone_id, level, scenario_width_m, label, ST_AsGeoJSON(geom) AS gj
            FROM flood_zones WHERE level = ?
            """,
            [level],
        )
        props = ["zone_id", "level", "scenario_width_m", "label"]
    elif name == "river":
        df = db.query_df("SELECT id, name, ST_AsGeoJSON(geom) AS gj FROM river")
        props = ["id", "name"]
    elif name == "kabupaten":
        df = db.query_df("SELECT id, name, ST_AsGeoJSON(geom) AS gj FROM kabupaten")
        props = ["id", "name"]
    else:
        raise ValueError(f"layer tidak dikenal: {name}")

    features = []
    for _, r in df.iterrows():
        if not r["gj"]:
            continue
        features.append(
            {
                "type": "Feature",
                "properties": {p: (None if r[p] is None else r[p]) for p in props},
                "geometry": json.loads(r["gj"]),
            }
        )
    return {"type": "FeatureCollection", "features": features}


def spatial_bundle(level: str = "siaga") -> dict:
    return copy.deepcopy(_spatial_bundle_cached(_check(level)))


@lru_cache(maxsize=3)
def _spatial_bundle_cached(level: str) -> dict:
    villages = affected_villages(level)
    facilities = facilities_within(level, 3000)
    zone = warning_zone(level, 2000)
    priority = priority_table(level, 3000)
    return {
        "level": level,
        "villages_affected": len(villages),
        "villages": villages,
        "facilities_within_3km": len(facilities),
        "facilities": facilities,
        "warning_zone": zone,
        "priority": priority,
        "sim_label": "Poligon genangan & batas desa = SIMULASI; titik fasilitas/sungai = nyata",
    }


PROOFS = {
    "ST_Intersects — desa terdampak": """
        SELECT v.name FROM villages v, flood_zones z
        WHERE z.level = 'siaga' AND ST_Intersects(v.geom, z.geom)
    """,
    "ST_DWithin (geography, meter) — fasilitas ≤ 3 km": """
        SELECT f.name FROM facilities f, flood_zones z
        WHERE z.level = 'siaga'
          AND ST_DWithin(f.geom::geography, z.geom::geography, 3000)
    """,
    "ST_Buffer 2 km (geography, meter) + ST_Intersects — desa dalam zona": """
        SELECT v.name FROM villages v, (
            SELECT ST_Buffer(geom::geography, 2000)::geometry AS geom
            FROM flood_zones WHERE level = 'siaga'
        ) z
        WHERE ST_Intersects(v.geom, z.geom)
    """,
}


def proof() -> list[dict]:
    out = []
    for name, sql in PROOFS.items():
        sql = sql.strip()
        t0 = time.perf_counter()
        db.query_df(sql)
        ms = (time.perf_counter() - t0) * 1000
        plan_df = db.query_df("EXPLAIN " + sql)
        plan_lines = [str(v) for v in plan_df.iloc[:, 0].tolist()] if len(plan_df) else []
        text = "\n".join(plan_lines)
        lower = text.lower()
        index_used = (
            "index scan" in lower
            or "bitmap index scan" in lower
            or "index only scan" in lower
            or "rtree index scan" in lower
        )
        out.append(
            {
                "query": name,
                "ms": round(ms, 2),
                "index_used": index_used,
                "plan": text,
                "sql": " ".join(sql.split()),
            }
        )
    return out
