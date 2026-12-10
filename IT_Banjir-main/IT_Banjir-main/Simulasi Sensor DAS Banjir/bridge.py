import json
import time
import serial
import requests

SUPABASE_URL = "https://xkcwunxmhycrtusxxcdr.supabase.co/rest/v1/simulated_telemetry"
SUPABASE_KEY = "sb_publishable_Yl8iMs8KRS8HMGt6gDRMoQ_lf22HNAf"
HEADERS = {
    "Content-Type": "application/json",
    "apikey": "sb_publishable_Yl8iMs8KRS8HMGt6gDRMoQ_lf22HNAf",
    "Prefer": "return=minimal"
}

def main():
    print("Menghubungkan ke Serial Wokwi (rfc2217://localhost:4000)...", flush=True)
    with requests.Session() as session:
        while True:
            try:
                ser = serial.serial_for_url("rfc2217://localhost:4000", baudrate=115200, timeout=1)
                print("[OK] Terhubung ke Wokwi! Menunggu pembacaan sensor...\n", flush=True)

                while True:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line.startswith("{") and line.endswith("}"):
                        try:
                            data = json.loads(line)
                            res = session.post(
                                SUPABASE_URL,
                                headers=HEADERS,
                                json=data,
                                timeout=(3, 5),
                            )
                            if res.status_code in (200, 201, 204):
                                ser.write(b"ACK\n")
                                print(
                                    f"[SUKSES -> SUPABASE] Debit={data.get('discharge_m3s', 0)} m3/s | "
                                    f"Hujan={data.get('rainfall_mm_per_hour', 0)} mm/jam | "
                                    f"Alarm={data.get('local_alarm_triggered', False)}",
                                    flush=True
                                )
                            else:
                                print(f"[HTTP ERROR {res.status_code}] {res.text}", flush=True)
                        except requests.RequestException as e:
                            print(f"[GAGAL KIRIM] Koneksi Supabase bermasalah: {e}", flush=True)
                        except json.JSONDecodeError as e:
                            print(f"[GAGAL PROSES] Data JSON tidak valid: {e}", flush=True)

            except serial.SerialException as e:
                print(f"Menunggu simulasi Wokwi dijalankan di VS Code... ({e})", flush=True)
                time.sleep(2)

if __name__ == "__main__":
    main()
