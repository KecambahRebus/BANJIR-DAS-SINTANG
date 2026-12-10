-- SIGAP KAPUAS — schema runtime Supabase PostgreSQL + PostGIS.
-- Dibuat di schema terpisah `kapuas`, tidak menyentuh tabel public milik tim.
-- Semua timestamp disimpan UTC (timestamptz); tampilan WIB di API/dashboard.
-- Semua geometri SRID 4326. Indeks spasial GiST. Tanpa DROP/RENAME.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS kapuas;

SET search_path TO kapuas, public;
SET timezone = 'UTC';

CREATE TABLE IF NOT EXISTS kapuas.stations (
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

CREATE TABLE IF NOT EXISTS kapuas.readings (
    msg_id          text PRIMARY KEY,
    station_id      text NOT NULL,
    ts_utc          timestamptz NOT NULL,
    seq             bigint,
    water_level_m   double precision,
    discharge_m3s   double precision,
    battery_pct     double precision,
    rssi_dbm        double precision,
    source          text,
    received_at     timestamptz
);

CREATE TABLE IF NOT EXISTS kapuas.alerts (
    alert_id        text PRIMARY KEY,
    station_id      text,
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
    source          text
);

CREATE TABLE IF NOT EXISTS kapuas.villages (
    village_id      text PRIMARY KEY,
    name            text,
    lat             double precision,
    lon             double precision,
    geom            geometry(Geometry, 4326),
    boundary_source text,
    station_id      text
);

CREATE TABLE IF NOT EXISTS kapuas.facilities (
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

CREATE TABLE IF NOT EXISTS kapuas.flood_zones (
    zone_id          text PRIMARY KEY,
    level            text,
    scenario_width_m double precision,
    geom             geometry(Geometry, 4326),
    label            text
);

CREATE TABLE IF NOT EXISTS kapuas.river (
    id              text PRIMARY KEY,
    name            text,
    geom            geometry(Geometry, 4326)
);

CREATE TABLE IF NOT EXISTS kapuas.kabupaten (
    id              text PRIMARY KEY,
    name            text,
    geom            geometry(Geometry, 4326)
);

CREATE TABLE IF NOT EXISTS kapuas.model_predictions (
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

CREATE TABLE IF NOT EXISTS kapuas.source_status (
    source           text PRIMARY KEY,
    status           text,
    last_success_utc timestamptz,
    last_error       text,
    latency_ms       double precision,
    records          bigint,
    attribution      text,
    url              text
);

CREATE TABLE IF NOT EXISTS kapuas.gateway_stats (
    key   text PRIMARY KEY,
    value text
);

CREATE TABLE IF NOT EXISTS kapuas.gateway_received (
    msg_id      text PRIMARY KEY,
    kind        text,
    priority    integer,
    station_id  text,
    received_at timestamptz,
    recv_order  bigint
);

CREATE TABLE IF NOT EXISTS kapuas.app_meta (
    key   text PRIMARY KEY,
    value text
);

-- Prakiraan debit harian (GloFAS) dan artefak sumber lain.
-- Tujuannya agar dashboard 100% membaca dari database, bukan file lokal.
CREATE TABLE IF NOT EXISTS kapuas.forecast_daily (
    station_id     text NOT NULL,
    date           date NOT NULL,
    discharge_m3s  double precision,
    discharge_mean double precision,
    discharge_max  double precision,
    kind           text,
    loaded_at      timestamptz DEFAULT now(),
    PRIMARY KEY (station_id, date)
);

CREATE TABLE IF NOT EXISTS kapuas.artifacts (
    name       text PRIMARY KEY,
    payload    jsonb,
    updated_at timestamptz DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kapuas_readings_station_ts ON kapuas.readings (station_id, ts_utc);
CREATE INDEX IF NOT EXISTS idx_kapuas_readings_ts         ON kapuas.readings (ts_utc);
CREATE INDEX IF NOT EXISTS idx_kapuas_alerts_created      ON kapuas.alerts (created_at);
CREATE INDEX IF NOT EXISTS idx_kapuas_predictions_station ON kapuas.model_predictions (station_id);
CREATE INDEX IF NOT EXISTS idx_kapuas_forecast_station    ON kapuas.forecast_daily (station_id, date);

CREATE INDEX IF NOT EXISTS idx_kapuas_villages_geom   ON kapuas.villages    USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kapuas_facilities_geom ON kapuas.facilities  USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kapuas_flood_geom      ON kapuas.flood_zones USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kapuas_facilities_geog ON kapuas.facilities  USING GIST ((geom::geography));
CREATE INDEX IF NOT EXISTS idx_kapuas_flood_geog      ON kapuas.flood_zones USING GIST ((geom::geography));
CREATE INDEX IF NOT EXISTS idx_kapuas_river_geom      ON kapuas.river       USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kapuas_kabupaten_geom  ON kapuas.kabupaten   USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kapuas_stations_geom   ON kapuas.stations    USING GIST (geom);
