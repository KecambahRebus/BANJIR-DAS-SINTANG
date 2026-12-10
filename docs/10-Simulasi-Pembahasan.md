# 10 — Simulasi: cara kerja sebenarnya, tampilan dashboard, alur

Dokumen pelengkap untuk pertanyaan: *"Simulasinya bagaimana sebenarnya? Tidak pakai Wokwi tapi pakai apa? Tampilan dashboard saat demo? Alur simulasi?"*

Sumber kode: `src/edge/node.py`, `src/edge/buffer.py`, `src/edge/outbox.py`, `src/edge/gateway.py`, `src/api/main.py`, `src/dashboard/`, `src/ingest/`, `src/model/`.

---

## 1. Pakai apa, kalau bukan Wokwi?

**Tidak ada perangkat keras. Simulasi kami murni perangkat lunak.**

Brief menyatakan perangkat hardware tidak diperlukan; mengatakan *"Skrip (Python/Node-RED) atau Wokwi"* sebagai **contoh pengganti**, bukan persyaratan. Kami memilih **skrip Python**.

| Pilihan brief | Kami pakai? | Pengganti kami |
|---|---|---|
| ESP32 / Wokwi | **Tidak** | `src/edge/node.py` (4 thread Python, 1 per stasiun) |
| Node-RED | **Tidak** | tidak perlu; MQTT langsung |
| Skrip periodik | **Ya** | `Curve` + `Node.tick()` per `--interval` |
| MQTT (Mosquitto lokal) | **Ya** | Mosquitto 2.x port **18830**, QoS 1 |
| Buffer lokal | **Ya** | **SQLite WAL** per node `data/processed/edge/edge_<station>.db` |
| Antrean keluar + ACK | **Ya** | `outbox` + `kapuas/ack/<station>` end-to-end |

**Apa yang tetap nyata (bukan simulasi)?** Kami simulasi perangkat, **bukan klaimnya**:
logika ambang, buffer, antrean prioritas, alarm, sinkron ulang, backup/restore, evaluasi model — semuanya benar-benar dijalankan; evaluasi model kami memakai **data GloFAS nyata**, bukan kurva node.

---

## 2. Apa yang diberi label `SIMULASI`

Semua angka/data perangkat + lapisan buatan:

- pembacaan `water_level_m`, `discharge_m3s`, `battery_pct`, `rssi_dbm`
- sumber pembacaan `"node-simulasi"`, `"source": "node-lokal"` untuk alarm
- `sim_label: "SIMULASI"`, `scenario`
- **poligon genangan** `flood_waspada/siaga/awas.geojson`
- **batas desa**: Voronoi dari titik desa OSM nyata, tapi batas Voronoi buatan (**SIMULASI**); sumber batas desa bukan poligon administratif resmi
- **water level** tidak punya sensor nyata; kami pemetakan dari debit (lihat §3)
- **batas banjir** tidak dihitung hidraulika; kami pakai buffer sungai per skenario (lihat §5)

**Yang nyata & diatribusikan:** debit GloFAS historis + prakiraan, ERA5 hujan, BMKG cuaca, sungai OSM, fasilitas OSM, batas Kabupaten geoBoundaries, data nama/titik desa OSM. Sungai Kapuas nyata; genangan & batas desa **SIMULASI**.

---

## 3. Bagaimana nilai pembacaan node dibuat?

`Curve.value(tick)` menghasilkan debit `q` (m³/s); water level `wl` turunan.

### Kalibrasi dasar (dari data nyata stasiun!)
Untuk tiap stasiun, sistem membaca `data/raw/hydro/<station>_daily.csv` (GloFAS nyata) dan menghitung:
- `q40`, `q50`, `q60`, `q97` = persentil 40 / 50 / 60 / 97 debit harian.

### Skenario CLI `--scenario`
| Skenario | Kurva |
|---|---|
| `event` (default, demo kami) | buatan (SIMULASI): `q50` → naik halus (smoothstep) → puncak `q97 × 1,04` → tahan + gelombang 1% → surut `q60`; siklus periodic `ticks` (default 60); 4 node di-offset `idx*3`; puncak sengaja di atas ambang agar WASPADA→SIAGA→AWAS tampil. Bukan replay banjir nyata. |
| `normal` | `q50`, + noise |
| `replay` | **potongan GloFAS nyata**: cari 3 hari rata-rata tertinggi dalam 400 hari terakhir; ambil jendela `[best-5, best+8]`; interpolasi memutar potongan nilai debit nyata; + noise |

