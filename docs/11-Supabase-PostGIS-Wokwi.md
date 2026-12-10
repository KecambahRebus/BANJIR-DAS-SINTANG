# 11 — Backend Supabase PostgreSQL + PostGIS + sync Wokwi

## Current runtime

- Backend FastAPI → **Supabase PostgreSQL + PostGIS**.
- `DATABASE_URL` environment variable; **jangan commit password**.
- Schema runtime terpisah `kapuas`; schema public existing teammate **tidak diubah**.
- Source `src/db/db.py`, schema `src/db/schema_supabase.sql`, loader `src/db/load.py`, query `src/db/queries.py`.
- **SRID 4326**, `timestamptz` UTC, tampilan WIB; **GiST**. Query `ST_DWithin`, `ST_Intersects`, `ST_Buffer`, `ST_Distance`, `ST_Buffer`, `ST_Transform`; `ST_DWithin(f.geom::geography, z.geom::geography, meters)`.
- Psycopg 3 + `ConnectionPool`. `PGPOOL_MAX=4`. Supabase session pooler max 15; gunakan **transaction pooler port 6543** jika tersedia.
- `DATABASE_URL` `postgresql://...@...:6543/postgres?sslmode=require`.

```powershell
$env:DATABASE_URL = "..."    # secret hanya di shell/secret manager
$env:PGPOOL_MAX = "4"
python -m src.db.load         # buat schema + load + clear HANYA kapuas
.\run_all.ps1 -NoNode
```

## Existing Supabase teammate + Wokwi

Source actual `public.simulated_telemetry`:
- `msg_id`, `node_id`, `water_level_cm`, `recorded_at`, `received_at`, `battery_pct`, `data_label='SIMULASI'`, `geom`, ...
- Node `POS-SINTANG-01`; target `STA-KPS-02` **Sintang**.
- `public.simulated_alert_results` currently `ALARM/NO_ALARM`, bukan `NORMAL/WASPADA/SIAGA/AWAS`.
- API membaca baris `node_id='POS-SINTANG-01'` dari `public.simulated_telemetry`, bukan tabel observasi GloFAS. Dalam mode **Node SIMULASI**, hanya Wokwi yang masuk ke status, KPI, tabel, dan marker; stasiun GloFAS serta node lokal tidak ditampilkan. Dalam mode **GloFAS**, marker Wokwi disembunyikan. `water_level_cm` dikonversi ke meter, `discharge_m3s` dan `rainfall_mm_per_hour` ditampilkan dari telemetri, `level_sensor` mempertahankan status `ALARM`/`NO_ALARM` dari `local_alarm_triggered` (status marker menjadi `ALARM`/`NORMAL`), dan koordinat diambil dari `geom`. Di mode Node, jika `received_at` lebih lama dari 120 detik, marker terakhir ditandai **Wokwi (lama)** dan status sumber bukan live. Ambang stasiun tidak tersedia dan tidak diestimasi.
- `public.ml_predictions` kosong pada inspeksi; schema `predicted_alert_level`, `alert_tier`, `flood_probability`, dll.
- `public.external_api_observations` dibaca read-only untuk GloFAS; tabel `public` tidak diubah oleh dashboard.

Adapter `src/ingest/sync_supabase_wokwi.py`:
```text
public.simulated_telemetry.water_level_cm / 100.0
    → kapuas.readings.water_level_m
public.simulated_telemetry.msg_id
    → kapuas.readings.msg_id = wokwi-<msg_id>
node_id POS-SINTANG-01 → station_id STA-KPS-02
recorded_at → ts_utc (adapter legacy; verify timestamps before freshness checks)
```
`ON CONFLICT(msg_id) DO NOTHING`; retry tidak duplikat. `discharge_m3s`, `rssi_dbm`, model GloFAS tetap terpisah.
Jika adapter opsional tetap diaktifkan, baris Wokwi yang tersalin ke `kapuas.readings` tidak ditampilkan lagi di bawah `STA-KPS-02`; dashboard memakai tabel `public` untuk marker dan histori Wokwi agar tidak menggandakan/mengatribusikan node ke stasiun yang salah.
Sampel yang diperiksa menunjukkan `recorded_at` dapat berada sekitar 7 jam di depan `received_at`; untuk data Wokwi langsung dashboard memakai `received_at` sebagai waktu observasi/penerimaan.

