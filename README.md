# SIGAP KAPUAS — Prototipe Peringatan Dini & Command Center Banjir DAS Kapuas

**Mata kuliah:** SK3104 — IT in Disaster Management
**Jalur:** A — Banjir Daerah Aliran Sungai (DAS) Kapuas
**Lokasi studi:** Kabupaten Sintang, Kalimantan Barat
**Batas waktu:** 11 Desember 2026

> ⚠️ **PROTOTIPE PEMBELAJARAN — BUKAN DASAR KEPUTUSAN NYATA.**
> Seluruh **perangkat sensor, pembacaan telemetri, poligon genangan, dan batas desa
> adalah SIMULASI**. Data hidrologi/iklim, peta, dan fasilitas berasal dari sumber
> **nyata** dan diatribusikan di dashboard (`/api/sources`) serta §12 di bawah.

---

## 1. Apa yang dibangun

Sistem peringatan dini banjir yang memprediksi **debit Sungai Kapuas melewati ambang
siaga dalam 3 hari**, dengan node sensor yang tetap bekerja saat jaringan putus, dan
satu layar Command Center untuk Pusdalops BPBD.

| Komponen wajib | Wujud nyata di repo | Bukti |
|---|---|---|
| **R1** — masalah, keputusan, format alert | Alert CAP-like: apa, di mana, kepastian, tindakan, berlaku-sampai; 3 tingkat WASPADA/SIAGA/AWAS | `src/api/main.py` (`/api/alerts`), dashboard |
| **R2** — data nyata + evaluasi ML jujur | GloFAS/ERA5/BMKG/OSM + split kronologis, purge 3 hari, biaya FP/FN | `docs/02-Model-Evaluasi.md`, `artifacts/metrics.json` |
| **R3** — arsitektur tahan putus | SQLite WAL di node, outbox prioritas, ACK end-to-end, buffer 72 jam | `src/edge/*`, `docs/01-Arsitektur.md`, `docs/05` |
| **R4** — dashboard + ≥2 API nyata + spasial | Leaflet, 6 KPI, peta, 3 kueri spasial (`ST_DWithin`, `ST_Intersects`, `ST_Buffer`) | `src/dashboard/*`, `src/db/queries.py`, `db/postgis/*` |
| **R5** — uji gangguan 5 langkah | Broker benar-benar dimatikan 300 s, lalu dipulihkan | `docs/04-Uji-Gangguan.md`, `logs/fault_test_20261130T190815Z.md` |

**Hasil uji kunci (jujur):**

- Uji gangguan 5 menit: **LULUS 10/10**, **0 data hilang**, **0 baris duplikat**,
  84/84 alarm sampai, antrean terkuras, **RTO ≈ 114 s**.
- Model terpilih (logistic, ambang 0,30) pada data uji: **recall 98,0%**,
  presisi 39,1%, biaya 253 (baseline 403). Presisi rendah dilaporkan apa adanya.
- Backup/restore current Supabase: **15/15 tabel checksum cocok**, termasuk `forecast_daily`
  dan `artifacts` (`logs/restore_test_supabase_20261209T081358Z.md`).
  Historical DuckDB backup **11/11** + gzip 833,8 KiB / 12.044 KiB dilaporkan terpisah.
- Supabase migration verified: 3/3 PostGIS queries `index_used=true`, schema `kapuas`, 4 stations,
  70 villages, 8 facilities, Wokwi `water_level_cm→water_level_m`, source retry `msg_id` idempoten.
  Hasil uji gangguan historical DuckDB tetap log terpisah; status test Supabase lihat `docs/11`.

---

## 2. Arsitektur singkat

```
EDGE (node SIMULASI)          FOG (posko)                 CORE (command center)
sensor -> SQLite WAL   ->   Mosquitto MQTT QoS 1   ->   gateway idempoten
ambang lokal -> alarm       ACK end-to-end              -> Supabase PostGIS
outbox prioritas  <--------- kapuas/ack/<station>           -> FastAPI -> dashboard
```

