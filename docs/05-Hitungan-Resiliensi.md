# 05 — Hitungan Resiliensi (B2 · B3 · B4)

Dokumen ini memuat hitungan yang dapat diperiksa ulang. Semua asumsi ditulis
eksplisit; angka di kode/dokumen diambil dari `config/settings.py`.

---

## B2 — Perhitungan buffer 72 jam

Rumus:

```
Total byte = jumlah node × ukuran pesan × pesan/menit × 60 × jam putus
```

Asumsi produksi:

| Parameter | Nilai | Dasar |
|---|---:|---|
| Jumlah node | 4 | 4 stasiun AWLR di koridor studi |
| Ukuran 1 pesan JSON | 220 B | id, stasiun, waktu, debit, muka air, baterai, RSSI, level |
| Frekuensi | 1 pesan/menit/node | desain operasional (bukan uji stres) |
| Lama putus | 72 jam | target brief |

```
Total = 4 × 220 B × 1 × 60 × 72
      = 3.801.600 B
      ≈ 3,80 MB (desimal) ≈ 3,63 MiB
```

Overhead SQLite (halaman + WAL ≈ 2×):

```
3,80 MB × 2 ≈ 7,6 MB
```

**Alokasi di kode: 64 MB per node** (`BUFFER_ALLOC_MB`). Kebutuhan 72 jam per
node hanya ≈ 0,95 MB, sehingga 64 MB memberi margin > 60× per node (agregat 4 node
≈ 3,80 MB; dengan overhead 2× ≈ 7,6 MB). Jika frekuensi dinaikkan ke 1 pesan/5
detik, kebutuhan agregat naik 12× (≈ 45,6 MB, ≈ 11,4 MB per node) — masih muat di
64 MB per node untuk 72 jam.

> Uji stres memakai interval 1,0 s (4 pesan/detik) sehingga buffer mencapai
> **1 231 pesan dalam 5 menit**. Itu memang di atas desain 1/menit; tujuannya
> menguji ketahanan, bukan kapasitas nominal.

**Kebijakan saat penuh:** buang telemetri **tertua** lebih dulu; **alarm yang
belum terkirim tidak pernah dibuang** (diimplementasikan di `buffer.enforce_limit`).

---

## B3 — Power budget node

Rumus:

```
I_avg  = I_aktif · D + I_tidur · (1 − D)
Umur   = (Kapasitas_baterai × derating) / I_avg
```

Asumsi diambil langsung dari `config/settings.py` (`POWER`); tegangan 3,7 V adalah
asumsi untuk konversi energi (tidak disimpan di config):

| Parameter | Nilai | Kunci config |
|---|---:|---|
| Baterai | 10.000 mAh (asumsi 3,7 V ≈ 37 Wh) | `battery_mah` |
| Derating (DoD) | 0,80 | `derating` |
| Arus aktif | 120 mA | `i_active_ma` |
| Arus tidur | 0,05 mA | `i_sleep_ma` |
| Duty cycle `D` | 2% | `duty_cycle` |
| Panel surya | 20 Wp | `solar_wp` |
| Puncak matahari | 3,5 jam/hari | `solar_peak_sun_h` |

```
I_avg = 120 × 0,02 + 0,05 × 0,98
      = 2,40 + 0,049
      = 2,449 mA

Kapasitas terpakai = 10.000 mAh × 0,80 = 8.000 mAh
Umur = 8.000 / 2,449 ≈ 3.267 jam ≈ 136 hari
```

Energi harian dan margin surya (basis 3,7 V):

```
Beban  = 3,7 V × 2,449 mA = 9,06 mW → 0,217 Wh/hari
Surya  = 20 Wp × 3,5 jam  = 70 Wh/hari
Margin = 70 / 0,217 ≈ 322×
```

**Biaya duty cycle.** Duty 2% berarti bangun ±1 menit tiap 50 menit, sehingga
deteksi dapat terlambat hingga **±50 menit**. Untuk banjir DAS besar dengan waktu
konsentrasi jam-an ini masih memadai, tetapi bila ingin lebih responsif:

| Duty | Pola ukur | I_avg | Umur baterai | Keterangan |
|---:|---|---:|---:|---|
| 2,00% | 1 menit / 50 menit | 2,45 mA | ≈136 hari | nilai `settings` |
| 3,33% | 10 detik / 5 menit | 4,04 mA | ≈82 hari | lebih responsif, surya tetap surplus |

Pada duty 3,33%: `I_avg = 120×0,0333 + 0,05×0,9667 ≈ 4,04 mA`, umur
`8.000 / 4,04 ≈ 1.978 jam ≈ 82 hari`, beban `0,359 Wh/hari` → margin surya ≈195×.
Kesimpulan: dengan panel 20 Wp node dapat berjalan terus; yang dipertukarkan
adalah **frekuensi ukur vs cadangan daya**, bukan kelangsungan operasi.

