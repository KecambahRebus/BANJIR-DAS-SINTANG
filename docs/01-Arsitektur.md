# 01 — Arsitektur Sistem (R3)

**SIGAP KAPUAS** — Sistem Informasi Gerak Cepat Peringatan Banjir DAS Kapuas
Prototipe pembelajaran, bukan sistem resmi. Perangkat & pembacaan sensor = **SIMULASI**.

---

## 1. Diagram satu halaman (edge → fog → core)

```mermaid
flowchart LR
  subgraph SRC["Sumber nyata (Open API / arsip)"]
    direction TB
    G1["Open-Meteo Flood<br/>(GloFAS ±5 km)"]
    G2["Open-Meteo Archive<br/>(ERA5 hujan)"]
    G3["Open-Meteo Forecast"]
    G4["BMKG prakiraan cuaca"]
    G5["OSM Overpass / Nominatim<br/>geoBoundaries"]
  end

  subgraph ING["Ingestion (src/ingest)"]
    direction TB
    F1["fetch_hydro.py"]
    F2["fetch_bmkg.py"]
    F3["fetch_osm.py / build_static.py"]
    CACHE[("data/raw + source_status<br/>cache TTL · retry · atribusi")]
  end

  subgraph EDGE["EDGE — node sensor (SIMULASI)"]
    direction TB
    S["Sensor muka air<br/>(skrip node)"] --> BUF[("SQLite WAL<br/>buffer lokal")]
    BUF --> THR{"Ambang lokal<br/>WASPADA/SIAGA/AWAS"}
    THR -->|terlampaui| ALM["Alarm CAP lokal<br/>prioritas tertinggi"]
    THR --> OUT[("Outbox prioritas<br/>1 alarm · 2 telemetri baru · 3 riwayat")]
    ALM --> OUT
  end

  subgraph FOG["FOG — posko / gateway"]
    direction TB
    MQ["Mosquitto MQTT<br/>QoS 1 · topik kapuas/#"]
    GW["gateway.py<br/>idempoten ON CONFLICT(msg_id)"]
    ACK["ACK end-to-end<br/>kapuas/ack/&lt;station&gt;"]
    MQ --> GW --> ACK
  end

  subgraph CORE["CORE — command center"]
    direction TB
    DB[("Supabase PostgreSQL + PostGIS<br/>schema kapuas · SRID 4326 · GiST · UTC")]
    MOD["Model 3 hari<br/>logistic + ambang Q90"]
    API["FastAPI<br/>/api/status · kpi · alerts · spatial · geojson"]
    DASH["Dashboard Leaflet<br/>status · KPI · peta · alert · sumber"]
    DB --> API --> DASH
    MOD --> DB
  end

  G1 --> F1
  G2 --> F1
  G3 --> F1
  G4 --> F2
  G5 --> F3
  F1 --> CACHE
  F2 --> CACHE
  F3 --> CACHE
  CACHE --> DB
  OUT -->|MQTT QoS 1| MQ
  ACK -.->|hapus outbox hanya setelah ACK| OUT
  DB -->|prakiraan & ambang| MOD
```

> Render: Mermaid di GitHub/VS Code, atau `mmdc -i docs/01-Arsitektur.md -o docs/arsitektur.png`.
> **PNG siap pakai:** `docs/arsitektur.png` (dihasilkan `python scripts/render_architecture.py`, tanpa Node/Mermaid).

---

## 2. Alur offline-first satu pembacaan (yang benar-benar dijalankan)

Berkas: `src/edge/node.py`, `src/edge/buffer.py`, `src/edge/gateway.py`.