Diagram lengkap (Mermaid) dan PNG: **`docs/01-Arsitektur.md`** + **`docs/arsitektur.png`**
(dihasilkan ulang dengan `python scripts/render_architecture.py`).

---

## 3. Prasyarat

| Kebutuhan | Catatan |
|---|---|
| **Python 3.11+** | Diuji pada 3.14.5 (Windows) |
| **Mosquitto 2.x** | Broker MQTT. Di Windows biasanya `C:\Program Files\Mosquitto\mosquitto.exe`. API menyalakannya otomatis. |
| **Internet** | Unduh Python package + data Open API nyata; runtime database tetap wajib. |
| **Browser modern** | Dashboard tanpa build step. |
| **Supabase PostgreSQL + PostGIS** | **Wajib** untuk runtime. Schema kami dibuat di schema terpisah `kapuas`; tabel `public` teammate tidak diubah. |

---

## 4. Instalasi

```powershell
cd "D:\Tugas Kuliah\IT in Disaster Management\UAS"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Jika PowerShell memblokir aktivasi venv:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Mosquitto: pasang ke lokasi default, atau pastikan `mosquitto` ada di `PATH`.
Konfigurasi broker ada di `config/mosquitto.conf` (port **18830**, hanya localhost).

**Supabase wajib.** `config/settings.py` memuat `.env` di root proyek secara otomatis (variabel environment yang sudah diset tetap menang). Isi `.env` (jangan dibagikan):

```powershell
# Supabase PostgreSQL + PostGIS.
# Bila host langsung db.<ref>.supabase.co tidak reachable (IPv6-only), pakai Supavisor pooler:
DATABASE_URL = "postgresql://postgres.<ref>:PASSWORD@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require"
KAPUAS_SCHEMA = "kapuas"
PGPOOL_MAX = "4"
```

Kamu tidak perlu `psql`; schema + indeks GiST + PostGIS dibuat `db.init_db()`.
Semua panel dashboard membaca tabel `kapuas` — termasuk `kapuas.forecast_daily`
(prakiraan debit) dan `kapuas.artifacts` (metrik model + cache BMKG). Tidak ada
panel yang bergantung pada file lokal saat demo.

---

## 5. Menjalankan demo

### Cara cepat — satu perintah (Windows)

```powershell
.\run_all.ps1
```

Skrip menyalakan **API (sekaligus broker MQTT)**, menjalankan **node SIMULASI**, lalu
membuka **http://127.0.0.1:8090/**.

Variasi:

```powershell
.\run_all.ps1 -NoNode                      # API + dashboard saja
.\run_all.ps1 -Scenario event -Interval 2  # skenario debit naik, node tiap 2 s
.\run_all.ps1 -NodeSeconds 120             # node berhenti otomatis setelah 2 menit
.\stop_all.ps1                             # hentikan API + node
```

### Cara manual (dua terminal)

```powershell
# Terminal 1 — API + broker + gateway
python -m src.api.main