---

## B4 — Availability

Rumus:

```
Seri    : A = Π Ai
Paralel : A = 1 − Π (1 − Ai)     (hanya bila kegagalan independen)
```

Asumsi diambil dari `config/settings.py` (`AVAILABILITY`):

| Komponen | A |
|---|---:|
| Node sensor | 0,995 |
| Link seluler | 0,980 |
| Link LoRa | 0,990 |
| Broker MQTT | 0,995 |
| API | 0,999 |

**Jalur tunggal (seri: node × link seluler × broker × API):**

```
A = 0,995 × 0,980 × 0,995 × 0,999 = 0,9693 → 96,93%
```

**Dengan link ganda (seluler + LoRa, paralel):**

```
A_link  = 1 − (1 − 0,980)(1 − 0,990) = 1 − 0,0002 = 0,9998
A_total = 0,995 × 0,9998 × 0,995 × 0,999 = 0,9888 → 98,88%
```

**Dengan broker ganda:**

```
A_broker = 1 − (1 − 0,995)² = 0,999975
A_total  = 0,995 × 0,980 × 0,999975 × 0,999 = 0,9741 → 97,41%
```

**Link ganda + broker ganda:**

```
A_total = 0,995 × 0,9998 × 0,999975 × 0,999 = 0,9938 → 99,38%
```

Kesimpulan: **link seluler adalah komponen paling lemah** (0,980). Menambah jalur
LoRa memberi kenaikan terbesar (+1,95 poin), sedangkan broker ganda hanya +0,48
poin. Namun karena node punya buffer lokal, kegagalan link **tidak menghilangkan
data** — hanya menunda pengiriman (lihat uji 5 langkah).

---

## SPOF (Single Point of Failure) dan mitigasi

| SPOF | Dampak | Mitigasi | Bukti/status |
|---|---|---|---|
| Daya PLN di posko | Fog/gateway mati | Baterai + panel surya (B3), auto-restart | Hitungan B3 |
| Satu broker MQTT | Data berhenti masuk | Buffer lokal node, broker cadangan, store-and-forward | Uji 5 langkah |
| Satu basis data | Dashboard buta | Dump terjadwal + restore teruji, replika baca | `logs/restore_test_*.md` |
| Link seluler/LoRa | Node terisolasi | Alarm lokal tetap jalan; antrean keluar; dua jalur link | Uji 5 langkah |
| DNS/akun cloud | Layanan tidak dapat diakses | Sistem inti on-premise | Arsitektur |
| Orang (satu operator) | Tidak ada yang membaca alarm | Runbook, ≥2 operator terlatih, eskalasi | `docs/06` (perlu manusia) |

---

## RPO / RTO

| Fungsi | RPO | RTO | Justifikasi |
|---|---|---|---|
| Alarm | **0** (tidak boleh hilang) | ≤ 5 menit (lokal) | Keselamatan; dibuat & disimpan lokal |
| Arsip telemetri | ≤ 1 jam | ≤ 4 jam | Analisis, bukan real-time |
| Dashboard | ≤ 5 menit | ≤ 30 menit | Keputusan operasional |

**Hasil uji nyata:** RTO pemulihan antrean ≈ **114 s** untuk ~1 250 pesan —
jauh di bawah target 30 menit. Alarm tidak menunggu pemulihan karena dibuat di
node.

---

## Checklist 8 pertanyaan resiliensi

| # | Pertanyaan | Jawaban | Bukti |
|---|---|---|---|
| 1 | Apakah ada buffer lokal saat jaringan putus? | **Ya** | SQLite WAL, uji: outbox → 1 231 pesan |
| 2 | Apakah alarm tetap dibuat tanpa cloud? | **Ya** | Ambang lokal di `node.py`; 64 alarm saat broker mati |
| 3 | Apakah pengiriman ulang idempoten (tanpa duplikat)? | **Ya** | `ON CONFLICT(msg_id)`; 0 baris duplikat |
| 4 | Apakah ada backup dan restore teruji? | **Ya** | `scripts/backup_restore.py`, checksum cocok semua tabel |
| 5 | Apakah ada lebih dari satu jalur komunikasi? | **Sebagian** | Desain: link ganda; prototipe: 1 link MQTT (diuji putus) |
| 6 | Apakah kesegaran data dipantau (stale)? | **Ya** | `/api/status` + banner "DATA TERAKHIR" |
| 7 | Apakah RPO/RTO terdefinisi? | **Ya** | Tabel di atas + hasil uji |
| 8 | Apakah ada runbook & operator cadangan? | **Sebagian** | Runbook ada (`README`); operator cadangan = kebutuhan organisasi |

> Jawaban "Sebagian" ditulis jujur: prototipe membuktikan mekanisme, tetapi
> redundansi fisik (link kedua, operator kedua) adalah keputusan operasional
> yang belum dapat diuji di satu komputer demo.
