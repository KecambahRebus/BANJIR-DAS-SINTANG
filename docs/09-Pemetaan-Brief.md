# 09 — Pemetaan Brief UAS ke Sistem (Requirement → Implementasi)

**Mata kuliah:** SK3104 — IT in Disaster Management
**Brief:** *Proyek Akhir Kelompok — Prototipe Sistem Peringatan Dini dan Dashboard Command Center (Simulasi)*
**Jalur yang dipilih:** A — Banjir DAS Kapuas (Sintang, Kalimantan Barat)
**Sistem:** **SIGAP KAPUAS**
**Batas waktu:** 11 Desember 2026

Dokumen ini menjawab satu pertanyaan: **"Brief meminta X — di sistem kami, X itu apa dan di mana buktinya?"**
Semua angka di sini diambil dari kode/log, bukan karangan. Sumber angka tunggal: `config/settings.py`.

---

## 0. Peta bagian brief → status

| Bagian brief | Isi | Status sistem |
|---|---|---|
| 1 | Gambaran Proyek | ✅ dijawab |
| 2 | Ketentuan Umum (kelompok, simulasi, data, alat) | ✅ dijawab |
| 3 | Dua Jalur Proyek → **Jalur A** | ✅ dipilih A |
| 4 | **Lima Komponen Wajib (R1–R5)** | ✅ R1–R5 terpenuhi (rinci di §4) |
| 5 | Peta Simulasi (pengganti perangkat nyata) | ✅ dijawab |
| 6 | Showcase | ✅ naskah siap; ⬜ rekaman MP4 |
| 7 | Yang Dikumpulkan | ✅ 4 dari 6 siap; ⬜ MP4 & PDF final |
| 8 | Aturan Main | ✅ dipatuhi |
| Lamp. A | Kerangka laporan 8 bab | ✅ bahan lengkap di `docs/00–09` |
| Lamp. B | Tabel B1–B6 | ✅ B1–B5 terisi; ⬜ B6 nama/NIM |
| Lamp. C | Daftar periksa pengumpulan | 9/11 ✅ |
| Lamp. D | 8 pertanyaan resiliensi + 6 UI | ✅ dijawab |

> Tanda ⬜ = butuh aksi manusia (nama anggota, penguji luar, rekaman), bukan kode.

---

## 1. Bagian 1 — Gambaran Proyek

**Yang diminta brief:** prototipe yang menyatukan (a) pengambilan data nyata, (b) ML prediksi, (c) sistem yang tetap hidup saat jaringan putus, (d) dashboard keputusan satu layar untuk BPBD.

**Yang dipakai sistem:**

| Unsur brief | Implementasi | Bukti |
|---|---|---|
| Ambil data nyata | 6 sumber nyata: Open-Meteo Flood (GloFAS), Open-Meteo Archive (ERA5), Open-Meteo Forecast, BMKG, OSM Overpass/Nominatim, geoBoundaries | `src/ingest/`, `data/raw/`, `/api/sources` |
| ML prediksi aktif | IT_Banjir Logistic Regression, 19 fitur, target risiko debit GloFAS Sintang > P90 dalam 3 hari; input Wokwi eksperimental | `src/model/it_banjir.py`, `IT_Banjir-main/IT_Banjir-main/models/flood_model.pkl` |
| Tetap hidup saat putus | Node edge: SQLite WAL → evaluasi ambang lokal → outbox prioritas → MQTT QoS 1 → ACK end-to-end | `src/edge/`, `logs/fault_test_*.md` |
| Dashboard satu layar | HTML + Leaflet + FastAPI, 6 KPI, peta ≥50% layar, alert CAP | `src/dashboard/`, `http://127.0.0.1:8090/` |
| Konteks Kalbar | Kab. Sintang, 4 stasiun AWLR di aliran utama Kapuas | `config/settings.py` |

**Satu kalimat sistem:** *mengambil debit GloFAS nyata, memprediksi peluang melewati ambang siaga dalam 3 hari, tetap mencatat & memberi alarm saat broker mati, lalu menampilkan desa/fasilitas prioritas di satu layar Command Center.*

Pipeline `src/model/train.py` dan `artifacts/model.joblib` adalah evaluasi lama yang diarsipkan; dashboard aktif tidak menggunakannya.

---

## 2. Bagian 2 — Ketentuan Umum

