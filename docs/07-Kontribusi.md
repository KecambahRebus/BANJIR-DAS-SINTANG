# 07 — Catatan Kontribusi Anggota (B6)

> **Diisi oleh kelompok.** Ganti `[Nama]` dan `[NIM]` dengan data sebenarnya.
> Kolom "Bukti" menunjuk berkas agar kontribusi dapat diverifikasi, bukan klaim.

---

## 1. Anggota dan peran

| # | Nama | NIM | Peran utama | Bukti artefak |
|---:|---|---|---|---|
| 1 | [Nama] | [NIM] | Ketua / integrasi & arsitektur | `docs/01-Arsitektur.md`, `src/api/main.py`, `config/settings.py` |
| 2 | [Nama] | [NIM] | Data & ingestion | `src/ingest/*`, `data/raw/*/metadata.json`, `/api/sources` |
| 3 | [Nama] | [NIM] | Model & evaluasi | `src/model/*`, `artifacts/metrics.json`, `docs/02-Model-Evaluasi.md` |
| 4 | [Nama] | [NIM] | Edge / offline-first & uji gangguan | `src/edge/*`, `scripts/fault_test.py`, `docs/04-Uji-Gangguan.md` |
| 5 | [Nama] | [NIM] | Dashboard & spasial | `src/dashboard/*`, `src/db/queries.py`, `db/postgis/*` |

> Sesuaikan jumlah baris dengan jumlah anggota. Satu orang boleh memegang lebih
> dari satu peran bila kelompok lebih kecil.

---

## 2. Rincian kontribusi (isi persentase bila diminta)

| Nama | Kontribusi konkret | Estimasi % |
|---|---|---:|
| [Nama] | Merancang arsitektur edge–fog–core, menyatukan API, mengelola konfigurasi & port | __% |
| [Nama] | Menarik & memvalidasi data GloFAS/ERA5/BMKG/OSM, cache, atribusi, status sumber | __% |
| [Nama] | Rekayasa fitur anti-leakage, split kronologis, pemilihan model berbasis biaya, evaluasi B1 | __% |
| [Nama] | Buffer SQLite WAL, antrean prioritas, ACK end-to-end, uji gangguan 5 langkah | __% |
| [Nama] | Dashboard Leaflet, 6 KPI, peta spasial, 3 kueri PostGIS, aksesibilitas | __% |
| **Total** | | **100%** |

---

## 3. Pernyataan kontribusi

Kami menyatakan bahwa pembagian di atas disepakati bersama, dan setiap anggota
dapat menjelaskan bagian yang menjadi tanggung jawabnya pada saat demonstrasi
dan tanya jawab.

| Nama | Tanda tangan | Tanggal |
|---|---|---|
| [Nama] | | |
| [Nama] | | |
| [Nama] | | |
| [Nama] | | |
| [Nama] | | |

---

## 4. Alat bantu & rujukan (integritas akademik)

- Alat bantu AI digunakan untuk **penulisan kode, debugging, dan penyusunan draf
  dokumen**. Semua angka diverifikasi terhadap `artifacts/metrics.json` dan log uji.
- Data & pustaka: Open-Meteo (GloFAS, ERA5), BMKG, OpenStreetMap/Overpass,
  geoBoundaries, Supabase PostgreSQL + PostGIS, FastAPI, Leaflet, scikit-learn, paho-mqtt,
  Mosquitto.
- Semua sumber eksternal diatribusikan di dashboard (`/api/sources`) dan README.
- Tidak ada kunci API yang disimpan di repo; proyek memakai API tanpa kunci.