Noise satu-satunya acak: `1 + 0,012·sin + 0,008·random[-1,1]`.

### Water level `wl` (muka air) — pemetaan sintetis dari debit
```
wl = STAGE.base_m + STAGE.span_m * (q / Q_siaga_stasiun)      # base=2.0, span=2.0
```
Karena `Q90 siaga` dipetakan ke `wl_siaga = base+span = 4,0 m`, ambang lain konsisten:
```
wl_waspada = base + span * (Q_waspada / Q_siaga)     # Q75/Q90
wl_siaga   = base + span                              # Q90/Q90
wl_awas    = base + span * (Q_awas    / Q_siaga)      # Q95/Q90
```
Karena pemetaan **linear**, penilaian level di `level_from_wl()` **setara** dengan membandingkan debit `q` dengan `Q_waspada / Q_siaga / Q_awas` per stasiun. Brief Jalur A mengizinkan "debit **atau** tinggi muka air"; kami memakai **debit** sebagai dasar klaim; `wl` hanya pemetaan SIMULASI untuk tampilan dan pemicu turunan.

### Field pesan per reading
```json
kind, msg_id, station_id, station_name, seq, ts_utc, sim_minute,
water_level_m, discharge_m3s, battery_pct, rssi_dbm,
level (NORMAL|WASPADA|SIAGA|AWAS), scenario, sim_label, source
```
- `msg_id = <station>-<seq 8 digit>-<uuid4 6 hex>`, unik
- `seq` naik tiap tick per node; **tidak ada lubang**; koreksi sesi `recv_order`
- `ts_utc` = waktu komputer **sekarang (UTC)**, bukan waktu peristiwa; tampilan dashboard WIB (UTC+7)
- `sim_minute = tick`; kode komentar "1 pembacaan = 1 menit simulasi". **Interval nyata demo `--interval 2` (2 detik); produksi `NODE_PUBLISH_INTERVAL_S=60`; brief meminta tiap menit.**
- `battery_pct` mulai 92, turun 0,008/tick, bawah 5 — SIMULASI
- `rssi_dbm = -68 ± 6`, SIMULASI
- `water_level_m` `wl`; `discharge_m3s` `q`

### Alarm (kind=alarm) — kapan & isi
Dibuat **hanya saat level naik** (`RANK[level] > RANK[last_level]`): NORMAL→WASPADA, →SIAGA, →AWAS. Ditulis ke `outbox_alarm` **sebelum** percobaan kirim. Turun level hanya dicatat `LEVEL_DOWN`.

Field alert (CAP-like, 5 hal brief + tambahan):
```
alert_id, station_id, station_name, level,
headline (APA), area_desc (DI MANA + desa terdekat),
certainty (KEPASTIAN), instruction (TINDAKAN), valid_from, valid_until (BERLAKU SAMPAI = +6 jam),
probability (kosong untuk alarm ambang node; diisi untuk alarm prakiraan/model),
water_level_m, discharge_m3s, sim_label, source, ts_utc
```
`instruction` per level:
- WASPADA: pantau tiap 15 menit; periksa evakuasi & logistik
- SIAGA: aktifkan posko siaga; siapkan evakuasi; cek kelompok rentan
- AWAS: evakuasi segera; buka posko; hentikan aktivitas di sungai

API juga mengembalikan `cap` terjemahan `apa/di_mana/kepastian/tindakan/berlaku_sampai`.

Selain alarm node SIMULASI, API `refresh_forecast_alerts()` (tiap 300 s) menambahkan **alert prakiraan** per stasiun dari GloFAS H+1…H+3 nyata + model probabilitas + `level_model`, `sim_label=SIMULASI`, `source=forecast`.

---

## 4. Di mana pembacaan disimpan & diolah

