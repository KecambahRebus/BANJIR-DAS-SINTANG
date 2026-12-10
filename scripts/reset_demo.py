"""Bersihkan state demo: pembacaan SIMULASI, alert, antrean, dan buffer node.

Data nyata (GloFAS/ERA5, OSM, BMKG, batas kabupaten) TIDAK dihapus.

Jalankan:
  python scripts/reset_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.db import db  # noqa: E402


def main() -> None:
    con = db.connect()
    before = {
        "readings": con.execute("SELECT count(*) FROM readings").fetchone()[0],
        "alerts": con.execute("SELECT count(*) FROM alerts").fetchone()[0],
    }
    con.execute("DELETE FROM readings WHERE source LIKE 'SIMULASI%'")
    con.execute("DELETE FROM alerts")
    con.execute("DELETE FROM gateway_received")
    con.execute("DELETE FROM gateway_stats")
    con.execute(
        "INSERT INTO gateway_stats VALUES ('mqtt_connected','false'), ('recv_order','0')"
    )
    con.execute("DELETE FROM source_status WHERE source LIKE 'MQTT%'")
    con.execute(
        """INSERT INTO source_status VALUES
           ('MQTT broker (fog/posko)','unknown',NULL,'menunggu koneksi gateway',NULL,NULL,
            'Mosquitto lokal — pesan node SIMULASI', ?)""",
        [f"mqtt://{S.MQTT_HOST}:{S.MQTT_PORT}"],
    )
    after = {
        "readings": con.execute("SELECT count(*) FROM readings").fetchone()[0],
        "alerts": con.execute("SELECT count(*) FROM alerts").fetchone()[0],
    }
    con.close()
    db.close_pool()

    removed = []
    for f in sorted((S.DATA_PROCESSED / "edge").glob("edge_*.db*")):
        try:
            f.unlink()
            removed.append(f.name)
        except OSError:
            pass
    for f in [S.LOGS / "gateway_received.csv"]:
        if f.exists():
            f.unlink()
            removed.append(f.name)

    print("sebelum:", before)
    print("sesudah:", after)
    print("dihapus:", ", ".join(removed) if removed else "tidak ada")
    print("Data nyata tetap utuh. Jalankan API lalu node untuk demo baru.")


if __name__ == "__main__":
    main()