| Ketentuan brief | Yang dilakukan sistem | Bukti |
|---|---|---|
| Kelompok 3–4 orang, peran tercatat (B6) | Kerangka peran sudah disiapkan | `docs/07-Kontribusi.md` (⬜ isi nama/NIM) |
| Semua perangkat disimulasikan + label **SIMULASI** | Node sensor, pembacaan, level baterai, RSSI, poligon genangan diberi label | badge dashboard, `config.SIM_LABEL`, `/api/health` |
| Minimal **satu** sumber data nyata; sintetis hanya pelengkap | 6 sumber nyata; sintetis hanya untuk perangkat & poligon genangan | `/api/sources`, `data/raw/*/metadata.json` |
| Alat: Python/scikit-learn, PostgreSQL+PostGIS, MQTT, Leaflet, QGIS | Python 3.14 + scikit-learn, Mosquitto, Leaflet, Supabase PostgreSQL + PostGIS (runtime `kapuas`, GiST) | `requirements.txt`, `db/postgis/` |

---

## 3. Bagian 3 — Jalur A: Banjir DAS Kapuas

| Unsur Jalur A | Permintaan brief | Implementasi sistem |
|---|---|---|
| Skenario | Tim IT Pusdalops BPBD Sintang/Kapuas Hulu | Kab. Sintang, koridor 168 km Sungai Kapuas |
| Keputusan | Naik/tidak status siaga; desa & fasilitas mana disiapkan | KPI status + `/api/spatial` (desa terdampak, fasilitas ≤3 km, prioritas) |
| Horizon | 3 hari | `HORIZON_DAYS = 3`, label `max(Q[t+1..t+3])` |
| Data nyata | GloFAS, BMKG, ERA5, batas desa, poligon genangan, fasilitas OSM | Semua ada; poligon genangan = **SIMULASI** (buffer sungai) |
| Simulasi perangkat | Node muka air tiap menit lewat MQTT + buffer + antrean | `src/edge/node.py` (demo 2–5 s/tick, produksi 60 s) |
| Model | "debit melewati ambang" 3 hari; fitur lag/rolling; banding baseline | Logistic@0.3 vs baseline persistensi (rinci di §4 R2) |
| Dashboard | titik sungai, genangan, desa (ST_Intersects), fasilitas (ST_DWithin), zona (ST_Buffer), KPI, alert berjenjang | `/api/geojson/*`, `/api/spatial`, 3 kueri terbukti pakai indeks |
| Catatan jujur | debit GloFAS pengganti muka air lokal; grid ±5 km bisa meleset | ditulis di README §14 dan `docs/00` §2.1 |

---

## 4. Bagian 4 — Lima Komponen Wajib (inti penilaian)

### R1 — Masalah dan Keputusan

| Yang diminta | Implementasi |
|---|---|
| Pengguna | Kepala Pelaksana BPBD (keputusan) + operator Pusdalops (harian) |
| Keputusan | (a) naik/tidak status siaga; (b) desa & fasilitas mana didahulukan |
| Horizon | 3 hari (H+1…H+3) |
| Ukuran sukses terukur | recall ≥0,80 → **0,98**; precision ≥0,50 → **0,39** (jujur di bawah target, lihat R2); status paham ≤5 s (⬜ uji 2 penguji); 0 data hilang/duplikat (**terbukti**); alarm lokal <2 s; buffer ≥72 jam (**3,8 MB vs 64 MB/node**) |
| Format alert 5 field CAP | `headline` (apa) · `areaDesc` (di mana) · `certainty`+probabilitas (seberapa pasti) · `instruction` (tindakan) · `expires` (berlaku sampai) |
| 3 tingkat alert | **WASPADA** (kuning/segitiga) · **SIAGA** (oranye/lingkaran) · **AWAS** (merah/belah ketupat) + NORMAL; bentuk & label, bukan hanya warna |

Bukti: `docs/00` §1, `/api/alerts`, panel alert dashboard.

### R2 — Data dan Model dengan Evaluasi Jujur

