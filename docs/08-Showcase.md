# 08 — Showcase & Rekaman Demo

**Tujuan:** menyampaikan prototipe dalam **8 menit** (+ 4 menit Q&A), dengan
cadangan **rekaman layar 3–5 menit** bila demo langsung gagal.

> **Human-only:** rekaman MP4 dan uji 5 detik (2 penguji luar kelompok) tidak dapat
> dihasilkan oleh skrip. Dokumen ini menyediakan naskah, urutan bidikan, dan checklist
> agar eksekusinya konsisten.

---

## 1. Checklist persiapan (H-1 dan 15 menit sebelum tampil)

**H-1**

- [ ] `python scripts/reset_demo.py` (API berhenti) → mulai dari keadaan bersih.
- [ ] Jalankan `.\run_all.ps1 -Scenario event -Interval 2`, biarkan 10 menit,
      lalu pastikan dashboard berisi data (bukan kosong).
- [ ] Pastikan `logs/fault_test_20261130T190815Z.md` ada (bukti uji 5 menit).
- [ ] Pastikan `logs/restore_test_20261130T191834Z.md` ada (bukti backup).
- [ ] Uji `http://127.0.0.1:8090/api/spatial/proof` menampilkan `index_used: true`.
- [ ] Siapkan rekaman cadangan (MP4) di desktop.

**15 menit sebelum**

- [ ] `.\stop_all.ps1` lalu `.\run_all.ps1 -Scenario event -Interval 2`.
- [ ] Buka dashboard **layar penuh** (F11), zoom browser **110–125%**.
- [ ] Tutup notifikasi OS, Slack/WhatsApp, dan tab pribadi.
- [ ] Siapkan 2 terminal: satu untuk perintah, satu untuk `logs/`.
- [ ] Pastikan tidak ada kunci API/token di layar mana pun (proyek ini tanpa kunci).
- [ ] Siapkan stopwatch untuk menjaga waktu.

---

## 2. Naskah demo 8 menit

Pembagian peran mengikuti `docs/07-Kontribusi.md`; sesuaikan nama.

### 0:00–1:00 — Masalah & keputusan (R1) · Pembicara 1

**Di layar:** slide 1 (atau dashboard, status besar).

- “Sintang, DAS Kapuas. Keputusan yang didukung: **apakah Pusdalops harus
  menaikkan status dan menyiapkan evakuasi desa bantaran dalam 3 hari ke depan?**”
- “Satu angka yang dibaca: **probabilitas debit melewati ambang siaga dalam 3 hari**,
  plus prakiraan GloFAS sebagai sinyal kedua.”
- “Alert memakai format CAP-like: **apa, di mana, kepastian, tindakan, berlaku sampai**,
  dengan **3 tingkat**: WASPADA, SIAGA, AWAS.”
- Tunjuk banner: “**Prototipe pembelajaran — bukan dasar keputusan nyata.**”

### 1:00–3:00 — Arsitektur tahan putus (R3) · Pembicara 2

**Di layar:** `docs/01-Arsitektur.md` (render Mermaid) atau gambar arsitektur.

- “Tiga lapis: **edge → fog → core**.”
- “Node menulis ke **SQLite WAL sebelum publish**, mengevaluasi ambang **lokal**,
  dan membuat alarm tanpa menunggu cloud.”
- “Outbox **berprioritas**: alarm dulu, lalu telemetri terbaru, lalu riwayat.”
- “Kunci keandalan: **ACK end-to-end**. Node baru menghapus outbox setelah gateway
  memastikan baris masuk database — QoS 1 saja tidak cukup.”
- “Buffer 72 jam: 4 node × 220 B × 1/menit × 60 × 72 ≈ **3,8 MB**; alokasi 64 MB.”
- Sebut satu temuan jujur: uji pertama **gagal** karena hanya QoS 1; diperbaiki
  dengan ACK, lalu lulus 10/10.

### 3:00–5:00 — Model & evaluasi (R2) · Pembicara 3

**Di layar:** `docs/02-Model-Evaluasi.md` tabel B1, atau dashboard panel “Model”.

