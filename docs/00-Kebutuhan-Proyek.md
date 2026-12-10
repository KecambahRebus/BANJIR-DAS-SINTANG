# 00 — Penjabaran Kebutuhan Proyek (Requirement Breakdown)

**Mata kuliah:** SK3104 — IT in Disaster Management
**Judul:** Prototipe Sistem Peringatan Dini dan Dashboard Command Center (Simulasi)
**Jalur:** A — Banjir Daerah Aliran Sungai (DAS) Kapuas
**Lokasi studi:** Kabupaten Sintang, Kalimantan Barat
**Batas waktu:** 11 Desember 2026
**Status dokumen:** acuan kerja + matriks ketertelusuran (traceability)

---

## 0. Ringkasan Satu Paragraf

Kami membangun prototipe sistem peringatan dini banjir DAS Kapuas yang: (1) menarik data nyata dari Open-Meteo Flood/GloFAS, arsip ERA5, BMKG, dan OpenStreetMap; (2) melatih model klasifikasi time-series untuk memprediksi **debit melewati ambang siaga dalam 3 hari**; (3) mensimulasikan node sensor muka air yang tetap mengevaluasi ambang dan menyimpan data secara lokal saat jaringan putus; dan (4) menampilkan status, peta spasial, alert berjenjang, dan luaran model dalam satu layar Command Center untuk Pusdalops BPBD. Semua perangkat keras dan pembacaan sensor diberi label **SIMULASI**; data hidrologi, cuaca, batas wilayah, dan fasilitas berasal dari sumber nyata dan diatribusikan.

---

## 1. Aktor, Keputusan, dan Ukuran Sukses (R1)

| Item | Keputusan desain | Alasan |
|---|---|---|
| Pengguna utama | Kepala Pelaksana BPBD Kab. Sintang (pengambil keputusan) + operator Pusdalops (pengguna harian) | Dua peran berbeda: satu butuh ringkasan 5 detik, satu butuh detail operasional |
| Keputusan yang didukung | (a) Naik/tidak menaikkan status siaga; (b) desa & fasilitas mana yang disiapkan lebih dulu | Sesuai skenario Jalur A |
| Horizon | 3 hari ke depan (H+1…H+3) | Cukup untuk evakuasi & logistik, sesuai brief |
| Ukuran sukses terukur | Recall ≥ 0,80 pada ambang terpilih; precision ≥ 0,50; waktu paham status ≤ 5 detik (2 penguji luar); nol data hilang/duplikat pada uji gangguan; alarm lokal < 2 detik; buffer ≥ 72 jam | Dapat diuji, bukan klaim kualitatif |
| Format alert (5 field CAP) | **Apa** (judul), **Di mana** (area + desa), **Seberapa pasti** (probabilitas + tingkat keyakinan), **Tindakan** (instruksi), **Berlaku sampai** (valid_until) | Selaras field CAP: `headline`, `areaDesc`, `certainty`, `instruction`, `expires` |
| Tingkat alert | 3 tingkat: **WASPADA** (kuning), **SIAGA** (oranye), **AWAS** (merah) + status **NORMAL** | Brief meminta alert tiga tingkat; bentuk/ikon berbeda agar tidak hanya warna |

**Definisi ambang (akan divalidasi di R2):**
- Ambang siaga = **persentil ke-90 debit harian historis** per stasiun (GloFAS).
- Ambang waspada = persentil ke-75; ambang awas = persentil ke-95.
- Justifikasi: Q90 adalah definisi "kejadian tidak biasa" yang lazim, cukup jarang agar alarm tidak mubazir, cukup sering agar ada sampel latih. Sensitivitas Q80/Q90/Q95 dilaporkan.

---

## 2. Data dan Model (R2)

### 2.1 Sumber data (inventaris + atribusi)