| Yang diminta | Implementasi | Angka nyata |
|---|---|---|
| Catat sumber + atribusi; label sintetis | 9 dataset (D1–D9), 6 nyata / 3 SIMULASI | `/api/sources` |
| Fitur lag/rolling tanpa leakage | 48 fitur: lag Q 1–14, roll 3/7/14/30 (mean/std/min/max), lag hujan, roll hujan, dry days, kalender | `src/model/features.py` |
| Split kronologis + jeda = horizon | 70/15/15 per tanggal, purge 3 hari | train 12.124 · val 2.588 · test 2.596 baris |
| Scaler/imputer hanya latih | `Pipeline`, fit hanya di train | `src/model/train.py` |
| Baseline + pembanding | baseline persistensi + Logistic + Random Forest | 3 model × 3 ambang |
| Confusion matrix, P/R/F1, ≥3 ambang, biaya | cFP=1, cFN=10; ambang 0,5/0,3/0,1 | lihat tabel di bawah |
| Jebakan akurasi | prevalence uji 5,62% vs val 25,77%; baseline "selalu tidak banjir" dilaporkan | `docs/02` §Keterbatasan |
| Seed tetap, bisa dijalankan ulang | `random_state=42` | `python -m src.model.train` |

**Hasil uji (periode paling akhir, bukan acak):**

| Model | Ambang | TP | FP | FN | TN | Precision | Recall | F1 | Biaya |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Logistic** | **0,3** | 143 | 223 | 3 | 2227 | **0,391** | **0,980** | 0,559 | **253** |
| Logistic | 0,5 | 137 | 139 | 9 | 2311 | 0,496 | 0,938 | 0,649 | 229 |
| Logistic | 0,1 | 145 | 358 | 1 | 2092 | 0,288 | 0,993 | 0,447 | 368 |
| Baseline persistensi | 0,5 | 107 | 13 | 39 | 2437 | 0,892 | 0,733 | 0,805 | 403 |

> **Pilihan:** logistic@0,3 dipilih di **validasi** (biaya 315) lalu dilaporkan apa adanya di uji (biaya 253, lebih baik dari baseline 403). Precision uji 0,39 memang di bawah target 0,50 — ditulis jujur, tidak disembunyikan.

**Ambang per stasiun (Q75/Q90/Q95 dari data latih saja):**

| Stasiun | Waspada (Q75) | Siaga (Q90) | Awas (Q95) |
|---|---:|---:|---:|
| STA-KPS-01 Hulu Kapuas | 3.197,9 | 3.915,5 | 4.344,1 |
| STA-KPS-02 Sintang | 3.627,7 | 4.435,1 | 4.907,5 |
| STA-KPS-03 Tanjung Perada | 5.635,4 | 6.806,7 | 7.602,3 |
| STA-KPS-04 Nanga Sepauk | 5.635,4 | 6.822,4 | 7.619,8 |

Bukti: `artifacts/metrics.json`, `artifacts/thresholds.json`, `docs/02-Model-Evaluasi.md` (B1).

### R3 — Arsitektur Tahan Putus

| Yang diminta | Implementasi | Bukti |
|---|---|---|
| Diagram 1 halaman sumber→ingestion→simpan→API→presentasi, lapisan edge/fog/cloud, buffer/sync/backup/failover | Mermaid + PNG | `docs/01-Arsitektur.md`, `docs/arsitektur.png` |
| Alarm lokal tidak bergantung cloud | Ambang dievaluasi di `node.py`, alarm dibuat dari buffer lokal | 64 alarm dibuat saat broker mati |
| Alur offline-first 8 langkah | (1) msg_id+ts_utc+seq → (2) tulis SQLite WAL **sebelum** publish → (3) evaluasi ambang → (4) outbox prioritas alarm>baru>riwayat → (5) MQTT QoS 1 + backoff jitter → (6) hapus hanya setelah **ACK end-to-end** → (7) `ON CONFLICT(msg_id) DO NOTHING` → (8) buffer penuh buang telemetri tertua, alarm tidak pernah dibuang | `src/edge/outbox.py`, `buffer.py`, `gateway.py` |
| Buffer 72 jam (B2) | 4 × 220 B × 1/min × 60 × 72 = **3.801.600 B ≈ 3,80 MB**; + WAL 2× ≈ 7,6 MB; alokasi **64 MB/node** (margin >60×) | `docs/05` (B2) |
| Backup 3-2-1 + 1× uji restore | Salin DB → gzip → buka di proses terpisah → bandingkan baris + checksum | `logs/restore_test_20261130T191834Z.md`: **11/11 tabel cocok**, 12.044 KiB → 833,8 KiB |
| ≥3 SPOF + mitigasi | 6 SPOF: daya PLN, broker, DB, link, DNS/akun, orang | `docs/05` §SPOF |
| Power budget + derating + duty (B3) | I_avg = 120×0,02 + 0,05×0,98 = **2,449 mA**; umur 8.000/2,449 ≈ **136 hari**; biaya duty: deteksi bisa telat ±50 menit | `docs/05` (B3) |
| Availability serial/paralel + syarat independensi (B4) | Tunggal **96,93%**; link ganda 98,88%; broker ganda 97,41%; keduanya **99,38%** | `docs/05` (B4) |
| RPO/RTO awal | Alarm RPO **0**, RTO ≤5 menit; arsip RPO ≤1 jam, RTO ≤4 jam; dashboard RPO ≤5 menit, RTO ≤30 menit | `docs/05` §RPO/RTO |
| Checklist 8 pertanyaan (Lamp. D) | 6 "Ya", 2 "Sebagian" (link kedua & operator cadangan) + bukti | `docs/05` §Checklist |

