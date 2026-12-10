"""Konfigurasi tunggal prototipe.

Semua parameter yang muncul di laporan (ambang, biaya, buffer, power, availability)
diambil dari sini agar angka di kode = angka di dokumen.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Muat ROOT/.env bila ada. Variabel yang sudah diset di environment menang."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")

DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
ARTIFACTS = ROOT / "artifacts"
LOGS = ROOT / "logs"
DASHBOARD_DIR = ROOT / "src" / "dashboard"

# ----------------------------------------------------------------------------
# Identitas & batas studi
# ----------------------------------------------------------------------------
PROJECT_NAME = "SIGAP KAPUAS"
PROJECT_SUBTITLE = "Sistem Informasi Gerak Cepat Peringatan Banjir DAS Kapuas"
REGION = "Kabupaten Sintang, Kalimantan Barat"
TIMEZONE_DISPLAY = "Asia/Jakarta"      # WIB (UTC+7)
TIMEZONE_OFFSET_HOURS = 7
SIM_LABEL = "SIMULASI"

# Koridor studi di sepanjang Sungai Kapuas (lon_min, lat_min, lon_max, lat_max)
STUDY_BBOX = (111.10, -0.05, 111.70, 0.40)

# Stasiun muka air. Koordinat dipilih pada vertex geometri sungai OSM yang
# grid GloFAS-nya berada di aliran utama (bukan anak sungai).
STATIONS = [
    {"id": "STA-KPS-01", "name": "Hulu Kapuas", "short": "Hulu",
     "lat": 0.3262, "lon": 111.6262, "kecamatan": "Sintang"},
    {"id": "STA-KPS-02", "name": "Sintang", "short": "Sintang",
     "lat": 0.1351, "lon": 111.4971, "kecamatan": "Sintang"},
    {"id": "STA-KPS-03", "name": "Tanjung Perada", "short": "T. Perada",
     "lat": 0.0786, "lon": 111.3193, "kecamatan": "Sintang"},
    {"id": "STA-KPS-04", "name": "Nanga Sepauk", "short": "N. Sepauk",
     "lat": 0.0819, "lon": 111.2251, "kecamatan": "Sepauk"},
]

# ----------------------------------------------------------------------------
# Sumber data nyata
# ----------------------------------------------------------------------------
OPENMETEO_FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
OPENMETEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPENMETEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
BMKG_URL = "https://api.bmkg.go.id/publik/prakiraan-cuaca"
BMKG_ADM4 = "61.05.01.1001"             # Desa Ladang, Kec. Sintang (contoh per desa)
GEOBOUNDARIES_ADM2 = "https://www.geoboundaries.org/api/current/gbOpen/IDN/ADM2/"
OVERPASS_URL = os.getenv("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HTTP_USER_AGENT = os.getenv(
    "HTTP_USER_AGENT",
    "SK3104-FloodPrototype/1.0 (student project; non-commercial research)",
)
HTTP_TIMEOUT = int(os.getenv("HTTP_TIMEOUT", "90"))
CACHE_TTL_FORECAST_S = 30 * 60          # 30 menit
CACHE_TTL_ARCHIVE_S = 24 * 3600         # 24 jam

# ----------------------------------------------------------------------------
# Ambang & model
# ----------------------------------------------------------------------------
THRESHOLD_PERCENTILES = {"waspada": 75, "siaga": 90, "awas": 95}
HORIZON_DAYS = 3
LAG_DAYS = 14
ROLLING_WINDOWS = (3, 7, 14, 30)
TRAIN_FRAC, VAL_FRAC, TEST_FRAC = 0.70, 0.15, 0.15
PURGE_DAYS = HORIZON_DAYS
RANDOM_SEED = 42
PROB_THRESHOLDS = (0.5, 0.3, 0.1)
COST_FP = 1.0       # rupiah relatif: satu alarm palsu
COST_FN = 10.0      # kejadian terlewat 10x lebih mahal
MODEL_FILE = ARTIFACTS / "model.joblib"
METRICS_FILE = ARTIFACTS / "metrics.json"

# Pemetaan debit -> muka air (SIMULASI). Q90 dipetakan ke 4,0 m pada datum lokal.
STAGE = {"base_m": 2.0, "span_m": 2.0}

# ----------------------------------------------------------------------------
# MQTT & edge
# ----------------------------------------------------------------------------
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8090"))   # 8080 dipakai layanan lain di mesin demo

MQTT_HOST = os.getenv("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.getenv("MQTT_PORT", "18830"))
MQTT_TOPIC_ROOT = "kapuas"
MQTT_QOS = 1
NODE_PUBLISH_INTERVAL_S = float(os.getenv("NODE_INTERVAL_S", "5"))   # demo; produksi 60 s
NODE_SIM_MINUTES_PER_TICK = 1        # 1 pembacaan = 1 menit simulasi
SENSOR_MESSAGE_BYTES = 220
BUFFER_HOURS = 72
BUFFER_ALLOC_MB = 64
BUFFER_DB = DATA_PROCESSED / "edge_buffer.db"

# ----------------------------------------------------------------------------
# Daya (Lampiran B3) — asumsi eksplisit, sumber di docs/05
# ----------------------------------------------------------------------------
POWER = {
    "battery_mah": 10_000,
    "derating": 0.80,
    "i_active_ma": 120.0,     # ESP32 + sensor ultrasonik + LoRa TX (rata-rata aktif)
    "i_sleep_ma": 0.05,       # deep sleep
    "duty_cycle": 0.02,       # 2% aktif (1 menit tiap 50 menit)
    "solar_wp": 20,
    "solar_peak_sun_h": 3.5,
}

# ----------------------------------------------------------------------------
# Availability (Lampiran B4) — asumsi eksplisit
# ----------------------------------------------------------------------------
AVAILABILITY = {
    "node": 0.995,
    "link_cellular": 0.980,
    "link_lora": 0.990,
    "broker": 0.995,
    "api": 0.999,
    "db": 0.999,
}

# ----------------------------------------------------------------------------
# Uji gangguan
# ----------------------------------------------------------------------------
FAULT_TEST_DURATION_S = int(os.getenv("FAULT_TEST_DURATION_S", "300"))  # 5 menit (brief 5-10')
FAULT_TEST_SHORT_S = int(os.getenv("FAULT_TEST_SHORT_S", "60"))

# ----------------------------------------------------------------------------
# Path
# ----------------------------------------------------------------------------
MODEL_READY = ARTIFACTS / "model_ready.json"