| # | Data | Sumber nyata | Lisensi/atribusi | Peran | Status |
|---|---|---|---|---|---|
| D1 | Debit sungai historis & prakiraan | Open-Meteo Flood API (GloFAS, ±5 km) | CC BY 4.0 — "Open-Meteo / GloFAS (Copernicus EMS)" | Fitur + label + prakiraan | WAJIB |
| D2 | Hujan historis harian | Open-Meteo Archive (ERA5) | CC BY 4.0 — "Open-Meteo / ERA5 (ECMWF)" | Fitur lag/rolling | WAJIB |
| D3 | Prakiraan cuaca per desa | BMKG `api.bmkg.go.id/publik/prakiraan-cuaca` | BMKG wajib dicantumkan | Konteks dashboard | WAJIB |
| D4 | Batas kabupaten/kecamatan/desa | OSM Overpass / geoBoundaries | ODbL (OSM) / CC BY 4.0 | Analisis spasial | WAJIB |
| D5 | Fasilitas (RS, puskesmas, sekolah, posko) | OpenStreetMap Overpass | ODbL © OpenStreetMap contributors | ST_DWithin | WAJIB |
| D6 | Geometri sungai | OpenStreetMap `waterway=river` | ODbL | Buffer zona waspada | WAJIB |
| D7 | Poligon genangan | **SIMULASI**: dihasilkan dari skenario debit Q90/Q95 + buffer sungai; jalur impor QGIS/PetaBencana disediakan | — (label SIMULASI) | ST_Intersects | SIMULASI |
| D8 | Pembacaan muka air tiap menit | **SIMULASI**: skrip node | — (label SIMULASI) | Uji offline-first | SIMULASI |
| D9 | Level baterai, RSSI | **SIMULASI** | — | Power/duty cycle | SIMULASI |

**Aturan label:** setiap angka/grafik dari D7–D9 wajib berlabel `SIMULASI` di dashboard dan laporan. Data D1–D6 menampilkan atribusi sumber + waktu ambil.

**Cache & batas permintaan:** semua respons API disimpan di `data/raw/` + tabel `source_status`; TTL 30 menit untuk prakiraan, 24 jam untuk arsip; retry backoff; tidak ada panggilan API langsung dari browser.

### 2.2 Fitur (anti-leakage)

Pada hari `t` hanya memakai informasi ≤ `t`:
- Lag debit: `Q[t-1..t-14]`
- Rolling debit: mean/std/min/max jendela 3/7/14/30
- Lag hujan: `P[t-1..t-14]`
- Rolling hujan: sum 3/7/14/30, hari kering berturut-turut
- Kalender: sin/cos hari-dalam-tahun
- (Opsional) perubahan debit 1/3/7 hari

**Label:** `y[t] = 1` bila `max(Q[t+1..t+3]) > ambang_Q90` (dihitung dari periode latih saja).

### 2.3 Protokol evaluasi

| Aturan | Implementasi |
|---|---|
| Split kronologis | 70% latih / 15% validasi / 15% uji, urut waktu |
| Jeda (purge) | 3 hari di setiap batas split = horizon, mencegah label bocor |
| Scaler/imputer | Hanya `fit` pada data latih, dibungkus `Pipeline` |
| Baseline | Persistensi: prediksi "melewati ambang" bila `Q[t] > ambang` |
| Model pembanding | Logistic Regression (terinterpretasi) + Random Forest `class_weight='balanced'` |
| Metrik | Confusion matrix, precision, recall, F1 pada ambang probabilitas 0,5 / 0,3 / 0,1 |
| Biaya | `cFP = 1`, `cFN = 10` (kejadian terlewat 10× lebih mahal: nyawa & logistik); total = FP·cFP + FN·cFN |
| Jebakan akurasi | Kelas tidak seimbang → akurasi tinggi bisa menyesatkan; laporkan juga baseline "selalu tidak banjir" dan prevalence |
| Seed | Tetap (`random_state=42`), skrip dapat dijalankan ulang |

**Bukti:** `src/model/train.py`, `artifacts/model.joblib`, `artifacts/metrics.json`, tabel B1 otomatis di `docs/02-Model-Evaluasi.md`.

---

## 3. Arsitektur Tahan Putus (R3)

### 3.1 Diagram wajib
Satu halaman, alur **sumber → ingestion → penyimpanan → API → presentasi**, dengan lapisan **edge / fog / cloud** ditandai, serta buffer, sinkronisasi, backup, failover. → `docs/01-Arsitektur.md` (Mermaid) + `docs/arsitektur.png` (hasil render).

### 3.2 Prinsip
**Alarm lokal tidak boleh bergantung pada cloud.** Node mengevaluasi ambang sendiri dan membunyikan alarm dari buffer lokal.

### 3.3 Alur offline-first satu pembacaan (wajib, dapat ditunjukkan)

