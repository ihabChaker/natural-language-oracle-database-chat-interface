const messagesEl = document.getElementById("messages");
const form = document.getElementById("composer");
const input = document.getElementById("input");
const sendBtn = document.getElementById("send");
const statusEl = document.getElementById("status");
const schemaEl = document.getElementById("schema");

// Conversation sent to the server in chat mode. Only text is kept, not result rows.
const history = [];

// Build DOM nodes with textContent only, so database values are never rendered as HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    node.append(child instanceof Node ? child : document.createTextNode(String(child ?? "")));
  }
  return node;
}

function renderTable(columns, rows) {
  const thead = el("thead", {}, el("tr", {}, ...columns.map((c) => el("th", {}, c))));
  const tbody = el(
    "tbody",
    {},
    ...rows.map((row) =>
      el("tr", {}, ...row.map((v) => el("td", {}, v === null ? "NULL" : v)))
    )
  );
  return el("div", { class: "table-wrap" }, el("table", {}, thead, tbody));
}

function renderQueries(queries = []) {
  return queries.map((q) => {
    const summary = q.error
      ? "Query failed"
      : `Query: ${q.row_count} row(s)${q.truncated ? " (truncated)" : ""}`;
    const box = el("details", { class: "query" }, el("summary", {}, summary), el("pre", {}, q.sql));
    if (q.error) box.append(el("div", { class: "error" }, q.error));
    else box.append(renderTable(q.columns, q.rows));
    return box;
  });
}

function addMessage(role, text) {
  const wrap = el("div", { class: `msg ${role}` }, el("div", { class: "bubble" }, text));
  messagesEl.append(wrap);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return wrap;
}

function setBubble(wrap, text, isError = false) {
  const bubble = wrap.querySelector(".bubble");
  bubble.textContent = text;
  wrap.classList.toggle("error-msg", isError);
}

async function post(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail ?? res.status);
    throw new Error(detail);
  }
  return data;
}

async function handleSubmit(event) {
  event.preventDefault();
  const text = input.value.trim();
  if (!text) return;

  const mode = form.querySelector("input[name=mode]:checked").value;
  input.value = "";
  sendBtn.disabled = true;
  addMessage("user", mode === "sql" ? `SQL:\n${text}` : text);
  const pending = addMessage("assistant", mode === "sql" ? "Running…" : "Thinking…");

  try {
    if (mode === "sql") {
      const result = await post("/api/sql", { sql: text });
      setBubble(pending, `${result.row_count} row(s)${result.truncated ? " (truncated)" : ""}.`);
      for (const node of renderQueries([{ sql: text, ...result }])) pending.append(node);
    } else {
      history.push({ role: "user", content: text });
      const messages = history.slice(-20);
      while (messages.length && messages[0].role !== "user") messages.shift();
      const result = await post("/api/chat", { messages });
      history.push({ role: "assistant", content: result.answer });
      setBubble(pending, result.answer);
      for (const node of renderQueries(result.queries)) pending.append(node);
    }
  } catch (err) {
    setBubble(pending, `Error: ${err.message}`, true);
    if (mode === "chat") history.pop(); // drop the unanswered question
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
}

form.addEventListener("submit", handleSubmit);
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    statusEl.textContent = `Backend: ${data.backend}` + (data.llm_enabled ? ` · model: ${data.model}` : " · LLM off");
    if (!data.llm_enabled) {
      form.querySelector("input[value=sql]").checked = true;
      form.querySelector("input[value=chat]").disabled = true;
      addMessage("assistant", "Natural-language questions are off because ANTHROPIC_API_KEY is not set. You can still run SQL directly.");
    }
  } catch {
    statusEl.textContent = "Server unreachable";
  }
}

async function loadSchema() {
  try {
    const res = await fetch("/api/schema");
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.status);
    schemaEl.replaceChildren(
      ...data.tables.map((t) =>
        el(
          "details",
          { class: "table-info" },
          el("summary", {}, t.name),
          t.comment ? el("div", { class: "comment" }, t.comment) : "",
          el(
            "ul",
            {},
            ...t.columns.map((c) =>
              el(
                "li",
                {},
                el("code", {}, c.column_name),
                ` ${c.data_type}`,
                c.comments ? el("div", { class: "comment" }, c.comments) : ""
              )
            )
          )
        )
      )
    );
  } catch (err) {
    schemaEl.textContent = `Could not load schema: ${err.message}`;
  }
}

loadHealth();
loadSchema();
