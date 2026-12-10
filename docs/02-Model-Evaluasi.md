# 02 — Data, Model, dan Evaluasi (R2 · Tabel B1)

Semua angka di bawah dihasilkan oleh `src/model/train.py` dan tersimpan di
`artifacts/metrics.json` (dapat dijalankan ulang, `random_state=42`).

**Status:** dokumen ini mengarsipkan evaluasi model dashboard lama. Dashboard
aktif sekarang menggunakan `IT_Banjir-main/models/flood_model.pkl`; metrik di
dokumen ini tidak mewakili model aktif.

---

## 1. Protokol evaluasi (anti-kebocoran)

| Aturan | Nilai / implementasi |
|---|---|
| Split | Kronologis 70% latih / 15% validasi / 15% uji, **urut waktu** |
| Jeda (purge) | 3 hari di setiap batas = horizon, mencegah label bocor |
| Horizon label | `y[t] = 1` bila `max(Q[t+1..t+3]) > Q90` (Q90 dihitung **hanya dari latih**) |
| Fitur | Lag debit 1–14, rolling 3/7/14/30 (mean/std/min/max), lag & rolling hujan, perubahan 1/3/7 hari, hari kering, sin/cos hari-dalam-tahun |
| Scaler/imputer | `Pipeline`, hanya `fit` pada data latih |
| Baseline | Persistensi: prediksi positif bila `Q[t] > Q90` |
| Pembanding | Logistic Regression (terinterpretasi) vs Random Forest `class_weight='balanced'` |
| Ambang probabilitas diuji | 0,5 · 0,3 · 0,1 |
| Biaya | `cFP = 1`, `cFN = 10` (kejadian terlewat 10× lebih mahal) → `biaya = FP + 10·FN` |
| Seed | 42 |

**Periode data**

| Split | Rentang | Baris | Prevalensi positif |
|---|---|---:|---:|
| Latih | 2015-01-16 → 2023-05-04 | 12 124 | 12,31% |
| Validasi | 2023-05-08 → 2025-02-12 | 2 588 | 25,77% |
| Uji | 2025-02-16 → 2026-11-28 | 2 596 | **5,62%** |

> Prevalensi uji (5,6%) jauh lebih rendah dari validasi (25,8%). Ini **pergeseran
> distribusi nyata** dan dilaporkan apa adanya; angka uji lebih mewakili kondisi
> "musim relatif tenang" pada periode paling akhir.

---

## 2. Pemilihan model pada data **validasi**

Model & ambang dipilih **hanya** dari validasi berdasarkan biaya terendah.

| Model | Ambang | TP | FP | FN | TN | Presisi | Recall | F1 | Biaya |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Logistic | 0,50 | 646 | 157 | 21 | 1764 | 0,805 | 0,969 | 0,879 | 367 |
| **Logistic** | **0,30** | **658** | **225** | **9** | **1696** | **0,745** | **0,987** | **0,849** | **315** ✅ |
| Logistic | 0,10 | 667 | 383 | 0 | 1538 | 0,635 | 1,000 | 0,777 | 383 |
| Random Forest | 0,50 | 589 | 64 | 78 | 1857 | 0,902 | 0,883 | 0,892 | 844 |
| Random Forest | 0,30 | 626 | 152 | 41 | 1769 | 0,805 | 0,939 | 0,866 | 562 |
| Random Forest | 0,10 | 661 | 361 | 6 | 1560 | 0,647 | 0,991 | 0,783 | 421 |

**Keputusan:** **Logistic Regression, ambang probabilitas 0,30** — biaya validasi
terendah (315). Random Forest punya presisi lebih tinggi (0,90) tetapi **melewatkan
78 kejadian** (FN=78) sehingga biayanya 844, lebih dari 2× lipat. Karena kejadian
terlewat jauh lebih mahal, model dengan recall tinggi dipilih.

---

## 3. Tabel B1 — Kinerja pada data **uji** (periode paling akhir)

| Model | Ambang | TP | FP | FN | TN | Presisi | Recall | F1 | Biaya |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Logistic | 0,50 | 137 | 139 | 9 | 2311 | 0,496 | 0,938 | 0,649 | 229 |
| **Logistic (dipilih)** | **0,30** | **143** | **223** | **3** | **2227** | **0,391** | **0,980** | **0,559** | **253** |
| Logistic | 0,10 | 145 | 358 | 1 | 2092 | 0,288 | 0,993 | 0,447 | 368 |
| Baseline persistensi | 0,50 | 107 | 13 | 39 | 2437 | 0,892 | 0,733 | 0,805 | 403 |

**Interpretasi jujur:**

- Recall **98,0%** — dari 146 hari berisiko pada periode uji, hanya **3 yang terlewat**.
- Presisi **39,1%** — banyak alarm palsu. Ini **konsekuensi langsung** dari
  `cFN = 10·cFP`: model sengaja condong ke recall. Untuk peringatan banjir,
  lebih baik waspada berlebih daripada terlewat.