### Per node (edge, lokal, tahan mati listrik/proses)
SQLite WAL `edge_<station>.db`, tabel aktual (lihat `src/edge/buffer.py`):
- `readings(msg_id, station_id, seq, ts_utc, ..., sent)` — semua pembacaan
- `outbox(msg_id, station_id, kind, priority, payload, attempts, last_attempt_utc, ...)`
  - `kind='alarm'|'telemetry'`; `priority`: alarm `0`, telemetri baru `1`, riwayat `2`
  - telemetri `priority=1` diturunkan ke `2` otomatis bila lebih tua 5 menit
- `alarms(alert_id, station_id, level, payload, sent)` — semua alarm lokal
- `node_state(station_id, seq, battery_pct, last_level, updated_at)`
- `event_log(...)`; indeks `outbox(priority, ts_utc)`

Operasi:
- `enqueue_reading(payload, priority=1)` & `enqueue_alarm(payload)` **menulis SQLite sebelum publish**
- `enqueue_alarm` menyimpan `alert_id`, tetapi kolom `outbox.msg_id` diisi `alert_id`
- `drain_batch(30)` `ORDER BY priority ASC`; telemetri `priority=1` dikirim **terbaru lebih dulu**, `priority=2` **tertua lebih dulu**; dalam kelas alarm `ts_utc` naik; hanya baris yang `last_attempt_utc` cukup lama diambil
  → efektif **alarm → telemetri terbaru → riwayat**
- `note_attempt(msg_id)`, `mark_sent(msg_id)` (hapus outbox + tandai readings/alarms `sent=1`)
- `enforce_limit()`: batas `max_rows`; buang telemetri **tertua**; **alarm yang belum terkirim tidak pernah dibuang**; `max_rows = BUFFER_ALLOC_MB × 1.000.000 / SENSOR_MESSAGE_BYTES`
- `stats()` melaporkan `outbox`, `outbox_alarms`, `outbox_telemetry`, `unsent_alarms`, `alarms_total`, `alarms_sent`, `readings`, `readings_sent`, `seq`, `battery_pct`, `level`, `max_rows`, ...

### Fog / gateway
`src/edge/gateway.py` + Mosquitto:
- subscribe `kapuas/#`; `kapuas/<station>/telemetry`, `kapuas/<station>/alarm`, `kapuas/ack/<station>`
- **idempoten**: `INSERT ... ON CONFLICT(msg_id) DO NOTHING`
- penerimaan QoS1 yang diulang dikirim ulang ACK tetapi **tidak memakai `recv_order` baru**
- `recv_order` per stasiun kontigu, tahan restart; `duplicates` dihitung
- `source_status` update MQTT; alarm dibuat + disimpan di DB

### Core / DB (Supabase PostgreSQL + PostGIS, schema `kapuas`)
- `readings`: `msg_id` (PK idempoten), `station_id`, `ts_utc`, `seq`, `water_level_m`, `discharge_m3s`, `battery_pct`, `rssi_dbm`, `source` = `SIMULASI (node)` | `GloFAS (nyata)`, `received_at`; bacaan GloFAS historis + live node
- `alerts`: `alert_id`, `station_id`, `level`, `headline`, `area_desc`, `certainty`, `instruction`, `valid_from`, `valid_until`, `probability`, `sim_label`, `source`, `created_at`, ...; `sim_label` pada alert = `SIMULASI`
- `stations`, `villages`, `facilities`, `river`, `kabupaten`, `flood_zones`, `model_predictions`, `source_status`, `gateway_stats`, `gateway_received`, `app_meta`
- `gateway_received`: log penerimaan `msg_id`, `kind`, `priority`, `station_id`, `received_at`, `recv_order`
- `recv_order` di `gateway_received` + `gateway_stats` kontigu per stasiun, tahan restart
- SRID 4326; UTC `timestamptz`, tampilan WIB; **GiST PostGIS**; query meter `::geography`, `ST_DWithin`, `ST_Buffer`, `ST_Intersects`

---

## 5. Apa yang di peta & mengapa genangan tidak bergerak mengikuti node