# Terminal 2 — 4 node SIMULASI
python -m src.edge.node --all --scenario event --interval 2
```

Buka **http://127.0.0.1:8090/**.

### Lintas platform

```powershell
python scripts/run_demo.py --scenario event --interval 2
```

### Mulai dari keadaan bersih

`scripts/reset_demo.py` menghapus data SIMULASI (pembacaan node, alarm, buffer,
log gateway) tetapi **mempertahankan data nyata** (GloFAS/ERA5, layer statis,
prediksi model). Jalankan saat API berhenti:

```powershell
.\stop_all.ps1
python scripts/reset_demo.py
```

---

## 6. Port & konfigurasi

| Variabel | Default | Arti |
|---|---:|---|
| `API_HOST` | `127.0.0.1` | Alamat API/dashboard |
| `API_PORT` | **8090** | Port API (8080 dipakai layanan lain di mesin demo) |
| `MQTT_HOST` | `127.0.0.1` | Alamat broker |
| `MQTT_PORT` | **18830** | Port broker Mosquitto |
| `DATABASE_URL` | — | **Wajib:** Supabase PostgreSQL + PostGIS; jangan commit password |
| `KAPUAS_SCHEMA` | `kapuas` | Schema runtime terpisah |
| `PGPOOL_MIN` | `1` | Minimum connection pool |
| `PGPOOL_MAX` | `4` | Maximum pool (Supabase session max 15; perhatikan pooler teammate) |
| `WOKWI_SUPABASE_SYNC` | `0` | `1` untuk sync `public.simulated_telemetry`; **matikan node lokal station sama** |
| `WOKWI_NODE_ID` | `POS-SINTANG-01` | Node Wokwi source |
| `WOKWI_STATION_ID` | `STA-KPS-02` | Station Kami target, Sintang |
| `WOKWI_SYNC_S` | `5` | Interval sync |
| `NODE_INTERVAL_S` | `5` | Interval kirim node lokal (demo) |
| `DEMO_CONTROL` | `1` | Izinkan `POST /api/fault/broker` (stop/start) |
| `HTTP_TIMEOUT` | `90` | Timeout HTTP ke Open API |
| `OVERPASS_URL` | publik | Ganti bila Overpass sibuk |

Contoh mengganti port:

```powershell
$env:API_PORT = "8091"
python -m src.api.main
```

Referensi variabel: `.env.example` (salin ke `.env`; dimuat otomatis oleh `config/settings.py`).

---

## 7. Reproduksi data & model (opsional)

Urutan lengkap dari nol. `src.db.load` mengosongkan **hanya schema `kapuas`**,
tidak menyentuh tabel `public` existing teammate. Supabase bersifat shared DB;
backup dulu sebelum `python -m src.db.load`. Hentikan local node jika tidak diuji.

```powershell
python -m src.ingest.fetch_hydro    # GloFAS + ERA5 + prakiraan (Open-Meteo)
python -m src.ingest.fetch_bmkg     # prakiraan BMKG
python -m src.ingest.fetch_osm      # sungai, desa, fasilitas (Overpass/Nominatim)
python -m src.ingest.build_static   # layer GeoJSON + skenario genangan SIMULASI
python -m src.model.train           # latih & evaluasi -> artifacts/
python -m src.db.load               # muat layer, ambang, prediksi ke Supabase `kapuas`
```

Luaran: `artifacts/metrics.json`, `artifacts/thresholds.json`,
`artifacts/model.joblib`, schema Supabase `kapuas`.

---

## 8. Endpoint API

Base: `http://127.0.0.1:8090`

Semua data runtime dashboard dibaca dari Supabase. Data observasi dan prakiraan GloFAS dibaca langsung dari `public.external_api_observations`; metadata stasiun dan ambang dari `kapuas.stations`; node lokal dari `kapuas.readings`; dan node Wokwi `POS-SINTANG-01` dari baris `public.simulated_telemetry` dengan `node_id='POS-SINTANG-01'`. Pengalih **GloFAS / Node SIMULASI** mengubah status sensor, KPI stasiun, grafik historis, dan alert. Mode GloFAS menampilkan empat stasiun GloFAS dan menyembunyikan marker Wokwi; mode Node hanya menampilkan node Wokwi dengan telemetri dalam 120 detik terakhir, tanpa stasiun GloFAS atau node lokal. Di mode Node, posisi terakhir Wokwi dapat tetap terlihat saat datanya kedaluwarsa, dengan label **Wokwi (lama)** dan status bukan live. Probabilitas 3 hari tetap berasal dari model GloFAS pada kedua mode, sedangkan level status mengikuti sumber yang dipilih. Tinggi air Wokwi dikirim dalam `water_level_cm` dan dikonversi ke meter; debit dan curah hujan menggunakan `discharge_m3s` dan `rainfall_mm_per_hour`; ambang stasiun tidak tersedia. Status mengikuti `local_alarm_triggered`. Antrean lokal menghitung pesan yang belum mendapat ACK di buffer persisten; koneksi MQTT tersambung tidak berarti antrean sudah terkirim. Jumlah sumber pada ringkasan adalah entri katalog, bukan jumlah node aktif atau pemeriksaan koneksi real-time. Pilihan grafik **Gabung** tetap tersedia; monitor live node selalu ditampilkan sebagai panel terpisah. Jika data atau artefak tidak tersedia di Supabase, API mengembalikan status kosong/error—tidak memakai file data lokal sebagai fallback.

