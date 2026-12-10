"""Simulator node sensor muka air (AWLR) dengan buffer lokal & antrean prioritas.

Yang benar-benar dijalankan (bukan sekadar ilustrasi):
  - tulis SQLite SEBELUM publish
  - evaluasi ambang lokal -> alarm CAP
  - outbox prioritas: alarm > telemetri terbaru > riwayat
  - MQTT QoS 1, retry backoff, hapus setelah ACK
  - aturan buffer penuh: buang telemetri tertua, alarm tidak pernah dibuang

Jalankan:
  python -m src.edge.node --all --scenario event --interval 3 --ticks 120
"""
from __future__ import annotations

import argparse
import json
import math
import random
import signal
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.edge.buffer import EdgeBuffer, iso, now_utc  # noqa: E402

INSTRUCTIONS = {
    "WASPADA": "Pantau muka air tiap 15 menit. Periksa jalur evakuasi dan stok logistik posko.",
    "SIAGA": "Aktifkan posko siaga. Siapkan evakuasi desa bantaran dan cek kebutuhan kelompok rentan.",
    "AWAS": "Evakuasi segera desa bantaran. Buka posko pengungsian. Hentikan aktivitas di sungai.",
}
RANK = {"NORMAL": 0, "WASPADA": 1, "SIAGA": 2, "AWAS": 3}


def level_from_wl(wl: float, st: dict) -> str:
    if wl >= st["wl_awas"]:
        return "AWAS"
    if wl >= st["wl_siaga"]:
        return "SIAGA"
    if wl >= st["wl_waspada"]:
        return "WASPADA"
    return "NORMAL"


def load_station_series(sid: str) -> pd.DataFrame:
    return pd.read_csv(S.DATA_RAW / "hydro" / f"{sid}_daily.csv", parse_dates=["date"])


def smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class Curve:
    """Kurva debit untuk skenario demo (SIMULASI)."""

    def __init__(self, sid: str, scenario: str, ticks: int, offset: int = 0):
        d = load_station_series(sid)
        q = d["discharge_m3s"].dropna()
        self.q40 = float(q.quantile(0.40))
        self.q50 = float(q.quantile(0.50))
        self.q60 = float(q.quantile(0.60))
        self.q97 = float(q.quantile(0.97))
        self.scenario = scenario
        # ticks=0 berarti berjalan terus; kurva demo tetap butuh periode.
        self.ticks = ticks if ticks and ticks > 0 else 60
        self.offset = offset
        self.replay = None
        if scenario == "replay":
            d = d.dropna(subset=["discharge_m3s"]).tail(400).reset_index(drop=True)
            best_i, best = 0, -1
            for i in range(len(d) - 3):
                v = d.loc[i:i + 2, "discharge_m3s"].mean()
                if v > best:
                    best, best_i = v, i
            self.replay = d.loc[max(0, best_i - 5): best_i + 8, "discharge_m3s"].tolist()

    def value(self, tick: int) -> float:
        t = tick + self.offset
        if self.scenario == "normal":
            base = self.q50
        elif self.scenario == "replay" and self.replay:
            n = len(self.replay)
            pos = (t % max(1, self.ticks)) / max(1, self.ticks) * (n - 1)
            i = int(pos)
            frac = pos - i
            base = self.replay[i] * (1 - frac) + self.replay[min(i + 1, n - 1)] * frac
        else:  # event
            p = (t % max(1, self.ticks)) / max(1, self.ticks)
            peak = self.q97 * 1.04
            if p < 0.12:
                base = self.q50
            elif p < 0.52:
                base = self.q50 + (peak - self.q50) * smoothstep((p - 0.12) / 0.40)
            elif p < 0.68:
                base = peak * (1 + 0.01 * math.sin(t * 0.9))
            else:
                base = peak - (peak - self.q60) * smoothstep((p - 0.68) / 0.32)
        noise = 1 + 0.012 * math.sin(t * 1.7) + 0.008 * random.uniform(-1, 1)
        return max(1.0, base * noise)