**Poligon genangan statis, bukan hasil hidraulika dari pembacaan node.**
- `src/ingest/build_static.py` membuat 3 skenario **SIMULASI**: `flood_waspada`, `flood_siaga`, `flood_awas`, tiap skenario = **buffer sungai OSM** dengan lebar `scenario_width_m` berbeda (+ disimpan di properti); disimpan per `level`.
- `/api/geojson/flood?level=siaga`, `src/db/load.py`, `queries.spatial_bundle(scenario)`, `affected_villages`, `facilities_within`, `warning_zone`.
- Tombol **WASPADA / SIAGA / AWAS** di dashboard hanya memilih skenario pra-render dan re-query `/api/spatial`, `/api/kpi`, `/api/geojson/flood`. **Tidak mengubah** pembacaan node, model, atau status siaga sungguhan.
- **Status siaga** `KPI.status_level` memakai status sensor dan prediksi 3 hari dari model `IT_Banjir-main/models/flood_model.pkl`; untuk Node, input Wokwi yang tidak tersedia diimputasi dan hasilnya ditandai eksperimental (simulasi). Baris historis `model_predictions` lama tetap diarsipkan dan tidak dipakai dashboard. Status bukan dari flood scenario toggle.

Fasilitas/desa prioritas dihitung spasial terhadap `flood_zones` skenario terpilih. Prioritas output `/api/spatial`:
```
priority_score = flooded_ha + 5*n_facilities + 15*n_critical   (ringkasan; urut desc)
```

---

## 6. Tampilan dashboard saat demo ke dosen

Menjalankan:
```powershell
cd "D:\Tugas Kuliah\IT in Disaster Management\UAS"
.\stop_all.ps1                 # jika perlu, hentikan dulu
python scripts/reset_demo.py   # opsional, hapus SIMULASI lama saat API mati
.\run_all.ps1 -Scenario event -Interval 2
```
Buka **http://127.0.0.1:8090/**. Tunggu ±15 detik agar `LIVE`. Dashboard auto-refresh: cepat **10 s**, lambat **60 s**, model+BMKG **300 s**; jam WIB 1 s.

### Apa yang dosen lihat (persis dari `src/dashboard/index.html` + `app.js`)

**Header**
- Logo, **SIGAP KAPUAS Command Center**, subtitle "Sistem Informasi Gerak Cepat Peringatan Banjir DAS Kapuas · Kabupaten Sintang"
- Badge permanen **SIMULASI**
- Jam WIB + koneksi (`Menghubungkan…`, `terhubung`, `DATA TERAKHIR`, dll.)
- Banner permanen: **PROTOTIPE PEMBELAJARAN — bukan sistem resmi dan tidak boleh dipakai sebagai dasar keputusan nyata.** Data hidrologi/cuaca/peta = nyata & diatribusikan; sensor, batas desa (Voronoi), dan genangan = **SIMULASI**.
- Fallback `KONEKSI API TERPUTUS — menampilkan data terakhir yang tersimpan. Jangan mengambil keputusan...`

**Status strip**
- **STATUS SAAT INI**: NORMAL/WASPADA/SIAGA/AWAS + bentuk ikon + `n_stations_alert` dari `n_stations`
- **Kesegaran data**: `LIVE` + `data_age_s`, atau `DATA TERAKHIR`, `TIDAK ADA DATA`; `stale` setelah >120 s
- **MQTT / gateway**: `mqtt_connected`, `recv_order`, `duplicates`, `last_msg_at`
- **Buffer offline**: `total_outbox`, `total_unsent_alarms`, `max_outbox_age_s`, per node (`outbox_alarms`, `outbox_telemetry`, `unsent_alarms`, `readings`, `readings_sent`, `seq`, `level`, `battery_pct`...)
- **Sumber data**: `ok` / `stale` / `error`, atribusi, URL, `is_simulated`
- **SKENARIO GENANGAN (SIMULASI)**: tombol **WASPADA / SIAGA / AWAS** (default SIAGA); note `SIAGA — N desa, N fasilitas, N kritis...`

**6 KPI**
1. **Stasiun ≥ SIAGA** `n / 4` (+ `n_stations_alert`)
2. **Desa terdampak** `n_villages_affected` (+ skenario SIMULASI)
3. **Fasilitas ≤ 3 km** `n_facilities_within_3km`
4. **Fasilitas kritis** `n_critical_facilities` (RS / puskesmas / kepolisian)
5. **Probabilitas 3 hari** maks `max_probability_3d`, `%`
6. **Data terakhir** umur data + sumber