1. Baca sensor → bentuk pesan dengan `msg_id` unik (UUIDv7/ULID) + `ts_utc` + `seq`.
2. **Tulis ke buffer lokal SQLite (WAL) sebelum apa pun** (write-ahead, tahan proses mati).
3. Evaluasi ambang lokal → jika terlampaui, buat baris `alarm` (prioritas tertinggi) **segera**.
4. Masukkan ke **outbox berprioritas**: (1) alarm, (2) telemetri terbaru, (3) riwayat.
5. Kirim via **MQTT QoS 1**, retry **exponential backoff** + jitter.
6. Hapus/`mark sent` **hanya setelah PUBACK**.
7. Penerima **idempoten**: `INSERT ... ON CONFLICT(msg_id) DO NOTHING`.
8. **Buffer penuh:** buang telemetri tertua lebih dulu; **alarm yang belum terkirim tidak pernah dibuang**.

### 3.4 Perhitungan buffer 72 jam (Lampiran B2)
`Total = jumlah sensor × ukuran pesan × pesan/menit × 60 × jam putus`
→ 4 node × 220 B × 1/min × 60 × 72 = **3.801.600 B ≈ 3,80 MB** (agregat; ≈ 0,95 MB per node); + overhead SQLite/WAL 2× → **7,6 MB**; alokasi kode **64 MB per node** (`BUFFER_ALLOC_MB`) sehingga margin sangat besar. Detail di `docs/05-Hitungan-Resiliensi.md`.

### 3.5 Backup 3-2-1 + uji restore
- 3 salinan: (1) DB aktif, (2) dump harian ke folder lain, (3) salinan offline (USB/arsip terkompresi).
- 2 media berbeda; 1 off-site/offline.
- **Uji restore nyata**: salin DB → buka di proses terpisah → bandingkan jumlah baris & checksum. Dicatat di `logs/restore_test_*.md`.

### 3.6 SPOF (minimal 3) + mitigasi

| SPOF | Dampak | Mitigasi |
|---|---|---|
| Daya PLN di posko | Fog/gateway mati | Baterai + panel surya, power budget (B3), auto-restart |
| Satu broker MQTT | Data berhenti masuk | Buffer lokal di node, broker cadangan, store-and-forward |
| Satu basis data | Dashboard buta | Dump terjadwal + restore teruji, replika baca |
| Link seluler/LoRa | Node terisolasi | Alarm lokal tetap jalan; antrean keluar; dua jalur link |
| DNS/akun cloud | Layanan tidak dapat diakses | Sistem inti on-premise, tidak bergantung DNS publik |
| Orang (satu operator) | Tidak ada yang membaca alarm | Runbook, minimal 2 operator terlatih, eskalasi otomatis |

### 3.7 Power budget (B3)
`I_avg = I_aktif·D + I_tidur·(1−D)`; `Umur = (Kapasitas·derating) / I_avg`.
Nilai arus dari datasheet (ESP32, JSN-SR04T, SX1276) atau asumsi eksplisit. Hitung juga biaya duty cycle: deteksi lebih lambat.

### 3.8 Availability (B4)
Serial: `A = ΠAi`; Paralel: `A = 1 − Π(1−Ai)`, hanya bila kegagalan **independen**. Skenario: node × link × broker × API; bandingkan dengan link ganda.

### 3.9 RPO/RTO awal

| Fungsi | RPO | RTO | Justifikasi |
|---|---|---|---|
| Alarm | 0 (tidak boleh hilang) | ≤ 5 menit (lokal) | Keselamatan |
| Arsip telemetri | ≤ 1 jam | ≤ 4 jam | Analisis, bukan real-time |
| Dashboard | ≤ 5 menit | ≤ 30 menit | Keputusan operasional |

### 3.10 Checklist 8 pertanyaan (Lampiran D)
Dijawab ya/tidak/sebagian + bukti pada diagram, di `docs/05-Hitungan-Resiliensi.md`.

---

## 4. Dashboard Command Center (R4)