- Baseline persistensi punya presisi tinggi (0,89) tetapi recall hanya 0,73 dan
  biaya 403 — **lebih buruk** dari model terpilih (253).
- **Jebakan akurasi:** akurasi total akan tampak ~91% hanya karena mayoritas hari
  tidak banjir (prevalensi 5,6%). Karena itu kami melaporkan presisi/recall/biaya,
  bukan akurasi.

---

## 4. Kinerja per stasiun (data uji, ambang 0,30)

| Stasiun | Nama | n | TP | FP | FN | Presisi | Recall | Biaya |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| STA-KPS-01 | Hulu Kapuas | 649 | 40 | 50 | 1 | 0,444 | 0,976 | 60 |
| STA-KPS-02 | Sintang | 649 | 41 | 51 | 2 | 0,446 | 0,954 | 71 |
| STA-KPS-03 | Tanjung Perada | 649 | 31 | 61 | 0 | 0,337 | 1,000 | 61 |
| STA-KPS-04 | Nanga Sepauk | 649 | 31 | 61 | 0 | 0,337 | 1,000 | 61 |

> GloFAS beresolusi ±5 km; dua stasiun berdekatan dapat memiliki hidrograf hampir
> identik, sehingga metriknya mirip. Ini keterbatasan sumber data, bukan bug.

---

## 5. Fitur paling berpengaruh (Random Forest importance)

| Peringkat | Fitur | Importance |
|---:|---|---:|
| 1 | `q_ratio` (debit / Q90) | 0,138 |
| 2 | `q_ratio_lag1` | 0,101 |
| 3 | `q_roll3_max` | 0,082 |
| 4 | `q_roll3_mean` | 0,061 |
| 5 | `q_ratio_lag2` | 0,060 |
| 6 | `q_change_1` | 0,055 |
| 7 | `q_roll3_min` | 0,043 |
| 8 | `q_roll14_max` | 0,041 |
| 9 | `q_change_3` | 0,036 |
| 10 | `q_roll7_max` | 0,035 |

Debit relatif terhadap ambang dan tren jangka pendek mendominasi; hujan memberi
kontribusi lebih kecil (`p_roll3_sum` peringkat 14). Masuk akal untuk DAS besar
dengan waktu konsentrasi panjang.

---

## 6. Ambang per stasiun (Q75 / Q90 / Q95, m³/s)

| Stasiun | Waspada (Q75) | Siaga (Q90) | Awas (Q95) |
|---|---:|---:|---:|
| STA-KPS-01 Hulu Kapuas | 3 197,9 | 3 915,5 | 4 344,1 |
| STA-KPS-02 Sintang | 3 627,7 | 4 435,1 | 4 907,5 |
| STA-KPS-03 Tanjung Perada | 5 635,4 | 6 806,7 | 7 602,3 |
| STA-KPS-04 Nanga Sepauk | 5 635,4 | 6 822,4 | 7 619,8 |

---

## 7. Prakiraan terkini (GloFAS, 28 Nov 2026)

| Stasiun | Q kini | Rasio Q/Q90 | P(3 hari) | Maks prakiraan 3 hari | Level | Alasan |
|---|---:|---:|---:|---:|---|---|
| STA-KPS-01 | 3 748,7 | 0,957 | 0,245 | 4 591,0 | SIAGA | prakiraan melewati ambang siaga (tanpa dukungan model) |
| STA-KPS-02 | 4 110,5 | 0,927 | 0,157 | 4 896,8 | SIAGA | prakiraan melewati ambang siaga (tanpa dukungan model) |
| STA-KPS-03 | 5 941,9 | 0,873 | 0,102 | 6 853,9 | SIAGA | prakiraan melewati ambang siaga (tanpa dukungan model) |
| STA-KPS-04 | 5 941,9 | 0,871 | 0,112 | 6 759,8 | WASPADA | prakiraan mendekati ambang waspada |

> **Kebijakan konservatif:** alert tetap dikirim bila **prakiraan GloFAS** melewati
> ambang, walau probabilitas model belum melewati 0,30. Model dan prakiraan adalah
> dua sinyal independen; sistem tidak menunggu keduanya sepakat.

---

## 8. Keterbatasan yang dilaporkan

1. **Pergeseran distribusi**: prevalensi uji 5,6% vs validasi 25,8%. Presisi uji
   (0,39) lebih rendah dari validasi (0,75). Model perlu dilatih ulang berkala.
2. **Ambang label tunggal Q90**: sensitivitas Q80/Q95 belum dijalankan sebagai
   eksperimen terpisah; Q75/Q95 dipakai untuk tingkat alert, bukan label model.
   Ini dicatat sebagai pekerjaan lanjutan, bukan diklaim sudah diuji.
3. **Resolusi GloFAS ±5 km**: stasiun berdekatan berkorelasi tinggi; model bukan
   pengganti pengukuran lapangan.
4. **Data uji satu musim**: performa pada musim ekstrem dapat berbeda.
5. **Bukan sistem operasional**: prototipe pembelajaran, bukan dasar keputusan nyata.