class Publisher:
    def __init__(self, sid: str, buffer: EdgeBuffer):
        self.sid = sid
        self.buffer = buffer
        self.connected = False
        self.sent = 0
        self.acked = 0
        self.failed = 0
        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"node-{sid}-{uuid.uuid4().hex[:6]}",
            clean_session=True,
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        ok = getattr(reason_code, "value", reason_code) == 0
        self.connected = ok
        if ok:
            # ACK end-to-end: outbox baru dihapus setelah gateway mengonfirmasi
            # bahwa pesan sudah masuk database.
            client.subscribe(f"{S.MQTT_TOPIC_ROOT}/ack/{self.sid}", qos=S.MQTT_QOS)
        self.buffer.log("MQTT_CONNECTED" if ok else "MQTT_CONNECT_FAIL",
                        f"reason={reason_code}")
        print(f"[{self.sid}] MQTT {'tersambung' if ok else 'gagal'} ({reason_code})", flush=True)

    def _on_message(self, client, userdata, msg):
        try:
            p = json.loads(msg.payload.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return
        mid = p.get("msg_id")
        if not mid:
            return
        self.buffer.mark_sent(mid)
        self.acked += 1

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self.connected = False
        self.buffer.log("MQTT_DISCONNECTED", f"reason={reason_code}")
        print(f"[{self.sid}] MQTT terputus ({reason_code}) — data masuk buffer", flush=True)

    def start(self) -> None:
        self.client.connect_async(S.MQTT_HOST, S.MQTT_PORT, keepalive=30)
        self.client.loop_start()

    def stop(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()

    def publish_pending(self, batch: int = 30) -> int:
        if not self.connected:
            return 0
        rows = self.buffer.drain_batch(batch)
        n = 0
        for row in rows:
            topic = (f"{S.MQTT_TOPIC_ROOT}/{row['station_id']}/"
                     f"{'alarm' if row['kind'] == 'alarm' else 'telemetry'}")
            info = self.client.publish(topic, row["payload"], qos=S.MQTT_QOS)
            try:
                info.wait_for_publish(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            # Jangan hapus dari outbox di sini. Tunggu ACK gateway lewat
            # topik kapuas/ack/<station>. Ini yang menjamin tidak ada data hilang.
            self.buffer.note_attempt(row["msg_id"])
            if info.is_published():
                n += 1
                self.sent += 1
            else:
                self.failed += 1
                break
        return n


class Node:
    def __init__(self, st: dict, scenario: str, ticks: int, offset: int,
                 interval: float, reset: bool = False):
        self.st = st
        self.sid = st["id"]
        if reset:
            p = S.DATA_PROCESSED / "edge" / f"edge_{self.sid}.db"
            for suf in ["", "-wal", "-shm"]:
                f = Path(str(p) + suf)
                if f.exists():
                    f.unlink()
        self.buf = EdgeBuffer(self.sid)
        self.pub = Publisher(self.sid, self.buf)
        self.curve = Curve(self.sid, scenario, ticks, offset)
        self.interval = interval
        self.ticks = ticks
        self.scenario = scenario
        self.stop_flag = False

    def _alarm_payload(self, level: str, wl: float, q: float, seq: int) -> dict:
        ts = now_utc()
        aid = f"ALT-{self.sid}-{level}-{ts.strftime('%Y%m%d%H%M%S')}-{seq}"
        return {
            "kind": "alarm",
            "alert_id": aid,
            "station_id": self.sid,
            "station_name": self.st["name"],
            "level": level,
            "headline": f"Debit Kapuas melewati ambang {level} di {self.st['name']}",
            "area_desc": (f"{self.st['name']}, Kec. {self.st['kecamatan']}; "
                          f"desa terdekat: {self.st.get('nearest_village') or '-'}"),
            "certainty": "Tinggi — evaluasi ambang lokal pada node (tidak bergantung cloud)",
            "instruction": INSTRUCTIONS[level],
            "valid_from": iso(ts),
            "valid_until": iso(ts + timedelta(hours=6)),
            "probability": None,
            "water_level_m": round(wl, 2),
            "discharge_m3s": round(q, 1),
            "sim_label": S.SIM_LABEL,
            "source": "node-lokal",
            "ts_utc": iso(ts),
        }

    def tick(self, i: int) -> None:
        state = self.buf.state()
        seq = int(state.get("seq", 0)) + 1
        battery = float(state.get("battery_pct", 92.0))
        battery = max(5.0, battery - 0.008)
        last_level = state.get("last_level", "NORMAL")

        q = self.curve.value(i)
        wl = S.STAGE["base_m"] + S.STAGE["span_m"] * (q / self.st["q_siaga"])
        level = level_from_wl(wl, self.st)
        ts = now_utc()

        payload = {
            "kind": "telemetry",
            "msg_id": f"{self.sid}-{seq:08d}-{uuid.uuid4().hex[:6]}",
            "station_id": self.sid,
            "station_name": self.st["name"],
            "seq": seq,
            "ts_utc": iso(ts),
            "sim_minute": i,
            "water_level_m": round(wl, 3),
            "discharge_m3s": round(q, 1),
            "battery_pct": round(battery, 2),
            "rssi_dbm": round(-68 + random.uniform(-6, 6), 1),
            "level": level,
            "scenario": self.scenario,
            "sim_label": S.SIM_LABEL,
            "source": "node-simulasi",
        }
        self.buf.enqueue_reading(payload)

        # evaluasi lokal: alarm dibuat & disimpan SEBELUM mencoba publish
        if RANK[level] > RANK.get(last_level, 0):
            ap = self._alarm_payload(level, wl, q, seq)
            self.buf.enqueue_alarm(ap)
            self.buf.log("LOCAL_ALARM", f"{level} wl={wl:.2f} q={q:.0f}")
            print(f"[{self.sid}] ALARM LOKAL {level} wl={wl:.2f}m q={q:.0f}", flush=True)
        elif RANK[level] < RANK.get(last_level, 0):
            self.buf.log("LEVEL_DOWN", f"{last_level}->{level} wl={wl:.2f}")

        self.buf.set_state(seq=seq, battery_pct=battery, last_level=level)
        sent = self.pub.publish_pending()
        self.buf.enforce_limit()
        if i % 10 == 0:
            s = self.buf.stats()
            print(f"[{self.sid}] t={i:03d} lvl={level:7s} wl={wl:4.2f}m q={q:6.0f} "
                  f"buf={s['outbox']:3d} sent={s['readings_sent']:3d} mqtt={'ON' if self.pub.connected else 'OFF'}",
                  flush=True)
        return sent

    def run(self) -> None:
        self.pub.start()
        time.sleep(0.8)
        i = 0
        while not self.stop_flag and (self.ticks <= 0 or i < self.ticks):
            self.tick(i)
            i += 1
            for _ in range(int(self.interval * 10)):
                if self.stop_flag:
                    break
                time.sleep(0.1)
        # beri kesempatan drain terakhir + tunggu ACK gateway
        for _ in range(60):
            # Jika broker mati, jangan menggantung: data tetap aman di outbox.
            if not self.pub.connected and self.buf.stats()["outbox"] > 0:
                break
            self.pub.publish_pending()
            if self.buf.stats()["outbox"] == 0:
                break
            time.sleep(0.25)
        self.pub.stop()
        s = self.buf.stats()
        self.buf.log("NODE_STOP", json.dumps(s))
        print(f"[{self.sid}] STOP buf={s['outbox']} unsent_alarm={s['unsent_alarms']} "
              f"sent={s['readings_sent']}", flush=True)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--station", action="append", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--scenario", choices=["event", "normal", "replay"], default="event")
    ap.add_argument("--interval", type=float, default=S.NODE_PUBLISH_INTERVAL_S)
    ap.add_argument("--ticks", type=int, default=0)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--stop-file", type=str, default=None,
                    help="berhenti graceful saat file ini muncul (uji gangguan)")
    args = ap.parse_args(argv)

    thresholds = json.loads((S.ARTIFACTS / "thresholds.json").read_text(encoding="utf-8"))
    summary = json.loads((S.DATA_PROCESSED / "static" / "static_summary.json").read_text(encoding="utf-8"))
    stations = summary["stations"]
    if not args.all and args.station:
        stations = [s for s in stations if s["id"] in args.station]
    for s in stations:
        th = thresholds[s["id"]]
        s["q_siaga"] = th["siaga"]
        s["wl_waspada"] = S.STAGE["base_m"] + S.STAGE["span_m"] * (th["waspada"] / th["siaga"])
        s["wl_siaga"] = S.STAGE["base_m"] + S.STAGE["span_m"]
        s["wl_awas"] = S.STAGE["base_m"] + S.STAGE["span_m"] * (th["awas"] / th["siaga"])

    nodes = []
    for idx, st in enumerate(stations):
        nodes.append(Node(st, args.scenario, args.ticks, offset=idx * 3,
                          interval=args.interval, reset=args.reset))

    threads = [threading.Thread(target=n.run, daemon=True) for n in nodes]
    for t in threads:
        t.start()

    stop = {"v": False}

    def handler(*_):
        stop["v"] = True
        for n in nodes:
            n.stop_flag = True
    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)
    # Windows: Ctrl+Break / send_signal(CTRL_BREAK_EVENT) -> SIGBREAK
    if hasattr(signal, "SIGBREAK"):
        try:
            signal.signal(signal.SIGBREAK, handler)
        except (ValueError, OSError):
            pass

    stop_path = Path(args.stop_file) if args.stop_file else None
    while any(t.is_alive() for t in threads):
        time.sleep(0.5)
        if stop["v"] or (stop_path and stop_path.exists()):
            stop["v"] = True
            for n in nodes:
                n.stop_flag = True
    print("Semua node berhenti.", flush=True)


if __name__ == "__main__":
    main()