**Peta Situasi (Leaflet, peta minimal setengah layar)**
- Basemap **Esri Dark Gray Canvas** + fallback OSM; offline tiles flag
- Layer toggles: **Genangan, Zona 2 km, Desa, Fasilitas, Stasiun**
- Koridor sungai Kapuas Sintang–Sepauk (168 km); batas Kab. Sintang
- Genangan **SIMULASI** per skenario + `scenario_width_m`; **Zona waspada 2 km** (ST_Buffer); desa terdampak (ST_Intersects) + desa Voronoi SIMULASI; fasilitas OSM + kritis + popup; 4 stasiun SIMULASI + level
- Legenda NORMAL/WASPADA/SIAGA/AWAS + bentuk; watermark **SIMULASI**
- Popup fasilitas + jarak; popup stasiun + ambang + model

**Alert Berjenjang (kanan)**
- Urut prioritas `rank`: AWAS > SIAGA > WASPADA; agregasi per wilayah; `alertCount`
- Tiap kartu: level + bentuk + `headline`, `area_desc`, `certainty`, `instruction`, `valid_until`, `sim_label`, `source`, `alert_id`, `probability` bila ada; 5 field CAP
- Alert lokal node + alert prakiraan/model; SIMULASI

**Grafik + Stasiun**
- **Tinggi Muka Air** per stasiun; 14 hari **GloFAS nyata** + **live node SIMULASI** + **prakiraan GloFAS H+1…H+3**; `stationTabs`
- **Live 15 menit** pembacaan node **SIMULASI**
- Tabel **Stasiun Muka Air**: stasiun, tinggi, status (`level_sensor` vs `level_model`, `level` final), **Model 3h** `probability_3d`, baterai, data; klik baris memilih grafik
- `stationNote` ambang siaga + pembacaan node SIMULASI

**Sumber Data / Model Prediksi / Prakiraan BMKG**
- Sumber + atribusi + kesegaran + `is_simulated`
- Model: nama, split kronologis + purge 3 hari, fitur lag/rolling, ambang Q75/Q90/Q95, pilihan logistic@0,3 vs RF + baseline, confusion matrix, precision/recall/F1, **B1**, per-stasiun, `as_of_date`, `reason`
- BMKG prakiraan cuaca per desa + atribusi BMKG; lokasi contoh Desa Ladang, Kec. Sintang

**Footer atribusi**: Open-Meteo GloFAS/ERA5 (CC BY 4.0) · BMKG · © OpenStreetMap contributors (ODbL) · geoBoundaries (CC BY 4.0) · PetaBencana (CC BY-NC, rujukan); Prototipe SK3104.

---

## 7. Alur end-to-end (mengerti "alur simulasinya")

### Diagram

