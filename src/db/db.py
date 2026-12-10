"""Akses database runtime: Supabase PostgreSQL + PostGIS.

Semua komponen memakai helper ini. Placeholder lama `?` di query SQLite/DuckDB
diterjemahkan ke `%s` psycopg. Tabel runtime Kami berada di schema `kapuas`;
tabel public milik tim lain tidak disentuh.
"""
from __future__ import annotations

import math
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
import psycopg
from psycopg_pool import ConnectionPool

from config import settings as S

_WRITE_LOCK = threading.Lock()
_POOL_LOCK = threading.Lock()
_POOL: ConnectionPool | None = None
_SCHEMA = (Path(__file__).parent / "schema_supabase.sql").read_text(encoding="utf-8")
_FUNCTIONS = (Path(__file__).parent / "functions_supabase.sql").read_text(encoding="utf-8")

SCHEMA_NAME = os.getenv("KAPUAS_SCHEMA", "kapuas")
_SAFE_SCHEMA = re.sub(r"[^a-zA-Z0-9_]", "", SCHEMA_NAME) or "kapuas"


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL belum diisi. Isi connection string Supabase PostgreSQL "
            "lewat environment variable DATABASE_URL (jangan commit kredensial)."
        )
    return url


def _split_statements(sql: str) -> Iterable[str]:
    buf = []
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        buf.append(line)
    for stmt in "\n".join(buf).split(";"):
        if stmt.strip():
            yield stmt.strip()


