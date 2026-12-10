# 06 — Uji 5 Detik (R4.8)

**Tujuan:** membuktikan bahwa pengambil keputusan memahami status banjir dari
dashboard dalam **≤ 5 detik**, tanpa dijelaskan lebih dulu.

**Status:** instrumen siap; pelaksanaan menunggu **2 penguji di luar kelompok**
(tidak dapat dilakukan sendiri oleh tim).

---

## 1. Metode

1. Buka dashboard `http://127.0.0.1:8090` pada layar penuh.
2. Penguji **belum pernah melihat** dashboard. Jangan beri penjelasan apa pun.
3. Tunjukkan layar selama **5 detik**, lalu tutup/matikan layar.
4. Ajukan tiga pertanyaan:
   - **Q1:** Apa status keseluruhan saat ini? (NORMAL / WASPADA / SIAGA / AWAS)
   - **Q2:** Berapa stasiun yang berstatus ≥ SIAGA?
   - **Q3:** Desa mana yang perlu disiapkan lebih dulu?
5. Catat jawaban benar/salah dan waktu menjawab (stopwatch).
6. Ulangi untuk penguji kedua dengan skenario berbeda (mis. `waspada` vs `siaga`).

**Kriteria lulus:** kedua penguji menjawab **Q1 benar** dalam **≤ 5 detik**.
Q2/Q3 dinilai sebagai pemahaman tambahan (tidak wajib ≤ 5 detik).

---

## 2. Yang dilihat penguji (tanpa dijelaskan)

- **Hero status** besar di kiri atas: warna + **bentuk** + teks tingkat.
- **6 KPI**: stasiun ≥ SIAGA, desa terdampak, fasilitas ≤ 3 km, fasilitas kritis,
  probabilitas 3 hari, kesegaran data.
- **Peta** dengan stasiun, genangan (SIMULASI), desa terdampak, fasilitas.
- **Panel alert** berprioritas dengan field CAP.
- Banner tetap: **PROTOTIPE PEMBELAJARAN — BUKAN DASAR KEPUTUSAN NYATA**.

---

## 3. Formulir penguji 1

| Field | Isi |
|---|---|
| Nama / inisial | ______________________ |
| Latar belakang | ______________________ |
| Tanggal & waktu | ______________________ |
| Skenario dashboard | ☐ waspada ☐ siaga ☐ awas |
| Waktu menjawab Q1 | ______ detik |
| Jawaban Q1 | ______________________ |
| Q1 benar? | ☐ ya ☐ tidak |
| Jawaban Q2 | ______________________ |
| Q2 benar? | ☐ ya ☐ tidak |
| Jawaban Q3 | ______________________ |
| Catatan (apa yang membingungkan) | ______________________ |

## 4. Formulir penguji 2

| Field | Isi |
|---|---|
| Nama / inisial | ______________________ |
| Latar belakang | ______________________ |
| Tanggal & waktu | ______________________ |
| Skenario dashboard | ☐ waspada ☐ siaga ☐ awas |
| Waktu menjawab Q1 | ______ detik |
| Jawaban Q1 | ______________________ |
| Q1 benar? | ☐ ya ☐ tidak |
| Jawaban Q2 | ______________________ |
| Q2 benar? | ☐ ya ☐ tidak |
| Jawaban Q3 | ______________________ |
| Catatan (apa yang membingungkan) | ______________________ |

---

## 5. Rekap hasil (diisi setelah pelaksanaan)

| Penguji | Q1 benar | Waktu Q1 | Q2 benar | Q3 benar | Lulus (≤5 s & benar) |
|---|:---:|---:|:---:|:---:|:---:|
| 1 | | | | | |
| 2 | | | | | |

**Kesimpulan:** ______________________________________________

> Jika ada penguji yang > 5 detik atau salah, catat penyebabnya dan perbaiki
> hierarki visual (bukan mengubah pertanyaan). Hasil negatif tetap dilaporkan.
