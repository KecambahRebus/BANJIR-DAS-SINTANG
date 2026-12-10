"""Uji gangguan 5 langkah (R5) — offline-first.

Langkah:
  1. Hentikan broker MQTT saat node mengirim (simulasi putus jaringan).
  2. Amati buffer lokal tumbuh, data tidak hilang, alarm tetap dibuat.
  3. Amati dashboard/API menandai data basi (stale), bukan menampilkan data palsu.
  4. Nyalakan broker kembali; ukur waktu pemulihan (RTO) dan pengurasan antrean.
  5. Verifikasi tidak ada kehilangan data, tidak ada baris duplikat, alarm didahulukan.

Jalankan (API harus hidup):
  python scripts/fault_test.py --duration 300
"""
from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import settings as S  # noqa: E402
from src.edge.buffer import EDGE_DIR, aggregate_stats  # noqa: E402

API = "http://127.0.0.1:8090"


def iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def get(path: str, timeout: float = 20):
    with urllib.request.urlopen(API + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post(path: str, timeout: float = 30):
    req = urllib.request.Request(API + path, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def stop_node(proc: subprocess.Popen, stop_file: Path | None = None) -> None:
    """Hentikan node secara graceful agar outbox dikuras sebelum proses mati.

    Di Windows `terminate()` = TerminateProcess (tanpa cleanup). Stop-file
    adalah jalur utama (andal lintas platform): node berhenti menghasilkan data
    baru, menguras outbox, lalu keluar sendiri.
    """
    if proc.poll() is not None:
        return
    if stop_file is not None:
        stop_file.write_text("stop", encoding="utf-8")
    try:
        proc.wait(timeout=45)
        if stop_file is not None and stop_file.exists():
            stop_file.unlink()
        return
    except subprocess.TimeoutExpired:
        pass
    # fallback terakhir bila stop-file tidak terbaca
    try:
        if hasattr(signal, "CTRL_BREAK_EVENT"):
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.terminate()
    except Exception:  # noqa: BLE001
        proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
    if stop_file is not None and stop_file.exists():
        stop_file.unlink()


def wait_for(fn, timeout: float, interval: float = 1.0, desc: str = ""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            v = fn()
            if v:
                return v
        except Exception:  # noqa: BLE001
            pass
        time.sleep(interval)
    print(f"  ! timeout menunggu {desc} ({timeout:.0f} s)", flush=True)
    return None


def buffer_now() -> dict:
    b = aggregate_stats()
    summary = {k: v for k, v in b.items() if k != "nodes"}
    summary["nodes"] = b["nodes"]
    return summary


def compact_report(rep: dict) -> dict:
    return {
        "readings_sim": rep["readings_sim"],
        "readings_sim_distinct": rep["readings_sim_distinct"],
        "alerts_node": rep["alerts_node"],
        "alerts_forecast": rep["alerts_forecast"],
        "gateway_received": rep["gateway_received"],
        "recv_min": rep["recv_min"],
        "recv_max": rep["recv_max"],
        "duplicates_stat": rep["duplicates_stat"],
    }


def main(argv=None) -> int:
    global API
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default=API)
    ap.add_argument("--duration", type=int, default=S.FAULT_TEST_DURATION_S,
                    help="lama broker dimatikan (detik); brief 5-10 menit")
    ap.add_argument("--warmup", type=float, default=12.0)
    ap.add_argument("--sample", type=float, default=5.0)
    ap.add_argument("--drain-timeout", type=float, default=240.0)
    ap.add_argument("--interval", type=float, default=0.5,
                    help="interval node (detik) saat uji")
    ap.add_argument("--no-reset", action="store_true",
                    help="jangan hapus buffer node lama")
    ap.add_argument("--post-run", type=float, default=0.0,
                    help="setelah uji, jalankan node normal sekian detik")
    args = ap.parse_args(argv)
    API = args.api.rstrip("/")

    ts = stamp()
    log_json = S.LOGS / f"fault_test_{ts}.json"
    log_md = S.LOGS / f"fault_test_{ts}.md"
    node_log_path = S.LOGS / f"fault_nodes_{ts}.log"
    stop_file = S.LOGS / f"stop_{ts}.flag"
    if stop_file.exists():
        stop_file.unlink()
    S.LOGS.mkdir(parents=True, exist_ok=True)

    print(f"=== UJI GANGGUAN SIGAP KAPUAS — {ts} ===", flush=True)
    print(f"API: {API} · durasi putus: {args.duration}s", flush=True)

    # ---------------------------------------------------------------- prasyarat
    try:
        health = get("/api/health")
    except Exception as e:  # noqa: BLE001
        print(f"API tidak dapat dihubungi: {e}")
        print("Jalankan lebih dulu: python -m src.api.main")
        return 2
    print(f"API OK: {health.get('sim')}", flush=True)

    if not args.no_reset:
        for f in EDGE_DIR.glob("edge_*.db*"):
            try:
                f.unlink()
            except OSError:
                pass
        print("Buffer node lama dibersihkan.", flush=True)

    base_rep = get("/api/fault/report")
    base = compact_report(base_rep)
    base_buffer = base_rep["buffer"]
    print(f"Baseline: {base}", flush=True)

    # ---------------------------------------------------------------- jalankan node
    node_log = open(node_log_path, "w", encoding="utf-8")
    cmd = [
        sys.executable, "-m", "src.edge.node", "--all",
        "--scenario", "event", "--interval", str(args.interval), "--ticks", "0",
        "--stop-file", str(stop_file),
    ]
    proc = subprocess.Popen(
        cmd, cwd=str(ROOT), stdout=node_log, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    print(f"Node dijalankan (pid {proc.pid}); warmup {args.warmup:.0f}s…", flush=True)

    result: dict = {
        "started_at_utc": iso(),
        "config": {"duration_s": args.duration, "interval_s": args.interval,
                   "warmup_s": args.warmup, "sample_s": args.sample,
                   "api": API, "node_pid": proc.pid},
        "baseline": base,
        "baseline_buffer": {k: base_buffer.get(k) for k in
                            ["total_outbox", "total_unsent_alarms", "total_readings"]},
        "steps": {},
    }

    try:
        time.sleep(args.warmup)
        warm_rep = get("/api/fault/report")
        warm = compact_report(warm_rep)
        warm_status = get("/api/status")
        result["warmup"] = {
            "report": warm,
            "mqtt_connected": warm_status.get("mqtt_connected"),
            "data_age_s": warm_status.get("data_age_s"),
            "buffer": {k: warm_rep["buffer"].get(k) for k in
                       ["total_outbox", "total_unsent_alarms", "total_readings"]},
        }
        print(f"Warmup: data masuk, buffer={warm_rep['buffer']['total_outbox']}", flush=True)

        # ------------------------------------------------------------ LANGKAH 1
        print("\n[1/5] Hentikan broker MQTT…", flush=True)
        stop_res = post("/api/fault/broker?action=stop")
        time.sleep(3)
        st = get("/api/status")
        result["steps"]["1_broker_stop"] = {
            "at_utc": iso(),
            "endpoint": stop_res,
            "mqtt_connected": st.get("mqtt_connected"),
            "broker_up": stop_res.get("broker_up"),
        }
        print(f"  broker_up={stop_res.get('broker_up')} mqtt={st.get('mqtt_connected')}", flush=True)

        # ------------------------------------------------------------ LANGKAH 2
        print(f"[2/5] Amati buffer selama {args.duration}s (sampel {args.sample}s)…", flush=True)
        samples = []
        t0 = time.time()
        while time.time() - t0 < args.duration:
            b = buffer_now()
            st = get("/api/status")
            samples.append({
                "t_s": round(time.time() - t0, 1),
                "at_utc": iso(),
                "outbox": b["total_outbox"],
                "unsent_alarms": b["total_unsent_alarms"],
                "edge_readings": sum(n.get("readings", 0) for n in b["nodes"]),
                "data_age_s": st.get("data_age_s"),
                "stale": st.get("stale"),
                "mqtt_connected": st.get("mqtt_connected"),
            })
            if len(samples) % 6 == 1:
                print(f"  t={samples[-1]['t_s']:5.0f}s outbox={b['total_outbox']:4d} "
                      f"alarm={b['total_unsent_alarms']:2d} age={st.get('data_age_s')}", flush=True)
            time.sleep(min(args.sample, max(0.2, args.duration - (time.time() - t0))))

        outage_b = buffer_now()
        outage_rep = get("/api/fault/report")
        outage = compact_report(outage_rep)
        result["steps"]["2_outage"] = {
            "at_utc": iso(),
            "samples": samples,
            "max_outbox": max(s["outbox"] for s in samples) if samples else 0,
            "max_unsent_alarms": max(s["unsent_alarms"] for s in samples) if samples else 0,
            "max_data_age_s": max((s["data_age_s"] or 0) for s in samples) if samples else 0,
            "stale_seen": any(bool(s["stale"]) for s in samples),
            "buffer": {k: outage_b.get(k) for k in
                       ["total_outbox", "total_unsent_alarms", "total_readings"]},
            "report": outage,
            "alarms_total_edge": sum(n.get("alarms_total", 0) for n in outage_b["nodes"]),
            "alarms_sent_edge": sum(n.get("alarms_sent", 0) for n in outage_b["nodes"]),
        }
        print(f"  outbox maks={result['steps']['2_outage']['max_outbox']} "
              f"alarm belum terkirim={result['steps']['2_outage']['max_unsent_alarms']} "
              f"stale={result['steps']['2_outage']['stale_seen']}", flush=True)

        # Rekam backlog saat broker masih mati. Node TETAP hidup agar dapat menguras
        # antreannya setelah broker kembali.
        backlog_b = buffer_now()
        result["steps"]["3_backlog"] = {
            "at_utc": iso(),
            "edge_readings": sum(n.get("readings", 0) for n in backlog_b["nodes"]),
            "alarms_total_edge": sum(n.get("alarms_total", 0) for n in backlog_b["nodes"]),
            "outbox": backlog_b["total_outbox"],
            "unsent_alarms": backlog_b["total_unsent_alarms"],
        }
        print(f"  backlog: edge_readings={result['steps']['3_backlog']['edge_readings']} "
              f"alarm_total={result['steps']['3_backlog']['alarms_total_edge']} "
              f"outbox={backlog_b['total_outbox']}", flush=True)

        # ------------------------------------------------------------ LANGKAH 4
        print("[4/5] Nyalakan broker kembali; ukur RTO & pengurasan…", flush=True)
        pre_restart = get("/api/fault/report")
        pre_restart_max = pre_restart["recv_max"] or 0
        t_restart = time.time()
        start_res = post("/api/fault/broker?action=start")

        reconnected = wait_for(
            lambda: get("/api/status").get("mqtt_connected"),
            timeout=90, interval=1.0, desc="gateway reconnect",
        )
        t_reconnect = time.time() - t_restart

        # Fase 1: node masih hidup; antrean harus turun mendekati nol.
        drain_start = time.time()
        drained_live = False
        t_live = None
        drain_samples = []
        while time.time() - drain_start < args.drain_timeout:
            b = buffer_now()
            drain_samples.append({"t_s": round(time.time() - drain_start, 1),
                                  "outbox": b["total_outbox"],
                                  "unsent_alarms": b["total_unsent_alarms"]})
            if b["total_outbox"] <= 8:
                drained_live = True
                t_live = time.time() - t_restart
                break
            time.sleep(1.0)

        # Fase 2: hentikan node secara graceful (drain dulu), lalu pastikan
        # sisa antrean benar-benar kosong.
        stop_node(proc, stop_file)
        time.sleep(1.0)
        final_drain_start = time.time()
        final_drained = False
        while time.time() - final_drain_start < 60:
            b = buffer_now()
            if b["total_outbox"] == 0:
                final_drained = True
                break
            time.sleep(1.0)
        final_b = buffer_now()
        final_rep = get(f"/api/fault/report?after={pre_restart_max}&limit=500")
        rto = time.time() - t_restart
        result["steps"]["4_recovery"] = {
            "at_utc": iso(),
            "broker_start": start_res,
            "reconnected": bool(reconnected),
            "t_reconnect_s": round(t_reconnect, 1),
            "t_live_s": round(t_live, 1) if t_live is not None else None,
            "rto_s": round(rto, 1),
            "drained_live": drained_live,
            "final_drained": final_drained,
            "drain_samples": drain_samples,
            "final_outbox": final_b["total_outbox"],
            "final_unsent_alarms": final_b["total_unsent_alarms"],
            "rows_after_restart": final_rep["rows"],
        }
        print(f"  reconnect={reconnected} live={t_live} RTO={rto:.1f}s "
              f"final_drained={final_drained} outbox={final_b['total_outbox']}", flush=True)

        # ------------------------------------------------------------ LANGKAH 5
        print("[5/5] Verifikasi integritas & urutan…", flush=True)
        time.sleep(2.0)
        final = get("/api/fault/report")
        final_after = get(f"/api/fault/report?after={base['recv_max'] or 0}")
        edge_readings = sum(n.get("readings", 0) for n in final_b["nodes"])
        alarms_total_edge = sum(n.get("alarms_total", 0) for n in final_b["nodes"])
        db_delta = final["readings_sim"] - base["readings_sim"]
        lost = edge_readings - db_delta
        dup_rows = final["readings_sim"] - final["readings_sim_distinct"]
        recv_delta = final_after["gateway_received_after"]
        alerts_delta = final["alerts_node"] - base["alerts_node"]
        duplicates_delta = (final["duplicates_stat"] or 0) - (base["duplicates_stat"] or 0)
        order_rows = final_rep["rows"]
        first_kinds = [r["kind"] for r in order_rows[:8]]
        first_alarm = next((i for i, r in enumerate(order_rows) if r["kind"] == "alarm"), None)
        first_telemetry = next((i for i, r in enumerate(order_rows) if r["kind"] == "telemetry"), None)
        alarms_first = (
            first_alarm is not None
            and (first_telemetry is None or first_alarm < first_telemetry)
        )
        # Prioritas dijamin per node. Antara node, pesan dapat berselang-seling.
        first_by_station = {}
        for r in order_rows:
            first_by_station.setdefault(r["station_id"], r["kind"])
        stations_with_alarm = {r["station_id"] for r in order_rows if r["kind"] == "alarm"}
        alarms_first_per_station = bool(stations_with_alarm) and all(
            first_by_station.get(s) == "alarm" for s in stations_with_alarm
        )
        contiguous = (
            final_after["recv_min_after"] is not None
            and final_after["recv_max_after"] is not None
            and final_after["gateway_received_after"]
            == final_after["recv_max_after"] - final_after["recv_min_after"] + 1
        )

        stale_required = args.duration >= 130
        checks = {
            "broker_terhenti": result["steps"]["1_broker_stop"]["broker_up"] is False,
            "buffer_tumbuh": result["steps"]["2_outage"]["max_outbox"] > 0,
            "alarm_lokal_dibuat": alarms_total_edge > 0,
            # ambang stale API = 120 s; uji pendek tidak dapat membuktikan ini
            "stale_ditandai": result["steps"]["2_outage"]["stale_seen"] or not stale_required,
            "antrean_terkuras": final_drained and final_b["total_outbox"] == 0,
            "tidak_ada_data_hilang": lost == 0,
            "tidak_ada_baris_duplikat": dup_rows == 0,
            "semua_alarm_terkirim": alerts_delta == alarms_total_edge,
            "alarm_didahulukan": alarms_first_per_station,
            "urutan_tanpa_lubang": contiguous,
        }
        result["steps"]["5_integrity"] = {
            "at_utc": iso(),
            "edge_readings": edge_readings,
            "db_delta": db_delta,
            "lost": lost,
            "dup_rows": dup_rows,
            "duplicates_delta": duplicates_delta,
            "received_delta": recv_delta,
            "alerts_delta": alerts_delta,
            "alarms_total_edge": alarms_total_edge,
            "first_kinds_after_restart": first_kinds,
            "alarms_first": alarms_first,
            "alarms_first_per_station": alarms_first_per_station,
            "first_by_station": first_by_station,
            "contiguous": contiguous,
            "final_report": compact_report(final),
            "checks": checks,
            "stale_required": stale_required,
            "pass": all(checks.values()),
        }
        for k, v in checks.items():
            print(f"  {'OK  ' if v else 'FAIL'} {k}", flush=True)
        print(f"  edge={edge_readings} db_delta={db_delta} lost={lost} "
              f"dup_rows={dup_rows} alerts_delta={alerts_delta}", flush=True)

    finally:
        stop_node(proc, stop_file)
        node_log.close()

    result["finished_at_utc"] = iso()
    result["node_log"] = str(node_log_path)
    passed = result["steps"].get("5_integrity", {}).get("pass", False)
    result["pass"] = bool(passed)

    log_json.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    write_markdown(log_md, result)
    print(f"\n=== {'LULUS' if passed else 'GAGAL'} ===")
    print(f"Log: {log_json}")
    print(f"     {log_md}")

    if args.post_run > 0:
        print(f"Menjalankan node normal {args.post_run:.0f}s untuk memulihkan dashboard…", flush=True)
        subprocess.run(
            [sys.executable, "-m", "src.edge.node", "--all", "--scenario", "normal",
             "--interval", "1", "--ticks", str(int(args.post_run))],
            cwd=str(ROOT), check=False,
        )
    return 0 if passed else 1


def write_markdown(path: Path, r: dict) -> None:
    s1 = r["steps"]["1_broker_stop"]
    s2 = r["steps"]["2_outage"]
    s3 = r["steps"]["3_backlog"]
    s4 = r["steps"]["4_recovery"]
    s5 = r["steps"]["5_integrity"]
    lines = [
        "# Log Uji Gangguan 5 Langkah",
        "",
        f"- Mulai: **{r['started_at_utc']}**",
        f"- Selesai: **{r['finished_at_utc']}**",
        f"- Durasi broker mati: **{r['config']['duration_s']} s**",
        f"- Interval node: **{r['config']['interval_s']} s**",
        f"- Hasil: **{'LULUS' if r['pass'] else 'GAGAL'}**",
        "",
        "## Ringkasan",
        "",
        "| Metrik | Nilai |",
        "|---|---|",
        f"| Broker terhenti | {s1['broker_up'] is False} |",
        f"| Outbox maksimum saat putus | {s2['max_outbox']} pesan |",
        f"| Alarm lokal belum terkirim (maks) | {s2['max_unsent_alarms']} |",
        f"| Data basi terdeteksi | {s2['stale_seen']} (age maks {s2['max_data_age_s']:.0f} s) |",
        f"| Pembacaan dibuat node | {s3['edge_readings']} |",
        f"| Alarm dibuat node | {s3['alarms_total_edge']} |",
        f"| Waktu reconnect | {s4['t_reconnect_s']} s |",
        f"| Waktu antrean kembali normal (live) | {s4['t_live_s']} s |",
        f"| RTO (broker hidup → antrean kosong) | {s4['rto_s']} s |",
        f"| Antrean benar-benar kosong | {s4['final_drained']} |",
        f"| Data hilang | {s5['lost']} |",
        f"| Baris duplikat | {s5['dup_rows']} |",
        f"| Duplikat diterima (QoS 1, ditangani idempoten) | {s5['duplicates_delta']} |",
        f"| Alarm sampai di DB | {s5['alerts_delta']} / {s5['alarms_total_edge']} |",
        f"| Alarm didahulukan per stasiun | {s5['alarms_first_per_station']} |",
        f"| Urutan tanpa lubang | {s5['contiguous']} |",
        "",
        "## Checklist",
        "",
    ]
    for k, v in s5["checks"].items():
        lines.append(f"- [{'x' if v else ' '}] {k}")
    lines += [
        "",
        "## Sampel saat broker mati",
        "",
        "| t (s) | outbox | alarm belum terkirim | edge readings | data age (s) | stale |",
        "|---:|---:|---:|---:|---:|---|",
    ]
    for s in s2["samples"][:: max(1, len(s2["samples"]) // 12)]:
        lines.append(
            f"| {s['t_s']:.0f} | {s['outbox']} | {s['unsent_alarms']} | "
            f"{s['edge_readings']} | {s['data_age_s'] or 0:.0f} | {s['stale']} |"
        )
    lines += [
        "",
        "## Urutan penerimaan setelah broker hidup",
        "",
        f"`{', '.join(s5['first_kinds_after_restart']) or 'tidak ada'}`",
        "",
        f"Pesan pertama per stasiun: `{s5['first_by_station']}`",
        "",
        "Catatan: QoS 1 dapat mengirim ulang pesan; gateway idempoten memastikan "
        "tidak ada baris duplikat di database. Prioritas alarm dijamin di outbox "
        "masing-masing node; antar-node pesan dapat berselang-seling.",
        "",
        f"Log node: `{r['node_log']}`",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
