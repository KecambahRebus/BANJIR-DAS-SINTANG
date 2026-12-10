-- Skema runtime prototipe (DuckDB Spatial).
-- Padanan PostGIS ada di db/postgis/schema.sql (deliverable).
-- Semua waktu disimpan UTC (timestamptz); tampilan WIB dilakukan di API/dashboard.

CREATE TABLE IF NOT EXISTS stations (
    station_id      VARCHAR PRIMARY KEY,
    name            VARCHAR NOT NULL,
    short           VARCHAR,
    lat             DOUBLE,
    lon             DOUBLE,
    kecamatan       VARCHAR,
    nearest_village VARCHAR,
    geom            GEOMETRY,
    q_waspada       DOUBLE,
    q_siaga         DOUBLE,
    q_awas          DOUBLE,
    wl_waspada      DOUBLE,
    wl_siaga        DOUBLE,
    wl_awas         DOUBLE,
    source          VARCHAR
);

CREATE TABLE IF NOT EXISTS readings (
    msg_id          VARCHAR PRIMARY KEY,   -- idempotensi
    station_id      VARCHAR NOT NULL,
    ts_utc          TIMESTAMPTZ NOT NULL,
    seq             BIGINT,
    water_level_m   DOUBLE,
    discharge_m3s   DOUBLE,
    battery_pct     DOUBLE,
    rssi_dbm        DOUBLE,
    source          VARCHAR,               -- SIMULASI (node) | GloFAS (nyata)
    received_at     TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id        VARCHAR PRIMARY KEY,
    station_id      VARCHAR,
    level           VARCHAR NOT NULL,      -- WASPADA | SIAGA | AWAS
    headline        VARCHAR,
    area_desc       VARCHAR,
    certainty       VARCHAR,
    instruction     VARCHAR,
    valid_from      TIMESTAMPTZ,
    valid_until     TIMESTAMPTZ,
    probability     DOUBLE,
    created_at      TIMESTAMPTZ,
    sim_label       VARCHAR,
    source          VARCHAR                -- node (lokal) | forecast (model)
);

CREATE TABLE IF NOT EXISTS villages (
    village_id      VARCHAR PRIMARY KEY,
    name            VARCHAR,
    lat             DOUBLE,
    lon             DOUBLE,
    geom            GEOMETRY,
    boundary_source VARCHAR,
    station_id      VARCHAR
);

CREATE TABLE IF NOT EXISTS facilities (
    facility_id     VARCHAR PRIMARY KEY,
    name            VARCHAR,
    type            VARCHAR,
    type_label      VARCHAR,
    critical        BOOLEAN,
    lat             DOUBLE,
    lon             DOUBLE,
    geom            GEOMETRY,
    source          VARCHAR
);

CREATE TABLE IF NOT EXISTS flood_zones (
    zone_id         VARCHAR PRIMARY KEY,
    level           VARCHAR,
    scenario_width_m DOUBLE,
    geom            GEOMETRY,
    label           VARCHAR
);

CREATE TABLE IF NOT EXISTS river (
    id              VARCHAR PRIMARY KEY,
    name            VARCHAR,
    geom            GEOMETRY
);

CREATE TABLE IF NOT EXISTS kabupaten (
    id              VARCHAR PRIMARY KEY,
    name            VARCHAR,
    geom            GEOMETRY
);

CREATE TABLE IF NOT EXISTS model_predictions (
    station_id      VARCHAR,
    generated_at    TIMESTAMPTZ,
    as_of_date      DATE,
    probability_3d  DOUBLE,
    forecast_max_3d DOUBLE,
    level           VARCHAR,
    reason          VARCHAR,
    model_name      VARCHAR,
    threshold       DOUBLE
);

CREATE TABLE IF NOT EXISTS source_status (
    source          VARCHAR PRIMARY KEY,
    status          VARCHAR,               -- ok | stale | error
    last_success_utc TIMESTAMPTZ,
    last_error      VARCHAR,
    latency_ms      DOUBLE,
    records         BIGINT,
    attribution     VARCHAR,
    url             VARCHAR
);

CREATE TABLE IF NOT EXISTS gateway_stats (
    key             VARCHAR PRIMARY KEY,
    value           VARCHAR
);

CREATE TABLE IF NOT EXISTS gateway_received (
    msg_id          VARCHAR PRIMARY KEY,
    kind            VARCHAR,
    priority        INTEGER,
    station_id      VARCHAR,
    received_at     TIMESTAMPTZ,
    recv_order      BIGINT
);

CREATE TABLE IF NOT EXISTS app_meta (
    key             VARCHAR PRIMARY KEY,
    value           VARCHAR
);

-- indeks
CREATE INDEX IF NOT EXISTS idx_readings_station_ts ON readings(station_id, ts_utc);
CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts_utc);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at);
CREATE INDEX IF NOT EXISTS idx_predictions_station ON model_predictions(station_id);
CREATE INDEX IF NOT EXISTS idx_villages_geom ON villages USING RTREE (geom);
CREATE INDEX IF NOT EXISTS idx_facilities_geom ON facilities USING RTREE (geom);
CREATE INDEX IF NOT EXISTS idx_flood_geom ON flood_zones USING RTREE (geom);