| Metode | Endpoint | Fungsi |
|---|---|---|
| GET | `/api/health` | Cek hidup + label SIMULASI |
| GET | `/api/meta` | Metadata proyek & disclaimer |
| GET | `/api/status?source=glofas` | Kesegaran sumber terpilih, status MQTT/gateway, buffer, sumber |
| GET | `/api/kpi?level=siaga&source=glofas` | 6 KPI (stasiun, desa, fasilitas, probabilitas, umur data) |
| GET | `/api/stations?source=glofas` | Mode GloFAS menampilkan 4 stasiun; mode `node` hanya menampilkan POS-SINTANG-01 dari Wokwi dengan telemetri ≤120 detik |
| GET | `/api/timeseries/{station_id}?days=14` | Riwayat + prakiraan GloFAS dari `public.external_api_observations`, node dari Supabase |
| GET | `/api/alerts?limit=30&source=glofas` | Alert CAP dari sumber terpilih, urut prioritas, agregasi |

`source` menerima `glofas` atau `node`; nilai default `glofas` dipakai jika parameter tidak disertakan.
| GET | `/api/geojson/{layer}?level=siaga` | Layer: `stations`, `villages`, `facilities`, `river`, `kabupaten`, `flood` |
| GET | `/api/spatial?level=siaga` | Bundle: desa terdampak, fasilitas ≤3 km, zona 2 km, prioritas |
| GET | `/api/spatial/proof` | `EXPLAIN` 3 kueri spasial + bukti indeks GiST |
| GET | `/api/model?source=glofas` | Prediksi 3 hari IT_Banjir untuk GloFAS Sintang |
| GET | `/api/model/it-banjir?source=node` | Prediksi IT_Banjir; mode `node` memakai debit Wokwi yang tersedia dan median training untuk fitur yang hilang (eksperimental) |
| GET | `/api/sources` | Status & atribusi tiap sumber (nyata vs SIMULASI) |
| GET | `/api/bmkg` | Prakiraan cuaca BMKG dari `kapuas.artifacts` (`bmkg:sintang`) |
| GET | `/api/fault/state` | Status buffer untuk uji gangguan |
| GET | `/api/fault/report?after=0` | Ringkasan integritas + baris `gateway_received` |
| POST | `/api/fault/broker?action=start\|stop\|restart` | Kontrol broker (uji R5) |

Dashboard hanya memanggil API lokal ini; **tidak ada** panggilan pihak ketiga dari
JavaScript (basemap Esri/OSM adalah tile peta, bukan data hidrologi).

---

## 9. Uji gangguan 5 langkah (R5)

Prasyarat: API hidup (sekaligus broker). Uji mematikan broker **sungguhan** selama
5 menit, mengamati buffer, menyalakan kembali, lalu memverifikasi integritas.

```powershell
python scripts/fault_test.py --duration 300 --warmup 15 --sample 10 --interval 1.0 --drain-timeout 360 --post-run 20
```

Keluaran: `logs/fault_test_<ts>.json` dan `.md` (LULUS/GAGAL otomatis), plus
`logs/fault_nodes_<ts>.log`. Log final yang lulus:
`logs/fault_test_20261130T190815Z.md`.

> Catatan Windows: node dihentikan lewat **stop-file** agar sempat menguras outbox.
> `terminate()` Windows membunuh proses tanpa cleanup.

---

## 10. Backup & restore 3-2-1

```powershell
.\stop_all.ps1   # disarankan, agar tidak ada perubahan selama checksum
python scripts/backup_restore.py --keep 3
```

Skrip logical backup JSON + geometri **EWKB** + gzip untuk schema `kapuas`, salinan
folder `backups/offline`, restore checksum di schema TERPISAH, lalu drop schema test.
**Tidak** `DROP`/mengubah `public` existing teammate. Off-site harus disalin
organisasi. Log `logs/restore_test_supabase_<ts>.md`. Hasil Supabase backup test:
**LULUS**, **15/15 tabel checksum cocok**. Historical DuckDB `logs/restore_test_*`
dilaporkan terpisah, bukan bukti backend current.