- “Target: debit melewati **Q90** dalam 3 hari. Q90 dihitung **hanya dari data latih**.”
- “Split **kronologis** 70/15/15 dengan **purge 3 hari** agar label tidak bocor.”
- “Biaya: **FP = 1, FN = 10** — kejadian terlewat 10× lebih mahal.”
- “Di validasi, **logistic @ 0,30** menang (biaya 315) atas Random Forest (562).”
- “Di data uji: **recall 98,0%**, presisi 39,1%, biaya **253**; baseline 403.”
- “Presisi rendah adalah **pilihan sadar** demi recall. Kami tidak melaporkan akurasi
  total karena prevalensi uji hanya 5,6% — akurasi akan menyesatkan.”
- Sebut keterbatasan: pergeseran distribusi, resolusi GloFAS ±5 km.

### 5:00–8:00 — Dashboard + uji gangguan (R4/R5) · Pembicara 4

**Di layar:** dashboard `http://127.0.0.1:8090/`.

1. **Status & KPI (30 s).** Tunjuk hero status (warna + bentuk + teks), 6 KPI,
   kesegaran data, status MQTT/gateway/buffer.
2. **Peta (40 s).** Toggle layer: genangan **SIMULASI**, zona 2 km, desa, fasilitas,
   stasiun. Klik satu stasiun → grafik 14 hari (GloFAS nyata + node SIMULASI +
   prakiraan).
3. **Alert (30 s).** Tunjukkan agregasi per tingkat dan field CAP pada satu alert.
4. **Sumber data (20 s).** Tunjukkan atribusi & status tiap sumber (nyata vs SIMULASI).
5. **Uji gangguan mini (90 s).** Di terminal:

   ```powershell
   # 1) Matikan broker sungguhan
   Invoke-RestMethod -Method Post "http://127.0.0.1:8090/api/fault/broker?action=stop"
   ```

   - Tunggu ±15–20 s, refresh dashboard: muncul **“DATA TERAKHIR”**, buffer bertambah.
   - Tunjukkan `/api/status` atau panel buffer: “outbox tumbuh, data tidak hilang.”

   ```powershell
   # 2) Nyalakan kembali
   Invoke-RestMethod -Method Post "http://127.0.0.1:8090/api/fault/broker?action=start"
   ```

   - Tunggu ±15–30 s: buffer turun ke 0, alert tetap terkirim.
6. **Bukti uji penuh (20 s).** Buka `logs/fault_test_20261130T190815Z.md`:
   **LULUS 10/10**, 0 hilang, 0 duplikat, 84/84 alarm, RTO ≈ 114 s.
7. **Spasial & backup (20 s).** Buka `/api/spatial/proof` (GiST index) dan
   `logs/restore_test_20261130T191834Z.md` (11/11 checksum cocok).
8. **Penutup (10 s).** “Prototipe, bukan sistem resmi. Backend Supabase PostgreSQL/PostGIS
   dilaporkan jujur. Terima kasih.”

---

## 3. Q&A 4 menit — jawaban singkat yang disiapkan

| Pertanyaan | Jawaban inti |
|---|---|
| “Kenapa presisi cuma 39%?” | Biaya FN 10× FP → sengaja condong recall (98%). Untuk banjir, terlewat lebih mahal. |
| “Ini PostGIS?” | Runtime **Supabase PostgreSQL + PostGIS** schema `kapuas`; query `ST_DWithin`, `ST_Intersects`, `ST_Buffer`, GiST SRID 4326. |
| “Data mana yang nyata?” | GloFAS/ERA5/BMKG/OSM/geoBoundaries nyata; sensor, genangan, batas desa = SIMULASI. |
| “Kalau broker mati lama?” | Buffer SQLite 72 jam, alarm lokal tetap dibuat, antrean prioritas, ACK end-to-end. |
| “Bagaimana mencegah duplikat?” | `msg_id` unik + `ON CONFLICT DO NOTHING`; duplikat di-ACK tanpa menambah baris. |
| “Kenapa `recv_order` tanpa lubang?” | Nomor urut hanya maju untuk pesan **baru**; duplikat tidak memakan nomor. |
| “Apa SPOF terbesar?” | Link seluler (A=0,980); mitigasi link LoRa (B4) + buffer lokal. |
| “Bisa dipakai operasional?” | Tidak. Prototipe pembelajaran; perlu kalibrasi, validasi lapangan, dan operator terlatih. |

