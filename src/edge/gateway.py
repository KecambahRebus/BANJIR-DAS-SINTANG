"""Gateway MQTT -> Supabase PostgreSQL. Idempoten terhadap msg_id/alert_id.

Menerima topik:
  kapuas/<station>/telemetry
  kapuas/<station>/alarm
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.db import db  # noqa: E402

SOURCE_NAME = "MQTT broker (fog/posko)"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Gateway:
    def __init__(self, db_file: Path | None = None, log_csv: Path | None = None):
        self.db_file = db_file
        self.log_csv = log_csv or (S.LOGS / "gateway_received.csv")
        self.log_csv.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.order = 0
        self.received = 0
        self.duplicates = 0
        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"gateway-{uuid.uuid4().hex[:6]}",
            clean_session=True,
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.con = None
        self._init_csv()

    def _init_csv(self) -> None:
        new = not self.log_csv.exists()
        self.csv_f = open(self.log_csv, "a", newline="", encoding="utf-8")
        self.csv_w = csv.writer(self.csv_f)
        if new:
            self.csv_w.writerow(["order", "received_at_utc", "kind", "priority",
                                 "station_id", "msg_id", "duplicate"])

    # ------------------------------------------------------------ callbacks
    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        ok = getattr(reason_code, "value", reason_code) == 0
        if ok:
            if self.con is None:
                # koneksi dibuat di thread paho agar tidak dipakai lintas-thread
                self.con = db.connect(db_file=self.db_file)
                # lanjutkan nomor urut global setelah API/gateway restart
                try:
                    row = self.con.execute(
                        "SELECT coalesce(max(recv_order), 0) FROM gateway_received"
                    ).fetchone()
                    self.order = int(row[0]) if row else 0
                except Exception:  # noqa: BLE001
                    self.order = 0
            client.subscribe(f"{S.MQTT_TOPIC_ROOT}/#", qos=S.MQTT_QOS)
        self._stat("mqtt_connected", "true" if ok else "false")
        if ok:
            self._source("ok", None)
            print(f"[gateway] MQTT tersambung; subscribe {S.MQTT_TOPIC_ROOT}/#", flush=True)
        else:
            print(f"[gateway] MQTT gagal: {reason_code}", flush=True)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self._stat("mqtt_connected", "false")
        self._source("stale", f"MQTT terputus: {reason_code}")
        print(f"[gateway] MQTT terputus: {reason_code}", flush=True)

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            self._stat("last_error", f"payload invalid: {e}")
            return
        parts = msg.topic.split("/")
        # abaikan topik ACK yang kita terbitkan sendiri
        if len(parts) < 3 or parts[2] not in ("telemetry", "alarm"):
            return
        kind = parts[2]
        sid = payload.get("station_id") or (parts[1] if len(parts) > 1 else "?")
        mid = payload.get("alert_id") if kind == "alarm" else payload.get("msg_id")
        if not mid:
            return

        with self.lock:
            try:
                # gateway_received adalah log penerimaan otoritatif. Pesan yang
                # sudah tercatat di sini adalah kiriman ulang (QoS 1 / retry outbox)
                # dan TIDAK boleh menghabiskan nomor urut baru.
                self.received += 1
                if kind == "telemetry":
                    # Satu round-trip PostgreSQL atomic: insert + order + stats + dedup.
                    result = self.con.execute(
                        """SELECT * FROM kapuas.ingest_telemetry(
                               ?,?,?,?,?,?,?,?,?,?,?,?,?
                           )""",
                        [
                            mid, sid, payload["ts_utc"], payload.get("seq"),
                            payload.get("water_level_m"), payload.get("discharge_m3s"),
                            payload.get("battery_pct"), payload.get("rssi_dbm"),
                            "SIMULASI (node)", now_iso(), self.received,
                            self.duplicates, now_iso(),
                        ],
                    ).fetchone()
                    duplicate = bool(result[0]) if result else False
                    order = int(result[1]) if result else self.order
                    self.order = int(result[2]) if result else self.order
                    if duplicate:
                        self.duplicates += 1
                else:
                    already = self._exists("gateway_received", "msg_id", mid)
                    duplicate = already
                    if already:
                        row = self.con.execute(
                            "SELECT recv_order FROM gateway_received WHERE msg_id=?", [mid]
                        ).fetchone()
                        order = int(row[0]) if row and row[0] is not None else self.order
                    else:
                        self._insert_alarm(payload, sid)
                        order = self.order + 1
                        self._insert_received(mid, kind, payload, sid, order)
                        self.order = order
                    if duplicate:
                        self.duplicates += 1
                    # Alarm lebih jarang; batch stats kecil tetap per pesan.
                    self.con.executemany(
                        """INSERT INTO gateway_stats VALUES (?,?)
                           ON CONFLICT (key) DO UPDATE SET value=excluded.value""",
                        [
                            ("received_total", str(self.received)),
                            ("duplicates", str(self.duplicates)),
                            ("last_msg_at", now_iso()),
                            ("recv_order", str(self.order)),
                        ],
                    )
                self.csv_w.writerow([order, now_iso(), kind,
                                     payload.get("priority", 0 if kind == "alarm" else 1),
                                     sid, mid, int(duplicate)])
                self.csv_f.flush()
                # ACK end-to-end setelah data benar-benar tersimpan.
                self._ack(sid, mid, kind)
            except Exception as e:  # noqa: BLE001
                self._stat("last_error", f"{type(e).__name__}: {e}"[:300])
                print(f"[gateway] ERROR {e}", flush=True)

    def _ack(self, sid: str, mid: str, kind: str) -> None:
        topic = f"{S.MQTT_TOPIC_ROOT}/ack/{sid}"
        self.client.publish(
            topic, json.dumps({"msg_id": mid, "kind": kind}), qos=S.MQTT_QOS
        )

    # ------------------------------------------------------------ db helpers
    def _con(self):
        return self.con

    def _exists(self, table: str, key: str, val: str) -> bool:
        return self.con.execute(f"SELECT 1 FROM {table} WHERE {key}=?", [val]).fetchone() is not None

    def _insert_telemetry(self, p: dict, sid: str) -> None:
        self.con.execute(
            """INSERT INTO readings
               (msg_id,station_id,ts_utc,seq,water_level_m,discharge_m3s,
                battery_pct,rssi_dbm,source,received_at)
               VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (msg_id) DO NOTHING""",
            [p["msg_id"], sid, p["ts_utc"], p.get("seq"), p.get("water_level_m"),
             p.get("discharge_m3s"), p.get("battery_pct"), p.get("rssi_dbm"),
             "SIMULASI (node)", now_iso()])

    def _insert_alarm(self, p: dict, sid: str) -> None:
        self.con.execute(
            """INSERT INTO alerts
               (alert_id,station_id,level,headline,area_desc,certainty,instruction,
                valid_from,valid_until,probability,created_at,sim_label,source)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (alert_id) DO NOTHING""",
            [p["alert_id"], sid, p["level"], p.get("headline"), p.get("area_desc"),
             p.get("certainty"), p.get("instruction"), p.get("valid_from"),
             p.get("valid_until"), p.get("probability"), now_iso(),
             p.get("sim_label", S.SIM_LABEL), "node-lokal"])

    def _insert_received(self, mid: str, kind: str, p: dict, sid: str, order: int) -> None:
        self.con.execute(
            """INSERT INTO gateway_received VALUES (?,?,?,?,?,?)
               ON CONFLICT (msg_id) DO NOTHING""",
            [mid, kind, 0 if kind == "alarm" else p.get("priority", 1),
             sid, now_iso(), order])

    def _stat(self, key: str, value: str) -> None:
        if self.con is None:
            return
        self.con.execute("""INSERT INTO gateway_stats VALUES (?,?)
                            ON CONFLICT (key) DO UPDATE SET value=excluded.value""", [key, value])

    def _source(self, status: str, error: str | None) -> None:
        if self.con is None:
            return
        self.con.execute("""UPDATE source_status SET status=?, last_success_utc=?, last_error=?
                            WHERE source=?""",
                         [status, now_iso() if status == "ok" else None, error, SOURCE_NAME])

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.client.connect_async(S.MQTT_HOST, S.MQTT_PORT, keepalive=30)
        self.client.loop_start()

    def stop(self) -> None:
        try:
            self.client.loop_stop()
        except RuntimeError:
            pass  # loop belum pernah dimulai (mis. port API gagal bind)
        try:
            self.client.disconnect()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.con.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.csv_f.close()
        except Exception:  # noqa: BLE001
            pass

    def run(self, duration: int | None = None) -> None:
        self.start()
        try:
            if duration:
                time.sleep(duration)
            else:
                while True:
                    time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()


def start_gateway_thread(db_file: Path | None = None, log_csv: Path | None = None) -> Gateway:
    g = Gateway(db_file=db_file, log_csv=log_csv)
    t = threading.Thread(target=g.start, daemon=True, name="mqtt-gateway")
    t.start()
    return g


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=int, default=0)
    ap.add_argument("--log", type=str, default=None)
    args = ap.parse_args(argv)
    g = Gateway(log_csv=Path(args.log) if args.log else None)
    g.run(args.duration or None)


if __name__ == "__main__":
    main()