| Kebutuhan | Rancangan |
|---|---|
| Teknologi | Web **HTML + Leaflet + GeoJSON** (tanpa build step); backend FastAPI |
| Tata letak | Baris status & kesegaran data di atas → 6 KPI → peta ≥ 50% layar + panel alert berprioritas → detail (grafik, tabel stasiun, sumber) |
| Luaran model | Probabilitas 3 hari di KPI + badge per stasiun + garis prakiraan di grafik |
| Kontras | ≥ 4,5:1 (diverifikasi; teks utama #F2F6FA di latar #0B1220) |
| Bukan hanya warna | Ikon bentuk berbeda (segitiga/lingkaran/belah ketupat) + label teks tingkat |
| Alert | 3 tingkat + agregasi per wilayah; urut prioritas; field CAP |
| ≥ 2 Open API nyata | Open-Meteo Flood, Open-Meteo Archive (ERA5), BMKG, OSM/Overpass — dengan atribusi, cache, penanganan 429/timeout |
| Peta dari DB sendiri | Browser hanya memanggil `/api/geojson/*`; tidak ada panggilan pihak ketiga dari JS |
| PostGIS | SRID 4326, indeks GiST, `timestamptz` UTC, ditampilkan WIB (UTC+7) |
| 3 kueri spasial | `ST_DWithin` (fasilitas ≤ 3 km dari genangan) → prioritas fasilitas; `ST_Intersects` (desa ∩ genangan) → desa terdampak; `ST_Buffer` (zona waspada 2 km) → desa/fasilitas dalam zona |
| Bukti indeks | `EXPLAIN` menunjukkan index scan (R-Tree/GiST) |
| Sumber gagal | Tampilkan "DATA TERAKHIR + X menit lalu" + banner peringatan; peta tetap berisi layer terakhir |
| Uji 5 detik | 2 orang di luar kelompok; formulir + hasil di `docs/06-Uji-5-Detik.md` |

**Backend runtime:** **Supabase PostgreSQL + PostGIS**, schema terpisah `kapuas`, SRID 4326 + GiST, UTC. Folder `db/postgis/` tetap template standalone; schema runtime `src/db/schema_supabase.sql`. Public existing teammate tidak disentuh.

---

## 5. Uji Gangguan (R5)

| Langkah | Aksi | Bukti yang harus terlihat |
|---|---|---|
| 1 | Kondisi normal | Data mengalir node → broker → gateway → DB → dashboard |
| 2 | Putus link 5–10 menit | Hentikan broker (pemutusan sungguhan), bukan sekadar flag |
| 3 | Selama putus | Alarm lokal tetap dibuat; buffer bertambah; dashboard menampilkan "DATA TERAKHIR" + peringatan, bukan peta kosong |
| 4 | Pemulihan | Antrean dikirim ulang; **alarm lebih dulu**, lalu telemetri terbaru, lalu riwayat |
| 5 | Verifikasi | Jumlah baris sebelum/sesudah, `sent = received`, duplikat = 0 |
| Opsional | Matikan proses node lalu nyalakan | Buffer tetap ada (SQLite, bukan memori) |
| Opsional | Blokir API sumber | Dashboard memakai cache + label "data terakhir" |

**Bukti:** `logs/fault_test_*.csv` + `docs/04-Uji-Gangguan.md` (diisi otomatis oleh skrip uji).

---

## 6. Peta Simulasi (Bagian 5 brief)

| Perangkat nyata | Pengganti simulasi | Yang tetap nyata |
|---|---|---|
| Sensor/mikrokontroler ESP32 | Skrip Python node (ID, waktu, noise, baterai) | Logika ambang, buffer, antrean prioritas, alarm |
| Link LoRa/seluler | MQTT lokal + tombol putus (stop broker) | Pemutusan sungguhan saat uji |
| Gateway/fog posko | Mosquitto + SQLite edge di satu komputer | Penyimpanan sementara + sinkron ulang |
| Cloud | Supabase PostgreSQL/PostGIS + dashboard | Sinkronisasi + backup diuji restore |
| Baterai/panel surya | Perhitungan + level baterai disimulasikan | Hitungan datasheet/asumsi eksplisit |
| Data lapangan | Arsip untuk latih + API terbaru untuk dashboard | Dashboard menampilkan data nyata terbaru + "data terakhir" |

---

## 7. Showcase & Deliverables

**Demo 8 menit:** masalah & keputusan (1') → arsitektur (2') → model & ambang (2') → dashboard + uji gangguan (3'). **Q&A 4 menit**; setiap anggota menjelaskan bagiannya. **Cadangan:** rekaman layar 3–5 menit. Naskah, shot list, dan checklist ada di `docs/08-Showcase.md`.

| Berkas | Isi | Format |
|---|---|---|
| Laporan akhir | Kerangka Lampiran A, maks 15 hal + lampiran | PDF/MD |
| Diagram arsitektur | 1 halaman edge/fog/cloud + buffer/sync/backup/failover | PNG/PDF |
| Paket kode | Skrip model, skema & kueri PostGIS, dashboard, README, data contoh kecil, tanpa kunci API | ZIP/repo |
| Tabel hitungan & log uji | B1–B5 | Dalam laporan |
| Catatan kontribusi | B6 | Dalam laporan |
| Rekaman demo | 3–5 menit | MP4 |

---

## 8. Aturan Main (compliance)

- **Integritas:** semua rujukan, kode contoh, alat bantu AI dicantumkan.
- **Data jujur:** data sintetis berlabel; hasil buruk dilaporkan, tidak disembunyikan.
- **Kunci/kredensial:** hanya dari environment variable; tidak masuk repo/laporan/layar. (Proyek ini memakai API tanpa kunci; tetap disediakan `.env.example`.)
- **Atribusi & lisensi:** BMKG, Open-Meteo/GloFAS/ERA5, © OpenStreetMap contributors; PetaBencana CC BY-NC (non-komersial).
- **Bukan sistem resmi:** banner permanen "PROTOTIPE PEMBELAJARAN — BUKAN DASAR KEPUTUSAN NYATA".
- **Kerja tim:** pembagian peran di B6 sejak awal.

---

## 9. Matriks Ketertelusuran (Requirement → Artefak)

| ID | Kebutuhan | Artefak | Status |
|---|---|---|---|
| R1.1–R1.5 | Pengguna, keputusan, horizon, sukses, format alert | `docs/00` §1, dashboard alert | ✅ |
| R2.1 | Inventaris data + atribusi | `data/raw/*/metadata.json`, `/api/sources` | ✅ |
| R2.2 | Label SIMULASI | badge dashboard, `config`, README | ✅ |
| R2.3 | Fitur tanpa leakage | `src/model/features.py` | ✅ |
| R2.4 | Split kronologis + jeda 3 hari | `src/model/train.py` | ✅ |
| R2.5 | Pipeline scaler/imputer | `src/model/train.py` | ✅ |
| R2.6 | Baseline + pembanding | `artifacts/metrics.json` | ✅ |
| R2.7 | 3 ambang + biaya | `docs/02-Model-Evaluasi.md` (B1) | ✅ |
| R2.8 | Jebakan akurasi | `docs/02` §Keterbatasan | ✅ |
| R3.1 | Diagram arsitektur | `docs/01-Arsitektur.md`, `docs/arsitektur.png` | ✅ |
| R3.2 | Alarm lokal | `src/edge/node.py` | ✅ |
| R3.3 | Alur offline-first | `src/edge/outbox.py` + uji | ✅ |
| R3.4 | Buffer 72 jam | `docs/05` (B2) | ✅ |
| R3.5 | Backup 3-2-1 + restore | `scripts/backup_restore.py`, log | ✅ |
| R3.6 | ≥3 SPOF | `docs/05` | ✅ |
| R3.7 | Power budget | `docs/05` (B3) | ✅ |
| R3.8 | Availability | `docs/05` (B4) | ✅ |
| R3.9 | RPO/RTO | `docs/05` | ✅ |
| R3.10 | Checklist 8 | `docs/05` | ✅ |
| R4.1–R4.3 | Dashboard, tata letak, aksesibilitas | `src/dashboard/` | ✅ |
| R4.4 | ≥2 API + cache + atribusi | `src/ingest/`, `/api/sources` | ✅ |
| R4.5 | PostGIS 4326/GiST/UTC | `kapuas`, `src/db/schema_supabase.sql`, `db/postgis/` | ✅ |
| R4.6 | 3 kueri + indeks | `src/db/queries.py`, `/api/spatial-proof` | ✅ |
| R4.7 | Fallback sumber gagal | banner + `/api/status` | ✅ |
| R4.8 | Uji 5 detik | `docs/06` | ⬜ (perlu 2 penguji) |
| R5.1–R5.5 | Uji gangguan | `scripts/fault_test.py`, log | ✅ |
| B6 | Kontribusi anggota | `docs/07-Kontribusi.md` | ⬜ (isi nama/NIM) |
| §5 | Peta simulasi | `docs/00` §6 | ✅ |
| §6 | Showcase + rekaman | `docs/08-Showcase.md` | ✅ dokumen · ⬜ rekaman |
| §8 | Aturan main | README + banner | ✅ |

> Tanda ⬜ = butuh data/aksi manusia (nama anggota, penguji, rekaman), bukan pekerjaan kode.