---

## 4. Rencana rekaman 3–5 menit (shot list)

**Spesifikasi:** 1920×1080, 30 fps, audio jelas, kursor disorot, tanpa notifikasi.
**Alat:** OBS Studio / Xbox Game Bar (Windows). Rekam **satu take per segmen**, gabung.

| Waktu | Segmen | Yang direkam | Narasi (poin) |
|---:|---|---|---|
| 0:00–0:15 | Judul | Judul + banner disclaimer | Nama sistem, jalur A, label SIMULASI |
| 0:15–0:45 | Masalah | Slide keputusan & format alert | Keputusan 3 hari, 3 tingkat, field CAP |
| 0:45–1:30 | Arsitektur | Diagram Mermaid | edge→fog→core, SQLite WAL, ACK, buffer 72 jam |
| 1:30–2:20 | Model | Tabel B1 | Split kronologis, purge, biaya FP/FN, recall 98% |
| 2:20–3:20 | Dashboard | Status, KPI, peta, alert, sumber | 6 KPI, layer, grafik, CAP, atribusi |
| 3:20–4:10 | Uji gangguan | Stop broker → “DATA TERAKHIR” → start → drain | Buffer tumbuh, 0 hilang, alarm dulu |
| 4:10–4:40 | Bukti | Log 10/10 + restore 11/11 + spatial proof | RTO 114 s, checksum, GiST |
| 4:40–5:00 | Penutup | Banner + keterbatasan | Jujur soal deviasi, bukan sistem resmi |

**Tips rekaman**

- Zoom browser 110–125%; pastikan teks KPI terbaca di 1080p.
- Gerakkan kursor pelan; beri jeda 1–2 detik sebelum klik penting.
- Jangan merekam terminal yang menampilkan path berisi data pribadi.
- Simpan versi `.mp4` (H.264) + cadangan di USB/cloud.

---

## 5. Fallback bila demo langsung gagal

| Gagal | Tindakan |
|---|---|
| API tidak mau start | Jalankan `python -m src.api.main` di terminal; baca pesan error |
| Broker tidak ada | Pasang Mosquitto / cek `PATH`; dashboard tetap menampilkan data terakhir |
| Internet mati | Data cache tetap tampil; model & dashboard berjalan lokal |
| Waktu mepet | Lewati uji gangguan mini, langsung tunjukkan **log 10/10** |
| Proyektor bermasalah | Putar **rekaman MP4** cadangan |

---

## 6. Checklist bukti yang harus terlihat

- [ ] Banner **PROTOTIPE PEMBELAJARAN** dan badge **SIMULASI**.
- [ ] Hero status + 6 KPI + kesegaran data.
- [ ] Peta dengan genangan **SIMULASI**, zona 2 km, desa, fasilitas, stasiun.
- [ ] Alert 3 tingkat dengan field CAP.
- [ ] Panel sumber dengan atribusi nyata vs SIMULASI.
- [ ] Bukti uji: `logs/fault_test_20261130T190815Z.md` (LULUS 10/10).
- [ ] Bukti backup: `logs/restore_test_20261130T191834Z.md` (11/11 cocok).
- [ ] `/api/spatial/proof` → `index_used: true`.

---

## 7. Peran saat demo (sesuaikan dengan B6)

| Peran | Tanggung jawab saat tampil |
|---|---|
| Pembicara 1 | Masalah, keputusan, alert (0:00–1:00) |
| Pembicara 2 | Arsitektur & keandalan (1:00–3:00) |
| Pembicara 3 | Model & evaluasi (3:00–5:00) |
| Operator | Menjalankan terminal & dashboard (5:00–8:00) |
| Pembicara 4 | Dashboard, uji gangguan, penutup |

> Setiap anggota harus mampu menjelaskan bagiannya dan menjawab Q&A terkait.