1. **Baca sensor** → bentuk pesan dengan `msg_id` unik (`<station>-<seq>-<acak>`) + `ts_utc` + `seq`.
2. **Tulis ke SQLite WAL sebelum publish** (`enqueue_reading`). Data tahan proses mati.
3. **Evaluasi ambang lokal** (`level_from_wl`). Jika level naik, buat baris `alarm` CAP **segera** — tidak menunggu cloud.
4. **Outbox berprioritas**: alarm (prioritas 0) → telemetri terbaru → riwayat (telemetri > 5 menit turun prioritas).
5. **Publish MQTT QoS 1** (`kapuas/<station>/telemetry|alarm`), retry tiap 5 detik bila belum di-ACK.
6. **Hapus dari outbox hanya setelah ACK gateway** (`kapuas/ack/<station>`). QoS 1 saja tidak cukup: PUBACK broker tidak menjamin data masuk DB.
7. **Gateway idempoten**: `INSERT ... ON CONFLICT(msg_id) DO NOTHING`; pesan duplikat di-ACK tanpa menambah baris.
8. **Buffer penuh**: telemetri tertua dibuang lebih dulu; **alarm yang belum terkirim tidak pernah dibuang**.

Bukti uji 5 langkah (300 detik broker mati): `logs/fault_test_20261130T190815Z.md` —
buffer tumbuh sampai **1231 pesan**, **0 data hilang**, **0 baris duplikat**, 84/84 alarm sampai, antrean terkuras, RTO ≈ 114 s.

---

## 3. Lapisan dan tanggung jawab

| Lapisan | Komponen | Tanggung jawab | Tahan putus? |
|---|---|---|---|
| **Edge** | `src/edge/node.py` + SQLite WAL | Akuisisi, buffer, ambang lokal, alarm, antrean prioritas | Ya — otonom tanpa cloud |
| **Fog** | Mosquitto + `gateway.py` | Broker lokal, ingest idempoten, ACK end-to-end | Ya — buffer di node |
| **Core** | FastAPI + Supabase PostgreSQL/PostGIS | Penyimpanan, kueri spasial, model, API | Ya — logical backup + restore teruji |
| **Presentasi** | Dashboard Leaflet | Status, KPI, peta, alert, sumber | Ya — fallback "DATA TERAKHIR" |
| **Sumber eksternal** | Open-Meteo, BMKG, OSM | Data nyata + atribusi | Tidak — cache + label stale |

---

## 4. Keputusan arsitektur dan alasannya

| Keputusan | Alternatif yang ditolak | Alasan |
|---|---|---|
| ACK end-to-end di lapisan aplikasi | Cukup QoS 1 | QoS 1 hanya menjamin sampai broker; gateway bisa mati sebelum menulis DB. Uji awal membuktikan data hilang tanpa ACK. |
| Buffer SQLite WAL di node | Buffer di memori | WAL tahan proses mati & mati listrik; memori hilang saat reboot. |
| Idempotensi `msg_id` | Anggap kiriman unik | QoS 1 & retry pasti menghasilkan duplikat; dedup di gateway membuat hasil akhir bersih. |
| Supabase PostgreSQL/PostGIS | Single local DB | Runtime shared; schema `kapuas`, GiST; `public` existing tidak disentuh. |
| Model dihitung batch, bukan di browser | Inferensi di klien | Browser tidak boleh memanggil API pihak ketiga; angka model konsisten & dapat diaudit. |
| Dashboard tanpa build step | React/Vue | Ringan, dapat dibuka langsung, mudah dinilai. |

---

## 5. Deviasi yang dilaporkan jujur

- **Basis data spasial**: runtime memakai **Supabase PostgreSQL + PostGIS**. Schema `kapuas`, SRID 4326, GiST, `timestamptz`. `db/postgis/` template standalone; runtime schema `src/db/schema_supabase.sql`.
- **Perangkat & telemetri**: seluruh node, pembacaan, baterai, dan RSSI = **SIMULASI**. Data hidrologi/iklim/wilayah/fasilitas = nyata.
- **Poligon genangan & batas desa**: **SIMULASI** (buffer sungai bervariasi + Voronoi dari titik desa OSM). Titik fasilitas, geometri sungai, dan batas kabupaten = nyata.

Lihat `docs/00-Kebutuhan-Proyek.md` §9 untuk matriks ketertelusuran lengkap.