---

## 11. Struktur folder

```
config/            settings.py (sumber tunggal angka), mosquitto.conf
src/
  ingest/          fetch_hydro, fetch_bmkg, fetch_osm, build_static
  model/           features.py, train.py
  db/              db.py, schema_supabase.sql, load.py, queries.py (3 kueri spasial); schema.sql legacy
  edge/            node.py, buffer.py, gateway.py, broker.py
  api/             main.py (FastAPI + gateway tertanam)
  dashboard/       index.html, app.js, styles.css, vendor/leaflet
db/postgis/        schema.sql + queries.sql (deliverable produksi, GiST, SRID 4326)
scripts/           fault_test.py, backup_restore.py, reset_demo.py, run_demo.py
docs/              00–10 + arsitektur.png (diagram)
artifacts/         metrics.json, thresholds.json, model.joblib
data/raw/          cache Open API + metadata atribusi
data/processed/    layer statis, buffer edge; backup lokal legacy jika ada
logs/              log uji gangguan, restore, gateway
run_all.ps1 / stop_all.ps1
```

---

## 12. Sumber data & atribusi

| Sumber | Dipakai untuk | Lisensi/atribusi |
|---|---|---|
| **Open-Meteo Flood (GloFAS)** | Debit historis & prakiraan 3 hari | CC BY 4.0 · Copernicus EMS |
| **Open-Meteo Archive (ERA5)** | Hujan historis untuk pipeline dashboard lama; bukan fitur model IT_Banjir aktif | CC BY 4.0 · ECMWF |
| **Open-Meteo Forecast** | Cuaca operasional | CC BY 4.0 |
| **BMKG** | Prakiraan cuaca desa | Data publik BMKG (`data.bmkg.go.id`) |
| **OpenStreetMap / Overpass / Nominatim** | Sungai, titik & nama desa, fasilitas | © OpenStreetMap contributors, ODbL |
| **geoBoundaries** | Batas Kabupaten Sintang | CC BY 4.0 |

**SIMULASI (dibuat sendiri):** node sensor, pembacaan muka air/debit live, baterai,
RSSI, poligon desa (Voronoi dari titik OSM), dan poligon genangan (buffer sungai
per skenario).

---

## 13. Model dashboard lama (arsip evaluasi)

- Bagian ini mendokumentasikan pipeline eksperimen dashboard terdahulu; metriknya bukan model aktif.
- **Target:** `y[t]=1` bila `max(Q[t+1..t+3]) > Q90` (Q90 hanya dari data latih).
- **Split:** kronologis 70/15/15, purge 3 hari, `random_state=42`.
- **Kandidat:** baseline persistensi, Logistic Regression, Random Forest.
- **Pemilihan:** biaya validasi `cFP=1`, `cFN=10` → **logistic @ 0,30** (biaya 315).

Data uji (periode paling akhir, prevalensi 5,62%):

| Model | Presisi | Recall | Biaya |
|---|---:|---:|---:|
| **Logistic @ 0,30 (dipilih)** | **0,391** | **0,980** | **253** |
| Baseline persistensi | 0,892 | 0,733 | 403 |

Recall tinggi & presisi rendah adalah **konsekuensi sengaja** dari `cFN = 10·cFP`.
Detail protokol, tabel B1, per-stasiun, dan keterbatasan: `docs/02-Model-Evaluasi.md`.