```mermaid
flowchart TD
  subgraph SumberNyata["Sumber nyata"]
    OMF["Open-Meteo Flood GloFAS ±5 km"]
    ERA5["Open-Meteo Archive ERA5"]
    BMKG["BMKG per desa"]
    OSM["OSM Overpass + Nominatim"]
    GB["geoBoundaries Kabupaten"]
  end

  subgraph Ingestion["Ingestion & cache"]
    FH["fetch_hydro"]
    FB["fetch_bmkg"]
    FO["fetch_osm"]
    BS["build_static"]
  end

  OMF --> FH
  ERA5 --> FH
  BMKG --> FB
  OSM --> FO
  GB --> FB

  FH --> ST[("data/raw/hydro + metadata + atribusi")]
  FB --> SR[("data/raw/bmkg + kabupaten")]
  FO --> SO[("data/raw/osm")]
  SR --> BS
  SO --> BS

  ST --> TRAIN["LEGACY model.train<br/>fitur lag/rolling, Q75/Q90/Q95,<br/>split kronologis+purge,<br/>logistic + RF + baseline, B1"]
  TRAIN --> ART["LEGACY artifacts/model.joblib<br/>metrics.json, thresholds.json"]
  ST --> LOAD["db.load"]
  BS --> LOAD["layer sungai/desa/fasilitas/genangan<br/>SIMULASI + kabupaten nyata"]
  ART --> LOAD

  LOAD --> DB[("Supabase PostGIS `kapuas`<br/>SRID 4326 · GiST · UTC")]
  LOAD --> PRED["LEGACY model_predictions<br/>arsip prediksi dashboard lama"]
  PRED --> DB

  ITB["IT_Banjir-main/models/flood_model.pkl<br/>Logistic Regression · 19 fitur"]
  ITB --> API_MODEL["src/model/it_banjir.py<br/>GloFAS Sintang atau Wokwi proxy"]
  API_MODEL --> DBIT[("kapuas.artifacts<br/>model:it_banjir (GloFAS)")]
  WOKWI["public.simulated_telemetry<br/>debit harian POS-SINTANG-01"]
  WOKWI --> API_MODEL

  subgraph Edge["EDGE — 4 node SIMULASI"]
    SENSOR["sensor muka air simulasi<br/>q, wl, battery, RSSI"]
    CURVE["Curve event/normal/replay<br/>kalibrasi quantile GloFAS nyata"]
    EVAL["evaluasi ambang LOKAL<br/>Q75/Q90/Q95 stasiun → wl_*"]
    BUF["SQLite WAL + outbox<br/>prioritas alarm > baru > riwayat"]
    SENSOR --> CURVE --> EVAL
    CURVE --> BUF
    EVAL --> BUF
  end

  subgraph Fog["FOG — posko / gateway"]
    BROKER["Mosquitto MQTT QoS 1<br/>kapuas/..."]
    GW["gateway idempoten<br/>msg_id ON CONFLICT DO NOTHING<br/>recv_order kontigu + ACK"]
  end

  BUF -->|"MQTT QoS 1<br/>telemetry + alarm"| BROKER
  BROKER --> GW
  GW -->|"INSERT readings + alerts"| DB
  GW -->|"kapuas/ack/<station>"| BUF
  GW -.->|"ACK end-to-end"| BUF
  BUF -.->|"putus: outbox tetap,<br/>alarm tidak dibuang"| BUF

  subgraph Core["CORE / Presentasi"]
    API["FastAPI<br/>kpi · stations · alerts · spatial · geojson<br/>model · sources · bmkg · fault"]
    SPATIAL["3 kueri spasial berindeks<br/>ST_Intersects · ST_DWithin · ST_Buffer"]
    UI["Dashboard Leaflet<br/>status · 6 KPI · peta · CAP · model · sumber"]
  end

  DB --> API
  API --> SPATIAL
  SPATIAL --> API
  API -->|"poll lokal 10s / 60s / 300s"| UI
  API -.->|"freshness + fallback DATA TERAKHIR"| UI
  API --> FORECAST["refresh_forecast_alerts 300 s<br/>alert prakiraan + model"] --> DB
```

### Satu pembacaan, jalur normal
1. Node membuat `msg_id`, `ts_utc`, `seq`, + `q`, `wl`, baterai, RSSI; `level` lokal.
2. `enqueue_reading()` **SQLite WAL sebelum publish**.
3. Kalau level naik → `enqueue_alarm()` payload CAP-like; **alarm disimpan lokal sebelum cloud**.
4. `drain_batch()` alarm dulu, lalu telemetri; publish `kapuas/<station>/telemetry|alarm`, QoS 1; retry backoff.
5. Broker → gateway; `ON CONFLICT(msg_id) DO NOTHING`; alert dibuat; **ACK** `kapuas/ack/<station>`.
6. Node `mark_sent`; `enforce_limit`; API membaca DB; dashboard memperbarui.

### Saat link / broker putus
- Node `connected=false`, pembacaan & alarm **terus masuk SQLite**; `outbox` tumbuh; tidak ada penghapusan.
- Evaluasi ambang & alarm **lokal tetap jalan**; tidak bergantung cloud.
- Dashboard `DATA TERAKHIR`, `stale`, `KONEKSI API TERPUTUS`, banner; peta tetap berisi layer terakhir, bukan kosong.
- Saat hidup kembali: `publish_pending`; `drain_batch` **alarm lebih dulu**, lalu telemetri; `recv_order` kontigu; `msg_id` mencegah duplikat; `QoS 1` boleh kirim ulang tetapi **tanpa baris duplikat**.
- Bukti R5 + log final.

