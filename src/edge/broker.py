"""Kontrol broker Mosquitto lokal untuk demo & uji gangguan."""
from __future__ import annotations

import shutil
import socket
import subprocess
import time
from pathlib import Path

from config import settings as S

CONF = S.ROOT / "config" / "mosquitto.conf"


def _exe() -> str:
    for p in [shutil.which("mosquitto"),
              r"C:\Program Files\Mosquitto\mosquitto.exe"]:
        if p and Path(p).exists():
            return p
    raise FileNotFoundError("mosquitto tidak ditemukan")


class Broker:
    def __init__(self, conf: Path | None = None):
        self.conf = conf or CONF
        self.proc: subprocess.Popen | None = None
        self.log_path = S.LOGS / "mosquitto.log"

    def is_port_open(self, timeout: float = 0.4) -> bool:
        try:
            with socket.create_connection((S.MQTT_HOST, S.MQTT_PORT), timeout=timeout):
                return True
        except OSError:
            return False

    def start(self, wait_s: float = 10.0) -> bool:
        if self.is_port_open():
            return True
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.log_path, "a", encoding="utf-8")
        self.proc = subprocess.Popen(
            [_exe(), "-c", str(self.conf), "-v"],
            stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        t0 = time.time()
        while time.time() - t0 < wait_s:
            if self.is_port_open():
                return True
            time.sleep(0.2)
        return False

    def _pids_on_port(self) -> set[str]:
        """Cari PID yang mendengarkan port MQTT (Windows netstat)."""
        try:
            out = subprocess.run(
                ["netstat", "-ano", "-p", "tcp"],
                capture_output=True, text=True, timeout=10,
            ).stdout
        except Exception:  # noqa: BLE001
            return set()
        pids = set()
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1].endswith(f":{S.MQTT_PORT}") and parts[3] == "LISTENING":
                pids.add(parts[4])
        return pids

    def stop(self) -> None:
        """Hentikan broker. Jika broker dijalankan proses lain, hentikan via PID port."""
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        else:
            for pid in self._pids_on_port():
                subprocess.run(["taskkill", "/F", "/PID", pid],
                               capture_output=True, timeout=10)
        self.proc = None
        t0 = time.time()
        while self.is_port_open() and time.time() - t0 < 8:
            time.sleep(0.2)

    def restart(self) -> bool:
        self.stop()
        return self.start()