def convert_placeholders(sql: str) -> str:
    """Ubah `?` placeholder menjadi `%s`, jangan ubah tanda tanya di string/komentar."""
    out: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        # psycopg menafsirkan `%`; literal LIKE `%` harus jadi `%%`.
        if ch == "%" and not in_line_comment and not in_block_comment:
            if nxt == "%":
                out.append("%%")
                i += 2
                continue
            if nxt in ("s", "b", "t"):
                out.append("%")
                out.append(nxt)
                i += 2
                continue
            out.append("%%")
            i += 1
            continue
        if in_line_comment:
            out.append(ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            out.append(ch)
            if ch == "*" and nxt == "/":
                out.append(nxt)
                i += 2
                in_block_comment = False
            else:
                i += 1
            continue
        if in_single:
            out.append(ch)
            if ch == "'":
                if nxt == "'":
                    out.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            out.append(ch)
            if ch == '"':
                if nxt == '"':
                    out.append(nxt)
                    i += 2
                    continue
                in_double = False
            i += 1
            continue
        if ch == "-" and nxt == "-":
            out.append(ch)
            out.append(nxt)
            i += 2
            in_line_comment = True
            continue
        if ch == "/" and nxt == "*":
            out.append(ch)
            out.append(nxt)
            i += 2
            in_block_comment = True
            continue
        if ch == "'":
            out.append(ch)
            in_single = True
            i += 1
            continue
        if ch == '"':
            out.append(ch)
            in_double = True
            i += 1
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _clean_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    try:
        if v is pd.NA or v is pd.NaT:
            return None
    except Exception:  # noqa: BLE001
        pass
    return v


def _clean_params(params: list | None) -> list:
    return [_clean_value(v) for v in (params or [])]


class PGResult:
    def __init__(self, cursor: psycopg.Cursor):
        self.cursor = cursor
        self.columns = [d.name for d in (cursor.description or [])]

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()

    def fetchdf(self):
        rows = self.cursor.fetchall()
        return pd.DataFrame(rows, columns=self.columns)

    @property
    def rowcount(self) -> int:
        return int(self.cursor.rowcount or 0)


class PGConnection:
    """Wrapper tipis supaya kode current `.execute(?,...).fetch...` tetap jalan."""

    def __init__(self, con: psycopg.Connection, pool: ConnectionPool | None = None):
        self.con = con
        self.pool = pool
        self.closed = False

    def execute(self, sql: str, params: list | None = None) -> PGResult:
        cur = self.con.cursor()
        cur.execute(convert_placeholders(sql), _clean_params(params))
        return PGResult(cur)

    def executemany(self, sql: str, rows: list[list] | list[tuple]) -> None:
        cur = self.con.cursor()
        cur.executemany(convert_placeholders(sql), [_clean_params(list(r)) for r in rows])
        cur.close()

    def commit(self) -> None:
        self.con.commit()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.pool is not None:
            try:
                self.con.execute("RESET default_transaction_read_only")
            except Exception:  # noqa: BLE001
                pass
            self.pool.putconn(self.con)
        else:
            self.con.close()


def _pool() -> ConnectionPool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            max_size = max(1, int(os.getenv("PGPOOL_MAX", "5")))
            min_size = max(0, min(int(os.getenv("PGPOOL_MIN", "1")), max_size))
            _POOL = ConnectionPool(
                conninfo=database_url(),
                min_size=min_size,
                max_size=max_size,
                timeout=30,
                kwargs={
                    "connect_timeout": 15,
                    "autocommit": True,
                    "application_name": "sigap-kapuas",
                    "prepare_threshold": None,  # aman untuk Supabase transaction pooler
                },
                open=True,
            )
        return _POOL


def connect(read_only: bool = False, db_file: Path | None = None) -> PGConnection:
    """Checkout koneksi persisten dari pool; `db_file` kompatibilitas lama."""
    pool = _pool()
    con = pool.getconn(timeout=30)
    con.execute("SET timezone = 'UTC'")
    con.execute(f"SET search_path TO {_SAFE_SCHEMA}, public")
    if read_only:
        con.execute("SET default_transaction_read_only = on")
    else:
        con.execute("SET default_transaction_read_only = off")
    return PGConnection(con, pool=pool)


def close_pool() -> None:
    global _POOL
    with _POOL_LOCK:
        pool = _POOL
        _POOL = None
    if pool is not None:
        pool.close()


def init_db(db_file: Path | None = None) -> None:
    S.DATA_PROCESSED.mkdir(parents=True, exist_ok=True)
    with _WRITE_LOCK:
        raw = psycopg.connect(database_url(), connect_timeout=15, autocommit=True)
        raw.execute("SET timezone = 'UTC'")
        raw.execute(_SCHEMA)
        raw.execute(f"SET search_path TO {_SAFE_SCHEMA}, public")
        raw.execute(_FUNCTIONS)
        raw.close()


@contextmanager
def reader():
    con = connect()
    try:
        yield con
    finally:
        con.close()


def query_df(sql: str, params: list | None = None, db_file: Path | None = None) -> pd.DataFrame:
    con = connect()
    try:
        result = con.execute(sql, params or [])
        return result.fetchdf()
    finally:
        con.close()


def query_one(sql: str, params: list | None = None, db_file: Path | None = None):
    con = connect()
    try:
        return con.execute(sql, params or []).fetchone()
    finally:
        con.close()


def execute(sql: str, params: list | None = None, db_file: Path | None = None) -> None:
    with _WRITE_LOCK:
        con = connect()
        try:
            con.execute(sql, params or [])
        finally:
            con.close()


def executemany(sql: str, rows: list[list], db_file: Path | None = None) -> None:
    if not rows:
        return
    with _WRITE_LOCK:
        con = connect()
        try:
            con.executemany(sql, rows)
        finally:
            con.close()


def insert_ignore(table: str, columns: list[str], rows: list[list],
                  key: str = "msg_id", db_file: Path | None = None) -> int:
    """Idempoten INSERT ON CONFLICT DO NOTHING; return jumlah baris baru."""
    if not rows:
        return 0
    # table/column hanya identifier internal, tidak dari user request.
    safe_table = re.sub(r"[^a-zA-Z0-9_.]", "", table)
    safe_cols = [re.sub(r"[^a-zA-Z0-9_]", "", c) for c in columns]
    safe_key = re.sub(r"[^a-zA-Z0-9_]", "", key)
    placeholders = ",".join(["?"] * len(columns))
    sql = (
        f"INSERT INTO {safe_table} ({','.join(safe_cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT ({safe_key}) DO NOTHING"
    )
    converted = convert_placeholders(sql)
    inserted = 0
    with _WRITE_LOCK:
        con = connect()
        try:
            cur = con.con.cursor()
            for row in rows:
                cur.execute(converted, _clean_params(list(row)))
                inserted += max(0, int(cur.rowcount or 0))
            cur.close()
        finally:
            con.close()
    return inserted


def scalar(sql: str, params: list | None = None, db_file: Path | None = None) -> Any:
    row = query_one(sql, params, db_file)
    return row[0] if row else None