### R4 — Dashboard Command Center

| Yang diminta | Implementasi | Bukti |
|---|---|---|
| Salah satu: Node-RED / Grafana / web HTML+Leaflet | Web HTML + Leaflet + GeoJSON, tanpa build step; backend FastAPI | `src/dashboard/` |
| Status & kesegaran di atas, 4–6 KPI, peta ≥½ layar, alert prioritas, detail di bawah | Banner status + 6 KPI + peta + panel alert + panel detail | dashboard live |
| Luaran model tampil | Probabilitas 3 hari di KPI + badge stasiun + garis prakiraan grafik | `/api/kpi`, `/api/stations` |
| Kontras ≥4,5:1 | teks #F2F6FA di latar #0B1220 | `docs/00` §4 |
| Tidak hanya warna | bentuk ikon berbeda + label teks tingkat | dashboard |
| Alert 3 tingkat + teragregasi | 3 tingkat + NORMAL, urut prioritas, agregasi per wilayah | `/api/alerts` |
| ≥2 Open API nyata + atribusi + cache + batas permintaan | 6 sumber; TTL 30 menit prakiraan / 24 jam arsip; backoff; `source_status` | `src/ingest/`, `/api/sources` |
| Peta dari DB sendiri, bukan API dari browser | JS hanya memanggil `/api/geojson/*` | `src/dashboard/app.js` |
| PostGIS: SRID 4326, GiST, UTC disimpan / WIB tampil | Supabase PostGIS + runtime schema `kapuas`, `timestamptz` UTC, tampil WIB | `db/postgis/schema.sql`, `src/db/schema.sql` |
| 3 kueri: ST_DWithin (meter), ST_Intersects, ST_Buffer + tunjukkan indeks | 3/3 `index_used = True` | `/api/spatial/proof` |
| Sumber gagal → "data terakhir" + peringatan | banner stale, data_age_s, status per sumber | `/api/status` |
| Uji 5 detik 2 orang luar | formulir & rubrik siap | `docs/06` (⬜ perlu 2 penguji) |

**3 kueri spasial → keputusan:**

| Kueri | Keputusan yang dijawab | Hasil saat ini |
|---|---|---|
| `ST_DWithin` (prefilter RTree derajat + jarak UTM meter) | fasilitas mana yang disiapkan lebih dulu (≤3 km dari genangan) | **8 fasilitas**, 3 kritis |
| `ST_Intersects` (desa ∩ genangan) | desa mana yang terdampak | **32 desa** |
| `ST_Buffer` 2 km + `ST_Intersects` | desa/fasilitas dalam zona waspada | **51 desa** dalam zona |

> **Backend:** runtime memakai **Supabase PostgreSQL + PostGIS** schema `kapuas`. `db/postgis/schema.sql` + `queries.sql` tetap template standalone; schema runtime `src/db/schema_supabase.sql`. README §14 + `docs/11`.

### R5 — Uji Gangguan 5 Langkah

| Langkah | Aksi | Yang terjadi (log final) |
|---|---|---|
| 1 | Kondisi normal | data mengalir node → broker → gateway → DB → dashboard |
| 2 | Putus link 5–10 menit | broker **benar-benar dimatikan 300 detik** |
| 3 | Selama putus | alarm lokal tetap dibuat (**64** di node), buffer naik ke **1.231** pesan, dashboard "DATA TERAKHIR" (age maks 297 s) |
| 4 | Pemulihan | reconnect 23,7 s; alarm dikirim **lebih dulu** (8 alarm pertama), lalu telemetri; RTO **114,4 s** |
| 5 | Verifikasi | **hilang = 0**, **baris duplikat = 0**, alarm sampai di DB **84/84**, urutan tanpa lubang |