Run sync:
```powershell
python -m src.ingest.sync_supabase_wokwi
```
API optional:
```powershell
$env:WOKWI_SUPABASE_SYNC = "1"
$env:WOKWI_NODE_ID = "POS-SINTANG-01"
$env:WOKWI_STATION_ID = "STA-KPS-02"
$env:WOKWI_SYNC_S = "5"
# MATIKAN local node untuk STA-KPS-02 agar tidak bentrok sumber
.\run_all.ps1 -NoNode
```

**Output level:** status sensor Wokwi mengikuti `local_alarm_triggered`; kolom Model 3H memakai probabilitas dari `IT_Banjir-main/models/flood_model.pkl`. Pada mode Node, debit Wokwi menjadi proksi debit Sintang dan fitur yang tidak tersedia diisi oleh median training. Karena model hanya dilatih dengan data GloFAS dan riwayat Wokwi masih pendek, hasil Node ditandai **eksperimental (simulasi)**. Baris model lama di `kapuas.model_predictions` tetap sebagai arsip, tidak digunakan dashboard. **Jangan insert `level` ke `kapuas.readings.level` karena kolom itu tidak ada.**

## Dashboard membaca Supabase sebagai sumber data runtime

Endpoint dashboard membaca data runtime hanya dari Supabase:

| Data | Tabel | Endpoint |
|---|---|---|
| Riwayat + prakiraan GloFAS | `public.external_api_observations` | `/api/timeseries/{id}` |
| Node lokal | `kapuas.readings` | `/api/timeseries/{id}` |
| Node Wokwi | `public.simulated_telemetry` | `/api/stations`, `/api/timeseries/{id}` |
| Prediksi model IT_Banjir | `kapuas.artifacts` (`name='model:it_banjir'`) + telemetri Wokwi saat `source=node` | `/api/model?source=glofas\|node` |
| Prakiraan BMKG | `kapuas.artifacts` (`name='bmkg:sintang'`) | `/api/bmkg` |
| Statis, spasial, alert, sumber | `stations/villages/facilities/flood_zones/river/alerts/source_status` | `/api/*` |

GloFAS memakai baris `forecast_horizon_days=0` untuk observasi dan `1..3` untuk prakiraan. Bila artefak tidak tersedia di Supabase, endpoint mengembalikan error yang jelas; tidak membaca file lokal sebagai fallback.

Peta dashboard: `#map` = `clamp(480px, 62vh, 720px)` agar memenuhi syarat "peta minimal ½ layar".

## Backup

`python scripts/backup_restore.py`. JSON + EWKB gzip, checksum, restore schema sementara; source `kapuas`, offline folder, public existing tidak disentuh. Salinan off-site harus ditambah organisasi. **Current log:** `logs/restore_test_supabase_20261209T081358Z.md`, **15/15** checksum (termasuk `forecast_daily` + `artifacts`).

## Status test jujur

**Sudah terverifikasi pada Supabase:** schema + GiST + load, 3/3 spatial query `index_used=true`, API live, backup/restore 15/15, Wokwi sync 631 readings `SIMULASI`, raw `water_level_cm→water_level_m`, `msg_id` idempoten, dashboard 100% dari tabel `kapuas` (termasuk `forecast_daily` + `artifacts`).

**R5 historical DuckDB:** `logs/fault_test_20261130T190815Z.md` LULUS 10/10; backend current Supabase perlu test ulang.

**R5 current Supabase attempts (tidak disembunyikan):** 
- 60 s outage + interval 5 s test `logs/fault_test_20261208T120318Z.md`
- checks `urutan_tanpa_lubang`, `alarm_didahulukan`, `semua_alarm_terkirim`, `tidak_ada_baris_duplikat`, `alarm_lokal_dibuat`, `buffer_tumbuh`, `stale_ditandai`, `broker_terhenti` OK
- **FAIL** `antrean_terkuras`, `tidak_ada_data_hilang`. Other shorter runs had extra FAILs (e.g. `urutan_tanpa_lubang`); not hidden. Observed bottlenecks: remote round-trip + drain/stop test; optimization + retest required before claiming R5 LULUS current.
- Earlier 60 s test `logs/fault_test_20261208T113936Z.md` + stress `logs/fault_test_20261208T115430Z.md`, fail log tidak dihapus.
