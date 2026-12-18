from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # "oracle" connects to Oracle 19c; "sqlite" uses the bundled demo database.
    db_backend: str = "sqlite"
    sqlite_path: str = "demo/demo.sqlite"

    oracle_user: str = ""
    oracle_password: str = ""
    oracle_dsn: str = ""  # e.g. "dbhost.example.com:1521/ORCLPDB1"
    oracle_owner: str = ""  # schema that owns the allowed views; defaults to oracle_user

    # The only tables/views the chat may read. Use a dedicated view layer.
    allowed_tables: tuple[str, ...] = ("CUSTOMERS", "ORDERS", "PRODUCTS")

    max_rows: int = 200
    query_timeout_s: int = 30

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    max_tool_steps: int = 6

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        tables = tuple(
            t.strip().upper()
            for t in env.get("ALLOWED_TABLES", "CUSTOMERS,ORDERS,PRODUCTS").split(",")
            if t.strip()
        )
        return cls(
            db_backend=env.get("DB_BACKEND", "sqlite").lower(),
            sqlite_path=env.get("SQLITE_PATH", "demo/demo.sqlite"),
            oracle_user=env.get("ORACLE_USER", ""),
            oracle_password=env.get("ORACLE_PASSWORD", ""),
            oracle_dsn=env.get("ORACLE_DSN", ""),
            oracle_owner=env.get("ORACLE_OWNER", ""),
            allowed_tables=tables,
            max_rows=int(env.get("MAX_ROWS", "200")),
            query_timeout_s=int(env.get("QUERY_TIMEOUT_S", "30")),
            anthropic_api_key=env.get("ANTHROPIC_API_KEY", ""),
            anthropic_model=env.get("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
            max_tool_steps=int(env.get("MAX_TOOL_STEPS", "6")),
        )