### Matikan & nyalakan proses node
- Karena outbox di **SQLite**, bukan memori, data tetap ada; pesan yang sudah `mark_sent` tidak dikirim ulang, pesan pending keluar saat node nyala.
- `stop-file` untuk shutdown **graceful** dalam uji gangguan (Windows `terminate()` tidak sempat drain); handler SIGINT/SIGTERM/SIGBREAK.
- Reset hanya lewat `scripts/reset_demo.py` (API mati); `reset_demo` menghapus SIMULASI, **mempertahankan data nyata**.

### Sumber API down
- `source_status.status=error/stale`, `last_error`, banner `DATA TERAKHIR`, `source_cache`, TTL; `read_cache`; output lama ditampilkan, bukan peta kosong; retry backoff `429/500/502/503/504`, `429` BMKG/Overpass diperlambat.

---

## 8. Catatan koreksi penting (agar tidak salah paham)

1. **Simulasi perangkat ≠ simulasi klaim.** Kurva node + `wl` + batas desa + genangan = SIMULASI. Melatih & menguji model pada GloFAS/ERA5 nyata, memberi laporan P/R/F1 + baseline yang jujur.
2. **`water_level_m` turunan debit, bukan muka air sensor.** Dasar klaim kami pada **debit** GloFAS + ambang debit Q90. Water level SIMULASI untuk tampilan/picu turunan karena pemetaan linear.
3. **Genangan bukan output hidraulika.** Pilihan WASPADA/SIAGA/AWAS memilih skenario buffer SIMULASI pra-render; status siaga sungguhan datang dari ambang + model pada data nyata.
4. **Timestamp.** `ts_utc` pembacaan = waktu komputer; `sim_minute` ≠ waktu peristiwa; simpan UTC, tampilkan WIB. Fitur model memakai tanggal data sumber.
5. **Frekuensi.** Demo `--interval 2`; komentar kode "1 pembacaan = 1 menit simulasi"; produksi 60 s; brief meminta per menit. Diuji stres 1 detik, **tidak** menjamin kapasitas nominal; buffer nominal dihitung 1/menit.
6. **GloFAS resolusi ±5 km.** Titik sungai GloFAS bisa meleset dari sensor lokal; data muka air lokal terbatas; ini pengganti Jalur A, bukan sistem resmi.
7. **PostGIS.** Runtime **Supabase PostgreSQL + PostGIS** schema `kapuas`. Kueri `ST_DWithin(f.geom::geography,z.geom::geography,meters)`, `ST_Intersects`, `ST_Buffer(...::geography,meters)`, SRID 4326 + GiST. Alternatif UTM `ST_Transform(geom,32749)` + meter dapat dipakai bila diinginkan.
8. **Bagian SIMULASI wajib dinyatakan** di laporan + dashboard; tidak ada data sintetis yang disajikan sebagai data nyata.

---

## 9. Checklist cepat untuk demo dosen

| Saat showcase tunjukkan | Cara |
|---|---|
| Data nyata ≥1 + sumber | `/api/sources`, panel Sumber Data, README atribusi |
| SIMULASI terlabel | banner, `sim_label`, `is_simulated`, peta stamp |
| Node per menit + buffer + antrean | `/api/status` buffer, `src/edge/node.py`, output `msg_id`, MQTT topics |
| Alarm lokal + 3 tingkat + CAP | panel alert, `/api/alerts`, `_alarm_payload`, `INSTRUCTIONS`, `RANK` |
| Offline-first | stop broker; outbox; DATA TERAKHIR; `docs/04`, log B5 |
| Arsip evaluasi model dashboard lama | `docs/02`, `artifacts/metrics.json`; bukan endpoint prediksi aktif |
| 3 kueri PostGIS + indeks | `/api/spatial/proof`, `db/postgis/`, `src/db/queries.py` |
| Peta desa/fasilitas prioritas | `/api/spatial`, `/api/geojson/*`, scenario toggle |
| Backup + restore | `scripts/backup_restore.py`, `logs/restore_test_*.md` |
| SPOF, power, availability, RPO/RTO | `docs/05` |
| Peta simulasi brief | `docs/00` §6 + §10 di dokumen ini |
| Showcase script | `docs/08` |
