"""Utilitas HTTP: retry, backoff, cache, dan metadata atribusi."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from config import settings as S


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": S.HTTP_USER_AGENT, "Accept": "application/json"})
    return s


SESSION = _session()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime | None = None) -> str:
    return (dt or now_utc()).astimezone(timezone.utc).isoformat(timespec="seconds")


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_json(url: str, params: dict | None = None, *, tries: int = 4,
             timeout: int | None = None, backoff: float = 2.0) -> Any:
    last: Exception | None = None
    for i in range(tries):
        try:
            r = SESSION.get(url, params=params, timeout=timeout or S.HTTP_TIMEOUT)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(backoff * (2 ** i))
                continue
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(backoff * (2 ** i))
    raise RuntimeError(f"GET gagal setelah {tries} percobaan: {url} ({last})")


def overpass(query: str, *, tries: int = 5, timeout: int = 180) -> dict:
    last: Exception | None = None
    for i in range(tries):
        try:
            r = SESSION.post(S.OVERPASS_URL, data={"data": query},
                             timeout=timeout + 30)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(5 * (2 ** i))
                continue
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (2 ** i))
    raise RuntimeError(f"Overpass gagal: {last}")


def save_json(path: Path, payload: Any, *, source: str, url: str,
              attribution: str, extra: dict | None = None) -> Path:
    ensure_dir(path.parent)
    meta = {
        "source": source,
        "url": url,
        "attribution": attribution,
        "fetched_at_utc": iso_utc(),
        "license": extra.pop("license", None) if extra else None,
    }
    if extra:
        meta.update(extra)
    if isinstance(payload, dict):
        payload = dict(payload)
        payload["_meta"] = meta
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def cache_age_s(path: Path) -> float | None:
    if not path.exists():
        return None
    return time.time() - path.stat().st_mtime


def read_cache(path: Path, ttl_s: int) -> Any | None:
    age = cache_age_s(path)
    if age is None or age > ttl_s:
        return None
    return load_json(path)