**Hasil: LULUS 10/10** — `logs/fault_test_20261130T190815Z.md`.
Opsional yang juga dibuktikan: matikan proses node → buffer SQLite tetap ada (bukan memori).

---

## 5. Bagian 5 — Peta Simulasi (pengganti perangkat nyata)

| Perangkat nyata | Pengganti di sistem | Yang tetap nyata |
|---|---|---|
| ESP32 / sensor | `src/edge/node.py` (ID, waktu, noise, baterai, RSSI) | logika ambang, buffer, antrean prioritas, alarm |
| Link LoRa/seluler | MQTT + tombol putus broker (`POST /api/fault/broker?action=stop`) | pemutusan **sungguhan** saat uji |
| Gateway/fog posko | Mosquitto + SQLite edge di satu komputer | penyimpanan sementara & sinkron ulang |
| Cloud | Supabase PostgreSQL/PostGIS + dashboard | sinkronisasi + backup diuji restore |
| Baterai/panel surya | perhitungan B3 + level baterai disimulasikan | hitungan datasheet/asumsi eksplisit |
| Data lapangan | arsip GloFAS/ERA5 untuk latih + API terbaru untuk dashboard | dashboard menampilkan data nyata + "data terakhir" |

**Aturan label:** semua angka perangkat (pembacaan, baterai, RSSI, poligon genangan) berlabel **SIMULASI**; data D1–D6 menampilkan atribusi + waktu ambil.

---

## 6. Bagian 6 — Showcase

| Yang diminta | Status |
|---|---|
| Demo 8 menit: masalah (1') → arsitektur (2') → model & ambang (2') → dashboard + uji gangguan (3') | ✅ naskah di `docs/08-Showcase.md` |
| Q&A 4 menit, tiap anggota bisa menjelaskan bagiannya | ✅ pembagian peran disiapkan (B6) |
| Cadangan rekaman 3–5 menit | ⬜ perlu rekaman MP4 (shot list sudah ada) |

---

## 7. Bagian 7 — Yang Dikumpulkan

| Berkas | Status | Lokasi |
|---|---|---|
| Laporan akhir (Lamp. A, maks 15 hal) | ✅ bahan lengkap, ⬜ ekspor PDF | `docs/00–09` |
| Diagram arsitektur 1 halaman (PNG/PDF) | ✅ | `docs/arsitektur.png` |
| Paket kode (model, skema+kueri PostGIS, dashboard, README, data contoh, tanpa kunci API) | ✅ | repo + `db/postgis/` |
| Tabel B1–B5 | ✅ | `docs/02`, `docs/05`, `docs/04`, log |
| Catatan kontribusi B6 | ⬜ isi nama/NIM | `docs/07-Kontribusi.md` |
| Rekaman demo 3–5 menit | ⬜ | shot list di `docs/08` |

---

## 8. Bagian 8 — Aturan Main (compliance)

| Aturan | Pemenuhan |
|---|---|
| Integritas: rujukan, kode contoh, alat bantu AI dicantumkan | README + laporan |
| Data jujur: sintetis berlabel, hasil buruk dilaporkan | precision 0,39 & baseline lebih tinggi **ditulis**, bukan disembunyikan |
| Kunci/kredensial via environment variable | tidak ada API key; `.env.example` disediakan |
| Atribusi: BMKG, Open-Meteo/GloFAS/ERA5, © OpenStreetMap, PetaBencana CC BY-NC | `/api/sources` + README §12 |
| Bukan sistem resmi | banner permanen "PROTOTIPE PEMBELAJARAN — BUKAN DASAR KEPUTUSAN NYATA" |
| Kerja tim | kerangka B6 sejak awal |

---

## 9. Lampiran B — status tabel

| Tabel | Isi | Status | Angka kunci |
|---|---|---|---|
| **B1** | Ambang & biaya | ✅ | logistic@0,3 biaya 253 vs baseline 403 |
| **B2** | Ukuran buffer | ✅ | 3.801.600 B ≈ 3,80 MB (72 jam, 4 node) |
| **B3** | Power budget | ✅ | 2,449 mA → ±136 hari; margin surya 322× |
| **B4** | Availability | ✅ | 96,93% → 99,38% (link+broker ganda) |
| **B5** | Log uji gangguan | ✅ | LULUS 10/10, hilang 0, duplikat 0 |
| **B6** | Kontribusi anggota | ⬜ | perlu nama, NIM, % |

