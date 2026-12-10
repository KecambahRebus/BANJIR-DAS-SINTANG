"""Peluncur demo lintas platform (alternatif run_all.ps1).

Menyalakan API (yang sekaligus memiliki broker MQTT), menunggu sehat,
menjalankan node SIMULASI, dan membuka dashboard.

  python scripts/run_demo.py                    # normal, node berjalan terus
  python scripts/run_demo.py --no-node          # API + dashboard saja
  python scripts/run_demo.py --scenario event --interval 2
  python scripts/run_demo.py --node-seconds 120
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402

BASE = f"http://{S.API_HOST}:{S.API_PORT}"


def healthy() -> bool:
    try:
        with urllib.request.urlopen(f"{BASE}/api/health", timeout=3) as r:
            import json
            return bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except Exception:  # noqa: BLE001
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-node", action="store_true")
    ap.add_argument("--scenario", choices=["normal", "event", "replay"], default="normal")
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--node-seconds", type=float, default=0)
    args = ap.parse_args(argv)

    children: list[subprocess.Popen] = []
    print("=== SIGAP KAPUAS — Demo Launcher ===")
    print(f"Dashboard : {BASE}")
    print("Broker    : %s:%s (dimiliki API)" % (S.MQTT_HOST, S.MQTT_PORT))

    if not healthy():
        print("Menyalakan API…")
        children.append(subprocess.Popen(
            [sys.executable, "-m", "src.api.main"], cwd=str(ROOT)))
        ok = False
        for _ in range(60):
            time.sleep(0.5)
            if healthy():
                ok = True
                break
        if not ok:
            print("API gagal sehat.")
            for c in children:
                c.terminate()
            return 1
        print("API sehat.")
    else:
        print("API sudah berjalan; memakai yang ada.")

    if not args.no_node:
        cmd = [sys.executable, "-m", "src.edge.node", "--all",
               "--scenario", args.scenario, "--interval", str(args.interval)]
        if args.node_seconds > 0:
            cmd += ["--ticks", str(int(args.node_seconds / args.interval))]
        print(f"Menjalankan node SIMULASI (scenario={args.scenario})…")
        children.append(subprocess.Popen(cmd, cwd=str(ROOT)))

    time.sleep(1)
    try:
        webbrowser.open(BASE)
    except Exception:  # noqa: BLE001
        pass
    print("Selesai. Tekan Ctrl+C untuk menghentikan proses yang diluncurkan skrip ini.")
    try:
        while any(c.poll() is None for c in children):
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nMenghentikan…")
    finally:
        for c in children:
            if c.poll() is None:
                c.terminate()
        for c in children:
            try:
                c.wait(timeout=10)
            except subprocess.TimeoutExpired:
                c.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
