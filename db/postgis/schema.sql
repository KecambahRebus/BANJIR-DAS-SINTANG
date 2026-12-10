-- ============================================================================
-- SIGAP KAPUAS — Skema produksi PostgreSQL + PostGIS
-- ============================================================================
-- Runtime current memakai schema `kapuas` (lihat src/db/schema_supabase.sql).
-- Berkas ini template standalone PostgreSQL/PostGIS tanpa schema prefix `kapuas.`:
-- SRID 4326, indeks GiST, waktu disimpan UTC (timestamptz), tampilan WIB (UTC+7)
-- di API/dashboard. Untuk app current gunakan `python -m src.db.load`.
--
-- Jalankan:
--   createdb sigap_kapuas
--   psql -d sigap_kapuas -f db/postgis/schema.sql
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS postgis_raster;   -- opsional

-- Semua timestamp disimpan dalam UTC; kolom bertipe timestamptz.
SET timezone = 'UTC';

-- ---------------------------------------------------------------------------
-- Referensi stasiun
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stations (
    station_id      text PRIMARY KEY,
    name            text NOT NULL,
    short           text,
    lat             double precision,
    lon             double precision,
    kecamatan       text,
    nearest_village text,
    geom            geometry(Point, 4326),
    q_waspada       double precision,
    q_siaga         double precision,
    q_awas          double precision,
    wl_waspada      double precision,
    wl_siaga        double precision,
    wl_awas         double precision,
    source          text
);

-- ---------------------------------------------------------------------------
-- Telemetri (nyata: GloFAS; simulasi: node)
-- msg_id adalah kunci idempotensi end-to-end.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS readings (
    msg_id          text PRIMARY KEY,
    station_id      text NOT NULL REFERENCES stations(station_id),
    ts_utc          timestamptz NOT NULL,
    seq             bigint,
    water_level_m   double precision,
    discharge_m3s   double precision,
    battery_pct     double precision,
    rssi_dbm        double precision,
    source          text,          -- 'SIMULASI (node)' | 'GloFAS (nyata)'
    received_at     timestamptz
);

-- ---------------------------------------------------------------------------
-- Peringatan (format CAP-like, 3 tingkat)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alerts (
    alert_id        text PRIMARY KEY,
    station_id      text REFERENCES stations(station_id),
    level           text NOT NULL CHECK (level IN ('WASPADA','SIAGA','AWAS')),
    headline        text,
    area_desc       text,
    certainty       text,
    instruction     text,
    valid_from      timestamptz,
    valid_until     timestamptz,
    probability     double precision,
    created_at      timestamptz,
    sim_label       text,
    source          text           -- 'node-lokal' | 'forecast'
);

-- ---------------------------------------------------------------------------
-- Layer spasial
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS villages (
    village_id      text PRIMARY KEY,
    name            text,
    lat             double precision,
    lon             double precision,
    geom            geometry(Polygon, 4326),
    boundary_source text,
    station_id      text
);

CREATE TABLE IF NOT EXISTS facilities (
    facility_id     text PRIMARY KEY,
    name            text,
    type            text,
    type_label      text,
    critical        boolean,
    lat             double precision,
    lon             double precision,
    geom            geometry(Point, 4326),
    source          text
);

CREATE TABLE IF NOT EXISTS flood_zones (
    zone_id          text PRIMARY KEY,
    level            text,
    scenario_width_m double precision,
    geom             geometry(Polygon, 4326),
    label            text
);

CREATE TABLE IF NOT EXISTS river (
    id              text PRIMARY KEY,
    name            text,
    geom            geometry(LineString, 4326)
);

CREATE TABLE IF NOT EXISTS kabupaten (
    id              text PRIMARY KEY,
    name            text,
    geom            geometry(Polygon, 4326)
);

-- ---------------------------------------------------------------------------
-- Luaran model & status sumber
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS model_predictions (
    station_id      text,
    generated_at    timestamptz,
    as_of_date      date,
    probability_3d  double precision,
    forecast_max_3d double precision,
    level           text,
    reason          text,
    model_name      text,
    threshold       double precision
);

CREATE TABLE IF NOT EXISTS source_status (
    source           text PRIMARY KEY,
    status           text,          -- ok | stale | error
    last_success_utc timestamptz,
    last_error       text,
    latency_ms       double precision,
    records          bigint,
    attribution      text,
    url              text
);

-- ---------------------------------------------------------------------------
-- Indeks
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_readings_station_ts ON readings (station_id, ts_utc);
CREATE INDEX IF NOT EXISTS idx_readings_ts         ON readings (ts_utc);
CREATE INDEX IF NOT EXISTS idx_alerts_created      ON alerts (created_at);
CREATE INDEX IF NOT EXISTS idx_predictions_station ON model_predictions (station_id);

-- Indeks spasial GiST (R-Tree di PostGIS)
CREATE INDEX IF NOT EXISTS idx_villages_geom   ON villages    USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_facilities_geom ON facilities  USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_flood_geom      ON flood_zones USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_river_geom      ON river       USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kabupaten_geom  ON kabupaten   USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_stations_geom   ON stations    USING GIST (geom);

-- Catatan:
--  * Semua geometri SRID 4326 (WGS84).
--  * Kueri berbasis meter memakai geography (ST_DWithin(geography,...))
--    atau ST_Transform ke UTM 49S (EPSG:32749) untuk akurasi metrik.
--  * Waktu disimpan UTC; API mengonversi ke Asia/Jakarta (WIB) saat tampil.