**Model prediksi aktif.** `src/model/it_banjir.py` memuat
`IT_Banjir-main/IT_Banjir-main/models/flood_model.pkl` (Logistic Regression, 19 fitur,
horizon 3 hari) sebagai satu-satunya model yang dipakai dashboard. Mode GloFAS
menggunakan debit GloFAS Sintang (`STA-KPS-02`); fitur hulu `GLOFAS-KH` yang
tidak tersedia diimputasi median. Mode Node memakai ringkasan harian debit
Wokwi `POS-SINTANG-01`; riwayat yang belum cukup dan fitur hulu yang kosong
diimputasi median. Prediksi Node ditandai **eksperimental (simulasi)** karena
model dilatih pada distribusi GloFAS, bukan sensor Wokwi. Prediksi GloFAS
diterapkan pada stasiun target Sintang (`STA-KPS-02`); tiga stasiun GloFAS lain
tidak diberi prediksi individual dari model ini. Prediksi GloFAS tersimpan
sebagai `kapuas.artifacts['model:it_banjir']`; endpoint `/api/model` dan
`/api/model/it-banjir` menerima `source=glofas|node`.

Artefak dan baris historis model dashboard lama (`artifacts/model.joblib`,
`metrics.json`, `thresholds.json`, `kapuas.model_predictions`) tetap disimpan,
tetapi tidak lagi dipakai untuk KPI, tabel stasiun, alert prakiraan, atau panel model.

---

## 14. Deviasi & batasan (jujur)

1. **Basis data spasial.** Runtime memakai **Supabase PostgreSQL + PostGIS**.
   Schema runtime `kapuas` + `src/db/schema_supabase.sql`; SRID 4326, GiST,
   `timestamptz` UTC; `ST_DWithin`/`ST_Intersects`/`ST_Buffer`. Schema `public`
   existing teammate tidak disentuh. `db/postgis/` tetap template standalone;
   historical log DuckDB diberi label terpisah.
2. **Perangkat & telemetri = SIMULASI.** Logika ambang, buffer, antrean prioritas,
   dan pemutusan jaringan **benar-benar dijalankan**, tetapi sensornya skrip.
3. **Poligon genangan & batas desa = SIMULASI.** Titik/nama desa, sungai, fasilitas,
   dan batas kabupaten = nyata.
4. **Resolusi GloFAS ±5 km.** Dua stasiun berdekatan dapat berkorelasi tinggi; model
   bukan pengganti pengukuran lapangan.
5. **Pergeseran distribusi.** Prevalensi uji 5,62% vs validasi 25,77%; presisi uji
   lebih rendah. Model perlu dilatih ulang berkala.
6. **Satu jalur link di prototipe.** Redundansi link/broker dihitung di B4 dan
   dirancang, tetapi tidak diuji fisik di satu komputer.
7. **Bukan sistem operasional.** Jangan dipakai sebagai dasar keputusan nyata.

---

## 15. Troubleshooting

| Gejala | Penyebab & solusi |
|---|---|
| `Address already in use` / port 8090 sibuk | `.\stop_all.ps1`, atau `$env:API_PORT="8091"` |
| `DATABASE_URL` kosong | Isi connection string Supabase; jangan commit password |
| `EMAXCONNSESSION` | Kurangi `PGPOOL_MAX`; pakai transaction pooler port 6543; periksa pooler tim |
| `relation ... does not exist` | Jalankan `db.init_db()` / `python -m src.db.load`, periksa `KAPUAS_SCHEMA=kapuas` |
| `mosquitto tidak ditemukan` | Pasang Mosquitto atau tambahkan ke `PATH` |
| Dashboard "KONEKSI API TERPUTUS" | API mati; nyalakan `python -m src.api.main` + `DATABASE_URL` |
| Data tampak beku / "DATA TERAKHIR" | Node tidak berjalan atau broker mati; cek `/api/status` |
| Uji gangguan menyisakan 1 pesan | Node di-*hard kill*; gunakan stop-file (sudah otomatis di `fault_test.py`) |

---

## 16. Kontribusi & lisensi

Pembagian peran dan format tanda tangan ada di **`docs/07-Kontribusi.md`**
(placeholder nama/NIM diisi kelompok). Alat bantu AI digunakan untuk penulisan kode,
debugging, dan draf dokumen; semua angka diverifikasi terhadap `artifacts/metrics.json`
dan log uji.

Kode prototipe ini untuk keperluan akademik. Data pihak ketiga tetap tunduk pada
lisensi masing-masing (§12). **Tidak ada kunci API** yang disimpan di repo.
