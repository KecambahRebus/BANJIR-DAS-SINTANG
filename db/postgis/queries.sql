-- ============================================================================
-- SIGAP KAPUAS — Tiga kueri spasial inti (PostGIS, produksi)
-- ============================================================================
-- Padanan current ada di src/db/queries.py. Di sini memakai PostGIS murni:
--   ST_DWithin  (geography)  -> jarak meter di permukaan bumi
--   ST_Intersects            -> desa ∩ genangan
--   ST_Buffer   (geography)  -> zona waspada 2 km
-- Parameter skenario: level ∈ ('waspada','siaga','awas').
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1) ST_Intersects — desa terdampak genangan + luas tergenang (hektar)
--    Dipakai untuk panel "desa terdampak" dan skor prioritas.
-- ---------------------------------------------------------------------------
SELECT v.village_id,
       v.name,
       v.station_id,
       ROUND((ST_Area(ST_Intersection(v.geom, z.geom)::geography) / 10000.0)::numeric, 1)
           AS flooded_ha,
       ROUND((ST_Area(v.geom::geography) / 10000.0)::numeric, 1) AS area_ha
FROM   villages v
JOIN   flood_zones z ON ST_Intersects(v.geom, z.geom)
WHERE  z.level = 'siaga'
ORDER  BY flooded_ha DESC, v.name;

-- ---------------------------------------------------------------------------
-- 2) ST_DWithin — fasilitas dalam 3 km dari genangan
--    geography membuat jarak dihitung dalam meter, bukan derajat.
-- ---------------------------------------------------------------------------
SELECT f.facility_id,
       f.name,
       f.type_label,
       f.critical,
       ROUND(ST_Distance(f.geom::geography, z.geom::geography)::numeric, 0) AS distance_m
FROM   facilities f
JOIN   flood_zones z ON z.level = 'siaga'
WHERE  ST_DWithin(f.geom::geography, z.geom::geography, 3000)
ORDER  BY f.critical DESC, distance_m;

-- ---------------------------------------------------------------------------
-- 3) ST_Buffer — zona waspada 2 km di sekitar genangan + hitung objek di dalamnya
--    Buffer memakai geography agar radius benar-benar 2000 m.
-- ---------------------------------------------------------------------------
WITH z AS (
    SELECT ST_Buffer(geom::geography, 2000)::geometry AS geom
    FROM   flood_zones
    WHERE  level = 'siaga'
)
SELECT ST_AsGeoJSON(z.geom) AS geojson,
       (SELECT count(*) FROM villages   v WHERE ST_Intersects(v.geom, z.geom)) AS n_villages,
       (SELECT count(*) FROM facilities f WHERE ST_Intersects(f.geom, z.geom)) AS n_facilities,
       (SELECT count(*) FROM stations   s WHERE ST_Intersects(s.geom, z.geom)) AS n_stations
FROM   z;

-- ---------------------------------------------------------------------------
-- Bukti indeks GiST: rencana eksekusi harus memuat "Index Scan using ..._geom"
-- ---------------------------------------------------------------------------
EXPLAIN (ANALYZE, BUFFERS)
SELECT v.name
FROM   villages v
JOIN   flood_zones z ON ST_Intersects(v.geom, z.geom)
WHERE  z.level = 'siaga';

-- ---------------------------------------------------------------------------
-- Versi alternatif metrik memakai UTM 49S (EPSG:32749) bila tidak ingin
-- geography (mis. untuk buffer dengan satuan pasti di bidang proyeksi):
-- ---------------------------------------------------------------------------
-- SELECT f.name,
--        ST_Distance(ST_Transform(f.geom, 32749), ST_Transform(z.geom, 32749)) AS distance_m
-- FROM   facilities f, flood_zones z
-- WHERE  z.level = 'siaga'
--   AND  ST_Distance(ST_Transform(f.geom, 32749), ST_Transform(z.geom, 32749)) <= 3000;
