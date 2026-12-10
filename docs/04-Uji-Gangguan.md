# 04 — Uji Gangguan 5 Langkah (R5)

Uji ini **bukan simulasi di atas kertas**: broker MQTT benar-benar dimatikan,
node tetap berjalan, lalu broker dinyalakan kembali dan antrean diverifikasi.

- Skrip: `scripts/fault_test.py`
- Log final (LULUS): `logs/fault_test_20261130T190815Z.md` (+ `.json`, log node `.log`)
- Durasi broker mati: **300 detik (5 menit)**
- Interval node saat uji: **1,0 detik** (4 stasiun)

---

## 1. Lima langkah dan bukti

| Langkah | Aksi | Bukti yang terlihat | Status |
|---|---|---|---|
| **1** | Hentikan broker MQTT sungguhan (`POST /api/fault/broker?action=stop`) | `broker_up = false`, gateway `mqtt_connected = false` | ✅ |
| **2** | Amati selama 300 s | Outbox tumbuh 22 → **1231 pesan**; **57 alarm** menunggu; dashboard menandai **DATA TERAKHIR** setelah 120 s | ✅ |
| **3** | Catat backlog saat broker masih mati | 1257 pembacaan & 64 alarm dibuat node; **tidak ada yang hilang** | ✅ |
| **4** | Nyalakan broker kembali | Reconnect 23,7 s; antrean terkuras; **alarm dikirim lebih dulu** | ✅ |
| **5** | Verifikasi integritas | **0 data hilang**, **0 baris duplikat**, 84/84 alarm sampai, urutan tanpa lubang | ✅ |

---

## 2. Ringkasan metrik final

| Metrik | Nilai |
|---|---|
| Outbox maksimum saat putus | 1 231 pesan |
| Alarm lokal belum terkirim (maks) | 57 |
| Data basi terdeteksi | Ya (usia data maks 297 s) |
| Pembacaan dibuat node | 1 257 |
| Alarm dibuat node (saat backlog) | 64 |
| Waktu reconnect | 23,7 s |
| Waktu antrean kembali normal (live) | 111,6 s |
| RTO (broker hidup → antrean kosong) | **114,4 s** |
| Antrean benar-benar kosong | **Ya** |
| Data hilang | **0** |
| Baris duplikat di DB | **0** |
| Duplikat diterima (QoS 1, didedup) | 1 146 |
| Alarm sampai di DB | **84 / 84** |
| Alarm didahulukan per stasiun | Ya |
| Urutan `recv_order` tanpa lubang | **Ya** |

> **RTO 114 s** untuk backlog ~1 250 pesan (≈ 11 pesan/detik). Ini masih jauh di
> bawah target RTO dashboard ≤ 30 menit; untuk alarm, keputusan lokal sudah
> berjalan **tanpa menunggu** pemulihan.

---

## 3. Kurva pertumbuhan buffer selama broker mati

| t (s) | Outbox | Alarm menunggu | Data age (s) | Stale? |
|---:|---:|---:|---:|---|
| 0 | 22 | 4 | 4 | tidak |
| 61 | 272 | 16 | 65 | tidak |
| 121 | 522 | 27 | 125 | **ya** |
| 182 | 774 | 40 | 186 | ya |
| 242 | 1 026 | 52 | 246 | ya |
| 283 | 1 191 | 57 | 287 | ya |

Buffer naik linear (4 pesan/detik), membuktikan node tetap menulis ke SQLite
lokal meski tidak ada koneksi. Setelah 120 s tanpa data baru, API menandai data
**basi** dan dashboard menampilkan **"DATA TERAKHIR"** — bukan peta kosong atau
angka palsu.

---

## 4. Bukti tidak ada data hilang

```
edge_readings (SQLite node) = 1679
db_delta      (Supabase)    = 1679
lost                        = 0
dup_rows                    = 0
alerts_delta / alarms_total = 84 / 84
```

`edge_readings` dihitung dari tabel `readings` di SQLite masing-masing node
(semua yang dihasilkan). `db_delta` dihitung dari pertambahan baris di Supabase `kapuas`.
Keduanya sama → **setiap pembacaan yang dibuat benar-benar sampai ke database**.

---

## 5. Mengapa QoS 1 saja tidak cukup (temuan nyata)

Percobaan pertama **gagal** dan justru mengungkap bug desain:

- Dengan hanya QoS 1, node menganggap pesan "terkirim" begitu broker menerima
  (PUBACK), lalu menghapusnya dari outbox. Saat broker hidup lagi, pesan yang
  **sudah dihapus tetapi belum masuk DB** hilang → `lost > 0`.
- **Perbaikan:** ACK end-to-end. Node hanya menghapus outbox setelah gateway
  mengonfirmasi lewat `kapuas/ack/<station>` bahwa baris sudah masuk database.
- **Perbaikan kedua:** `recv_order` semula naik untuk setiap pesan yang diterima,
  termasuk duplikat. Duplikat tidak menambah baris → muncul "lubang" urutan.
  Sekarang nomor urut hanya maju untuk pesan **baru** yang benar-benar tercatat,
  sehingga `recv_order` bebas lubang. Duplikat tetap di-ACK tetapi tidak memakan
  nomor.

Ini contoh hasil buruk yang **tidak disembunyikan**: log gagal
(`fault_test_20261130T183104Z`, `...185046Z`) disimpan, lalu diperbaiki dan diuji
ulang sampai lulus.

---

## 6. Cara menjalankan ulang

```powershell
# 1) API harus hidup (sekaligus broker)
python -m src.api.main

# 2) Uji 5 menit, lalu pulihkan dashboard 20 detik
python scripts/fault_test.py --duration 300 --warmup 15 --sample 10 `
    --interval 1.0 --drain-timeout 360 --post-run 20
```

Keluaran: `logs/fault_test_<ts>.json` + `.md` (lulus/gagal otomatis), serta
`logs/fault_nodes_<ts>.log`.

> Catatan Windows: node dihentikan lewat **stop-file** agar sempat menguras
> outbox. `terminate()` Windows membunuh proses tanpa cleanup dan akan
> meninggalkan pesan di outbox (bukan hilang, tetapi tidak terkirim).