---

## 10. Lampiran C — daftar periksa pengumpulan

| # | Butir | Status |
|---|---|---|
| 1 | Prototipe berjalan data→dashboard, label SIMULASI | ✅ |
| 2 | ≥1 data nyata & ≥2 Open API + atribusi | ✅ (6 sumber) |
| 3 | Split kronologis+jeda, baseline, P/R/F1 ≥3 ambang + biaya | ✅ |
| 4 | 3 kueri PostGIS berjalan & menjawab keputusan | ✅ Supabase PostGIS `kapuas` + GiST |
| 5 | Diagram 1 halaman, ≥3 SPOF + mitigasi | ✅ (6 SPOF) |
| 6 | Tabel buffer, power, availability terisi | ✅ |
| 7 | Uji gangguan 5 langkah terlog & siap didemokan | ✅ |
| 8 | Uji restore backup 1× dicatat | ✅ |
| 9 | Uji 5 detik 2 orang luar dicatat | ⬜ |
| 10 | Kode bisa dijalankan ulang (README), tanpa kunci API | ✅ |
| 11 | Catatan kontribusi terisi, semua anggota siap Q&A | ⬜ |

---

## 11. Lampiran D — pertanyaan review

**8 pertanyaan arsitektur** (jawaban lengkap di `docs/05`):
1. Internet putus 72 jam → **alarm lokal + buffer tetap jalan**, dashboard "data terakhir".
2. PLN padam → node bertahan **±136 hari** (B3).
3. SPOF → daya, link, broker, DB, DNS/akun, orang (6).
4. Data boleh hilang → alarm **RPO 0**; arsip ≤1 jam.
5. Layanan boleh mati → alarm **RTO ≤5 menit**; dashboard ≤30 menit (uji: 114 s).
6. Backup 3-2-1 + salinan offline → **ya**, restore teruji.
7. Kegagalan terdeteksi → banner stale + status MQTT/gateway; node lanjut lokal.
8. Kapan restore/failover diuji → **30 Nov 2026**, log tersimpan.

**6 pertanyaan UI** (dijawab lewat dashboard + `docs/06`):
1. Status tertinggi dalam 5 detik → banner besar + KPI.
2. Tindakan disarankan → field `instruction` di alert.
3. Info hanya warna? → **tidak**, ada bentuk + label.
4. Kapan data diperbarui & dari mana → `data_age_s` + `/api/sources`.
5. Alert selektif? → ambang Q90 + biaya FN 10× dioptimalkan.
6. Terbaca di proyektor? → kontras ≥4,5:1, font besar.

---

## 12. Ringkasan satu halaman

| Komponen | Yang dipakai sistem | Angka/bukti |
|---|---|---|
| R1 | Pengguna, keputusan, horizon 3 hari, alert CAP 5 field, 3 tingkat | `docs/00` §1 |
| R2 | Logistic vs RF vs baseline, 48 fitur, split 70/15/15 + purge 3 hari | recall **0,98**, biaya **253** |
| R3 | Edge SQLite WAL → outbox prioritas → MQTT QoS 1 → ACK; buffer 64 MB/node | **0 hilang, 0 duplikat**, RTO **114 s** |
| R4 | FastAPI + Leaflet, 6 sumber nyata, 3 kueri spasial berindeks | **32 desa, 8 fasilitas, 3 kritis** |
| R5 | Broker dimatikan 300 s sungguhan, lalu verifikasi | **LULUS 10/10** |
| Lamp. B | B1–B5 terisi | lihat §9 |
| Sisa | B6, uji 5 detik, MP4, PDF | butuh manusia |

---

## 13. Gap yang masih terbuka (jujur)

1. **B6** — nama, NIM, persentase kontribusi belum diisi.
2. **Uji 5 detik** — belum dijalankan dengan 2 orang di luar kelompok.
3. **Rekaman MP4 3–5 menit** — belum direkam (shot list tersedia).
4. **Screenshot dashboard** — belum diambil (dashboard live, tinggal tangkap layar).
5. **Ekspor PDF** — dokumen masih Markdown.
6. **PostGIS remote** — runtime Supabase PostGIS sudah diuji; PostGIS format external public teammate perlu mapping + calibration.
