from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Agent
from .config import Settings
from .db import QueryError, create_database
from .sql_guard import GuardError, validate_select

log = logging.getLogger("oracle_nl_chat")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)


class SqlRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=4000)


def create_app(settings: Settings | None = None, db=None, agent=None) -> FastAPI:
    settings = settings or Settings.from_env()
    db = db or create_database(settings)
    if agent is None and settings.anthropic_api_key:
        agent = Agent(db, settings)

    app = FastAPI(title="Oracle NL Chat (prototype)")

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "backend": settings.db_backend,
            "llm_enabled": agent is not None,
            "model": settings.anthropic_model if agent is not None else None,
        }

    @app.get("/api/schema")
    def schema():
        try:
            tables = db.list_tables()
            for table in tables:
                table["columns"] = db.describe_table(table["name"])
        except QueryError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"tables": tables}

    @app.post("/api/sql")
    def run_sql(req: SqlRequest):
        """Run SQL typed by the user directly. Same guard as the chat path."""
        try:
            safe_sql = validate_select(req.sql, settings.allowed_tables)
            return db.run_query(safe_sql, settings.max_rows)
        except (GuardError, QueryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/chat")
    def chat(req: ChatRequest):
        if agent is None:
            raise HTTPException(
                status_code=503,
                detail="Natural-language questions are disabled. Set ANTHROPIC_API_KEY to enable them.",
            )
        if req.messages[-1].role != "user":
            raise HTTPException(status_code=400, detail="The last message must be from the user.")
        try:
            return agent.answer([m.model_dump() for m in req.messages])
        except Exception as exc:  # prototype: surface any LLM/API failure to the UI
            log.exception("chat request failed")
            raise HTTPException(
                status_code=502, detail=f"LLM request failed: {type(exc).__name__}"
            ) from exc

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
