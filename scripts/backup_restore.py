"""Backup 3-2-1 logis + uji restore untuk backend Supabase PostgreSQL/PostGIS.

Tidak menggunakan pg_dump binary. Semua tabel schema `kapuas` di-dump JSON + EWKB hex;
geometri SRID dipertahankan; restore di schema TERPISAH sementara, checksum per tabel
dibandingkan, lalu schema test dihapus. Tabel public existing tidak disentuh.

Jalankan:
  python scripts/backup_restore.py
  python scripts/backup_restore.py --keep 3
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from src.db.db import database_url  # noqa: E402

SOURCE_SCHEMA = "kapuas"
TABLES = [
    "stations", "readings", "alerts", "villages", "facilities",
    "flood_zones", "river", "kabupaten", "model_predictions",
    "source_status", "gateway_received", "gateway_stats", "app_meta",
    "forecast_daily", "artifacts",
]

# Kolom JSONB butuh cast eksplisit saat restore.
JSONB_COLUMNS = {("artifacts", "payload")}
OUT = ROOT / "backups"
LOGS = ROOT / "logs"


def now_ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _columns(con: psycopg.Connection, schema: str, table: str) -> list[str]:
    rows = con.execute(
        """SELECT column_name FROM information_schema.columns
           WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""",
        (schema, table),
    ).fetchall()
    return [r[0] for r in rows]


def dump_table(con: psycopg.Connection, schema: str, table: str) -> list[dict[str, Any]]:
    cols = _columns(con, schema, table)
    if not cols:
        return []
    quoted = [f'"{c}"' for c in cols]
    selects = [f"encode(ST_AsEWKB(\"geom\"),'hex') AS \"geom\"" if c == "geom" else f'"{c}"' for c in cols]
    sql = f"SELECT {','.join(selects)} FROM {schema}.{table}"
    rows = con.execute(sql).fetchall()
    # `quoted` dihitung untuk clarity; output key order mengikuti ordinal_position.
    _ = quoted
    out = [{c: v for c, v in zip(cols, row)} for row in rows]
    out.sort(key=lambda r: json.dumps(r, sort_keys=True, ensure_ascii=False, default=str))
    return out


def checksum(rows: list[dict[str, Any]]) -> str:
    payload = json.dumps(rows, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def restore_table(con: psycopg.Connection, schema: str, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    cols = _columns(con, schema, table)
    placeholders = []
    for c in cols:
        if c == "geom":
            placeholders.append("ST_GeomFromEWKB(decode(%s,'hex'))")
        elif (table, c) in JSONB_COLUMNS:
            placeholders.append("%s::jsonb")
        else:
            placeholders.append("%s")
    sql = (
        f"INSERT INTO {schema}.{table} ({','.join(chr(34) + c + chr(34) for c in cols)}) "
        f"VALUES ({','.join(placeholders)})"
    )
    cur = con.cursor()
    for row in rows:
        vals = []
        for c in cols:
            v = row.get(c)
            if (table, c) in JSONB_COLUMNS and v is not None and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False, default=str)
            vals.append(v)
        cur.execute(sql, vals)
    cur.close()


def create_restore_schema(con: psycopg.Connection, schema: str) -> None:
    """Create schema + table skeletons mengikuti information_schema source."""
    con.execute(f"CREATE SCHEMA {schema}")
    for table in TABLES:
        cols = con.execute(
            """SELECT column_name, data_type, udt_name, is_nullable, column_default
               FROM information_schema.columns
               WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""",
            (SOURCE_SCHEMA, table),
        ).fetchall()
        if not cols:
            continue
        defs = []
        for name, data_type, udt, nullable, default in cols:
            if name == "geom":
                typ = f"geometry(Geometry,4326)" if table != "stations" else "geometry(Point,4326)"
            elif data_type == "USER-DEFINED":
                typ = udt
            elif data_type == "character varying":
                typ = "text"
            elif data_type == "timestamp with time zone":
                typ = "timestamptz"
            elif data_type == "timestamp without time zone":
                typ = "timestamp"
            elif data_type == "double precision":
                typ = "double precision"
            elif data_type == "integer":
                typ = "integer"
            elif data_type == "bigint":
                typ = "bigint"
            elif data_type == "boolean":
                typ = "boolean"
            elif data_type == "date":
                typ = "date"
            elif data_type == "numeric":
                typ = "numeric"
            else:
                typ = data_type
            # Jangan copy default sequence; restore checksum tidak butuh autoincrement.
            defs.append(f'"{name}" {typ}')
        con.execute(f"CREATE TABLE {schema}.{table} ({','.join(defs)})")


def main(keep: int = 3) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    (OUT / "offline").mkdir(parents=True, exist_ok=True)
    ts = now_ts()
    backup_path = OUT / f"kapuas_{ts}.json.gz"
    restore_schema = f"kapuas_restore_{ts.lower()}"

    # prepare_threshold=None wajib untuk Supabase transaction pooler (port 6543):
    # named prepared statement tidak bertahan antar transaksi.
    con = psycopg.connect(database_url(), connect_timeout=15, autocommit=True,
                          prepare_threshold=None)
    con.execute("SET timezone = 'UTC'")
    source: dict[str, list[dict[str, Any]]] = {}
    for table in TABLES:
        source[table] = dump_table(con, SOURCE_SCHEMA, table)

    payload = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_schema": SOURCE_SCHEMA,
        "format": "postgis-ewkb-json-v1",
        "tables": source,
    }
    with gzip.open(backup_path, "wt", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
    # Salinan offline kedua (disk lokal terpisah/folder offline; replikasi off-site
    # tetap perlu proses organisasi).
    offline_copy = OUT / "offline" / backup_path.name
    shutil.copy2(backup_path, offline_copy)

    # Uji restore di schema TERPISAH, source tidak diubah.
    con.execute(f"DROP SCHEMA IF EXISTS {restore_schema} CASCADE")
    create_restore_schema(con, restore_schema)
    for table in TABLES:
        restore_table(con, restore_schema, table, source[table])
    con.execute("SELECT 1")

    checks = []
    ok_all = True
    for table in TABLES:
        restored = dump_table(con, restore_schema, table)
        src_sum = checksum(source[table])
        res_sum = checksum(restored)
        ok = (len(source[table]) == len(restored)) and (src_sum == res_sum)
        ok_all = ok_all and ok
        checks.append(
            {
                "table": table,
                "source_rows": len(source[table]),
                "restored_rows": len(restored),
                "source_checksum": src_sum,
                "restored_checksum": res_sum,
                "ok": ok,
            }
        )

    con.execute(f"DROP SCHEMA IF EXISTS {restore_schema} CASCADE")
    con.close()

    log_path = LOGS / f"restore_test_supabase_{ts}.md"
    lines = [
        "# Uji restore backup Supabase PostGIS",
        "",
        f"- Waktu UTC: {payload['created_at_utc']}",
        f"- Backup: `{backup_path.relative_to(ROOT)}`",
        f"- Salinan folder offline: `{offline_copy.relative_to(ROOT)}`",
        f"- Source schema: `{SOURCE_SCHEMA}`",
        f"- Restore schema test: `{restore_schema}` (sudah di-drop setelah checksum)",
        f"- Hasil: **{'LULUS' if ok_all else 'GAGAL'}**",
        "",
        "| Tabel | Baris source | Baris restore | Checksum source | Checksum restore | OK |",
        "|---|---:|---:|---|---|---|",
    ]
    for c in checks:
        lines.append(
            f"| `{c['table']}` | {c['source_rows']} | {c['restored_rows']} | "
            f"`{c['source_checksum'][:12]}` | `{c['restored_checksum'][:12]}` | {c['ok']} |"
        )
    lines += [
        "",
        "Catatan: salinan kedua folder `backups/offline` bukan off-site; organisasi perlu salinan offline/off-site terpisah.",
    ]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Simpan N backup terakhir per tipe; tidak menghapus backup offline manual teammate.
    archives = sorted(OUT.glob("kapuas_*.json.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in archives[max(1, keep):]:
        try:
            old.unlink()
        except OSError:
            pass

    print(json.dumps({"backup": str(backup_path), "log": str(log_path), "ok": ok_all, "checks": checks}, indent=2))
    return 0 if ok_all else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", type=int, default=3)
    args = ap.parse_args()
    raise SystemExit(main(args.keep))
