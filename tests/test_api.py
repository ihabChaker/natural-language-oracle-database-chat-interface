from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agent import Agent
from app.config import Settings
from app.main import create_app
from demo.seed_demo_db import create_demo_db


@pytest.fixture
def settings(tmp_path):
    path = create_demo_db(tmp_path / "demo.sqlite")
    return Settings(db_backend="sqlite", sqlite_path=str(path), anthropic_api_key="")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings=settings)) as c:
        yield c


def test_health_reports_llm_disabled_without_key(client):
    body = client.get("/api/health").json()
    assert body["backend"] == "sqlite"
    assert body["llm_enabled"] is False


def test_schema_lists_only_allowed_tables(client):
    tables = client.get("/api/schema").json()["tables"]
    assert {t["name"] for t in tables} == {"CUSTOMERS", "ORDERS", "PRODUCTS"}
    customers = next(t for t in tables if t["name"] == "CUSTOMERS")
    assert "NAME" in {c["column_name"] for c in customers["columns"]}


def test_direct_sql_runs(client):
    body = client.post("/api/sql", json={"sql": "SELECT COUNT(*) AS N FROM CUSTOMERS"}).json()
    assert body["columns"] == ["N"]
    assert body["rows"] == [[50]]
    assert body["truncated"] is False


def test_oracle_fetch_first_is_translated(client):
    body = client.post(
        "/api/sql", json={"sql": "SELECT NAME FROM CUSTOMERS ORDER BY ID FETCH FIRST 3 ROWS ONLY"}
    ).json()
    assert len(body["rows"]) == 3


def test_results_are_capped_and_flagged(client, settings):
    body = client.post("/api/sql", json={"sql": "SELECT * FROM ORDERS"}).json()
    assert body["row_count"] == settings.max_rows
    assert body["truncated"] is True


@pytest.mark.parametrize(
    "sql",
    ["DELETE FROM ORDERS", "SELECT * FROM SECRET_SALARIES", "SELECT * FROM NOT_A_TABLE"],
)
def test_unsafe_direct_sql_is_rejected(client, sql):
    response = client.post("/api/sql", json={"sql": sql})
    assert response.status_code == 400


def test_chat_returns_503_without_llm(client):
    response = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert response.status_code == 503


class ScriptedMessages:
    """Replays a fixed list of model responses."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        # Snapshot the message list: the agent keeps appending to it after the call.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self._responses.pop(0)


def _tool_use(name, args, call_id="t1"):
    return SimpleNamespace(
        stop_reason="tool_use",
        content=[SimpleNamespace(type="tool_use", id=call_id, name=name, input=args)],
    )


def _text(text):
    return SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)]
    )


def test_chat_loop_runs_query_and_returns_answer(settings):
    from app.db import SQLiteDatabase

    db = SQLiteDatabase(settings)
    fake = SimpleNamespace(
        messages=ScriptedMessages(
            [
                _tool_use("run_readonly_query", {"sql": "SELECT COUNT(*) FROM CUSTOMERS"}),
                _text("There are 50 customers."),
            ]
        )
    )
    agent = Agent(db, settings, client=fake)
    client = TestClient(create_app(settings=settings, db=db, agent=agent))

    body = client.post(
        "/api/chat", json={"messages": [{"role": "user", "content": "How many customers?"}]}
    ).json()

    assert body["answer"] == "There are 50 customers."
    assert body["queries"][0]["rows"] == [[50]]


def test_chat_loop_passes_sql_errors_back_to_model(settings):
    from app.db import SQLiteDatabase

    db = SQLiteDatabase(settings)
    scripted = ScriptedMessages(
        [
            _tool_use("run_readonly_query", {"sql": "DELETE FROM ORDERS"}, "t1"),
            _text("I can only run SELECT queries."),
        ]
    )
    agent = Agent(db, settings, client=SimpleNamespace(messages=scripted))

    result = agent.answer([{"role": "user", "content": "delete all orders"}])

    assert result["queries"][0]["error"].startswith("Only SELECT")
    tool_result = scripted.calls[1]["messages"][-1]["content"][0]
    assert tool_result["is_error"] is True
