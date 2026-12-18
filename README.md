# Oracle NL Chat (prototype)

A web chat that answers natural-language questions about an Oracle 19c database.
The model can only reach the data through three tools (`list_tables`, `describe_table`,
`run_readonly_query`), and every query passes a SQL guard before it runs.

> Prototype. Not reviewed for production use. Read the "Limitations" section first.

## Quick start (no Oracle needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python demo/seed_demo_db.py          # creates demo/demo.sqlite
export ANTHROPIC_API_KEY=...         # optional: enables natural-language questions
uvicorn app.main:create_app --factory --reload
```

Open http://127.0.0.1:8000.

- **Ask a question** uses the LLM (needs `ANTHROPIC_API_KEY`).
- **Run SQL directly** runs SQL you type, through the same guard. Works without a key.

Run the tests with `pytest`.

## Connecting to Oracle 19c

1. Create a dedicated read-only account. Give it `SELECT` only on a view schema you control, for example `CHAT_VIEWS`. Do not use the application owner.
2. Add `COMMENT ON TABLE` and `COMMENT ON COLUMN` for the views. The model reads these comments.
3. Set the environment (see `.env.example`):

   ```bash
   export DB_BACKEND=oracle
   export ORACLE_USER=chat_readonly
   export ORACLE_PASSWORD=...
   export ORACLE_DSN=dbhost.example.com:1521/ORCLPDB1
   export ORACLE_OWNER=CHAT_VIEWS
   export ALLOWED_TABLES=CUSTOMERS,ORDERS,PRODUCTS
   ```

`python-oracledb` runs in thin mode, so no Oracle Instant Client is needed.

## How it works

```
browser ── /api/chat ──> Agent (LLM tool loop) ──> list_tables / describe_table / run_readonly_query
                                                          │
browser ── /api/sql ───> validate_select ─────────────────┤
                                                          ▼
                                     Database (Oracle read-only txn, or SQLite demo)
```

- `app/sql_guard.py`: parses SQL with the Oracle dialect (sqlglot). It allows one `SELECT`, only from allowed names. It rejects DML/DDL, `FOR UPDATE`, schema-qualified names, and `DBMS_*`/`UTL_*` calls. A text scan backs up the parse, because the parser sometimes drops package names.
- `app/db.py`: reads metadata from `ALL_TAB_COLUMNS` / `ALL_COL_COMMENTS`, runs each query in a `SET TRANSACTION READ ONLY` transaction, enforces a call timeout, and caps rows (`MAX_ROWS`, default 200).
- `app/agent.py`: the tool-calling loop. SQL errors go back to the model so it can fix the query, up to `MAX_TOOL_STEPS`.
- `static/`: vanilla JS chat UI. The schema sidebar shows the allowed views and their comments. Result values are rendered with `textContent`, not HTML.

## Limitations

- **Accuracy is not measured.** The prototype has no evaluation set yet. Add 50 to 100 questions with expected results and run them whenever the model, prompt, or schema changes.
- **Ambiguous metrics** (for example "revenue") are not resolved by the code. Add a glossary to the system prompt, or add verified example queries.
- **Chat history is text only.** Follow-up questions do not see earlier result rows, so the model may re-query.
- **The demo schema is simplified** and has no column comments.
- **Data leaves your network** when questions are sent to the Anthropic API. Schema, sample results, and questions are included. Check this against your data policy before using real data.
- **No authentication.** Put the app behind your SSO or VPN before sharing it.
- **Oracle path is untested here** because no Oracle instance was available when this was built. Test it against a non-production database first.

## Next steps

- Build an evaluation set and a CI check.
- Add authentication and per-user audit logging of every query.
- Wrap the same tool functions as an MCP server if other clients need them.
