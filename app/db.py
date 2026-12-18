"""Database access for the chat. Two backends share one interface:

- OracleDatabase: python-oracledb in thin mode (works with Oracle 19c, no client install).
- SQLiteDatabase: bundled demo data, so the prototype runs without Oracle.

Both backends: connect read-only, enforce a timeout, and cap the number of rows.
"""

from __future__ import annotations

import sqlite3
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot.errors import SqlglotError

from .config import Settings


class QueryError(Exception):
    """The database rejected or failed the query. The message is safe to show."""


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if hasattr(value, "read"):  # Oracle LOB
        return _jsonable(value.read())
    return str(value)


def _result(columns: list[str], fetched: list, max_rows: int) -> dict[str, Any]:
    truncated = len(fetched) > max_rows
    rows = [[_jsonable(v) for v in row] for row in fetched[:max_rows]]
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
    }


class OracleDatabase:
    """Reads metadata from the data dictionary and runs queries in a read-only transaction."""

    def __init__(self, settings: Settings):
        import oracledb

        if not (settings.oracle_user and settings.oracle_password and settings.oracle_dsn):
            raise ValueError(
                "Set ORACLE_USER, ORACLE_PASSWORD and ORACLE_DSN to use the oracle backend."
            )
        self._oracledb = oracledb
        self._settings = settings
        self._owner = (settings.oracle_owner or settings.oracle_user).upper()
        self._tables = tuple(settings.allowed_tables)

    def _connect(self):
        conn = self._oracledb.connect(
            user=self._settings.oracle_user,
            password=self._settings.oracle_password,
            dsn=self._settings.oracle_dsn,
        )
        conn.call_timeout = self._settings.query_timeout_s * 1000  # milliseconds
        return conn

    def _fetch(self, sql: str, binds: dict[str, Any]) -> list:
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(sql, binds)
            return cur.fetchall()
        except self._oracledb.Error as exc:
            raise QueryError(str(exc)) from exc
        finally:
            conn.close()

    def _in_binds(self) -> tuple[dict[str, str], str]:
        binds = {f"t{i}": name for i, name in enumerate(self._tables)}
        placeholders = ", ".join(f":{key}" for key in binds)
        return binds, placeholders

    def list_tables(self) -> list[dict[str, Any]]:
        binds, placeholders = self._in_binds()
        rows = self._fetch(
            f"""SELECT table_name, comments FROM all_tab_comments
                WHERE owner = :owner AND table_name IN ({placeholders})
                ORDER BY table_name""",
            {**binds, "owner": self._owner},
        )
        return [{"name": r[0], "comment": r[1]} for r in rows]

    def describe_table(self, table: str) -> list[dict[str, Any]]:
        name = table.strip().upper()
        if name not in self._tables:
            raise QueryError(f"Table or view not allowed: {name}")
        rows = self._fetch(
            """SELECT c.column_name, c.data_type, c.nullable, cc.comments
               FROM all_tab_columns c
               LEFT JOIN all_col_comments cc
                 ON cc.owner = c.owner AND cc.table_name = c.table_name
                AND cc.column_name = c.column_name
               WHERE c.owner = :owner AND c.table_name = :tname
               ORDER BY c.column_id""",
            {"owner": self._owner, "tname": name},
        )
        return [
            {"column_name": r[0], "data_type": r[1], "nullable": r[2], "comments": r[3]}
            for r in rows
        ]

    def run_query(self, sql: str, max_rows: int) -> dict[str, Any]:
        # Fetch one extra row to know whether the result was truncated.
        wrapped = f"SELECT * FROM ({sql}) FETCH FIRST {max_rows + 1} ROWS ONLY"
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(wrapped)
            columns = [d[0] for d in cur.description]
            fetched = cur.fetchmany(max_rows + 1)
        except self._oracledb.Error as exc:
            raise QueryError(str(exc)) from exc
        finally:
            conn.close()
        return _result(columns, fetched, max_rows)


class SQLiteDatabase:
    """Demo backend. Accepts Oracle-dialect SQL and transpiles it to SQLite."""

    def __init__(self, settings: Settings):
        self._path = Path(settings.sqlite_path)
        if not self._path.exists():
            raise FileNotFoundError(
                f"SQLite demo database not found at {self._path}. "
                "Run: python demo/seed_demo_db.py"
            )
        self._tables = {t.upper() for t in settings.allowed_tables}
        self._timeout_s = settings.query_timeout_s

    def _connect(self) -> sqlite3.Connection:
        uri = f"file:{self._path.resolve().as_posix()}?mode=ro"
        return sqlite3.connect(uri, uri=True)

    def list_tables(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name"
            ).fetchall()
        finally:
            conn.close()
        return [{"name": n, "comment": None} for (n,) in rows if n.upper() in self._tables]

    def describe_table(self, table: str) -> list[dict[str, Any]]:
        name = table.strip().upper()
        if name not in self._tables:
            raise QueryError(f"Table or view not allowed: {name}")
        conn = self._connect()
        try:
            rows = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        finally:
            conn.close()
        if not rows:
            raise QueryError(f"Table or view not found: {name}")
        return [
            {
                "column_name": r[1],
                "data_type": r[2],
                "nullable": "N" if r[3] else "Y",
                "comments": None,
            }
            for r in rows
        ]

    def run_query(self, sql: str, max_rows: int) -> dict[str, Any]:
        try:
            sqlite_sql = sqlglot.transpile(sql, read="oracle", write="sqlite")[0]
        except SqlglotError as exc:
            raise QueryError(f"Could not translate SQL: {exc}") from exc

        wrapped = f"SELECT * FROM ({sqlite_sql}) LIMIT {max_rows + 1}"
        conn = self._connect()
        deadline = time.monotonic() + self._timeout_s
        # Returning non-zero from the handler interrupts the running query.
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        try:
            cur = conn.execute(wrapped)
            columns = [d[0] for d in cur.description]
            fetched = cur.fetchmany(max_rows + 1)
        except sqlite3.Error as exc:
            raise QueryError(str(exc)) from exc
        finally:
            conn.close()
        return _result(columns, fetched, max_rows)


def create_database(settings: Settings) -> OracleDatabase | SQLiteDatabase:
    if settings.db_backend == "oracle":
        return OracleDatabase(settings)
    if settings.db_backend == "sqlite":
        return SQLiteDatabase(settings)
    raise ValueError(f"Unknown DB_BACKEND: {settings.db_backend!r} (use 'oracle' or 'sqlite')")
