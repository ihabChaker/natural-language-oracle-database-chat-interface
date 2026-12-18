"""LLM tool-calling loop. The model can only reach the database through three tools.

Every SQL statement passes through validate_select before it runs, and tool
errors are returned to the model so it can correct its query.
"""

from __future__ import annotations

import json
from typing import Any

from .config import Settings
from .db import QueryError
from .sql_guard import GuardError, validate_select

# How many result rows the model sees. The UI gets up to settings.max_rows.
MODEL_ROWS = 50

SYSTEM_PROMPT = """You answer questions about business data stored in an Oracle 19c database.

Rules:
- Call list_tables and describe_table before writing SQL, unless the columns are already clear from this conversation.
- Only use the tables and columns you were shown. Never guess column names.
- Write Oracle 19c SQL. Use FETCH FIRST n ROWS ONLY for row limits, not LIMIT. Use TO_DATE, TRUNC and NVL where needed.
- Use a single SELECT statement. Do not use schema-qualified names.
- If a query fails, read the error, fix the SQL and try again. Make at most three attempts.
- If the question is ambiguous (for example which date or which definition of a metric), ask one short clarifying question instead of guessing.
- Base every number in your answer on query results. If a result is empty or truncated, say so.
- In your final answer, state the assumptions you made in one or two sentences. Keep it short."""

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_tables",
        "description": "List the tables and views you may query, with their descriptions.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_table",
        "description": "Return the columns of one allowed table or view (name, type, nullable, comment).",
        "input_schema": {
            "type": "object",
            "properties": {
                "table": {"type": "string", "description": "Table or view name, e.g. ORDERS"}
            },
            "required": ["table"],
        },
    },
    {
        "name": "run_readonly_query",
        "description": (
            "Run one Oracle SELECT statement and return its rows. "
            "Results are capped, so use aggregates for totals."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "A single Oracle SELECT statement"}
            },
            "required": ["sql"],
        },
    },
]


def _block_to_param(block: Any) -> dict[str, Any]:
    if block.type == "text":
        return {"type": "text", "text": block.text}
    return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}


class Agent:
    def __init__(self, db: Any, settings: Settings, client: Any = None):
        self.db = db
        self.settings = settings
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self.client = client

    def answer(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        """Run the loop. Returns {"answer": str, "queries": [...]} for the UI."""
        queries: list[dict[str, Any]] = []
        convo: list[dict[str, Any]] = [{"role": m["role"], "content": m["content"]} for m in messages]

        for _ in range(self.settings.max_tool_steps + 1):
            response = self.client.messages.create(
                model=self.settings.anthropic_model,
                max_tokens=1500,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=convo,
            )
            blocks = [b for b in response.content if b.type in ("text", "tool_use")]
            convo.append({"role": "assistant", "content": [_block_to_param(b) for b in blocks]})

            if response.stop_reason != "tool_use":
                text = "".join(b.text for b in blocks if b.type == "text").strip()
                return {"answer": text or "(no answer)", "queries": queries}

            results = []
            for block in blocks:
                if block.type != "tool_use":
                    continue
                output, is_error = self._run_tool(block.name, block.input, queries)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(output, default=str),
                        "is_error": is_error,
                    }
                )
            convo.append({"role": "user", "content": results})

        return {
            "answer": "I could not reach an answer within the step limit. Try a narrower question.",
            "queries": queries,
        }

    def _run_tool(
        self, name: str, args: dict[str, Any], queries: list[dict[str, Any]]
    ) -> tuple[Any, bool]:
        """Returns (output for the model, is_error)."""
        try:
            if name == "list_tables":
                return self.db.list_tables(), False

            if name == "describe_table":
                return self.db.describe_table(str(args["table"])), False

            if name == "run_readonly_query":
                sql = str(args["sql"])
                try:
                    safe_sql = validate_select(sql, self.settings.allowed_tables)
                    result = self.db.run_query(safe_sql, self.settings.max_rows)
                except (GuardError, QueryError) as exc:
                    queries.append({"sql": sql, "error": str(exc)})
                    return {"error": str(exc)}, True

                queries.append({"sql": sql, **result})
                view = {
                    "columns": result["columns"],
                    "row_count": result["row_count"],
                    "truncated": result["truncated"],
                    "rows": result["rows"][:MODEL_ROWS],
                }
                return view, False

            return {"error": f"Unknown tool: {name}"}, True
        except (KeyError, QueryError, ValueError) as exc:
            return {"error": str(exc)}, True
