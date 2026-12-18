"""Validation for model-generated and user-typed SQL.

Every query passes through `validate_select` before it reaches the database.
The check parses the SQL with the Oracle dialect and works on the syntax tree,
so it does not rely on keyword matching in the raw text.

This is one layer of defence. The database account must also be read-only and
limited to the allowed views (see README).
"""

from __future__ import annotations

from collections.abc import Iterable

import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

MAX_SQL_CHARS = 4000

# Oracle packages and functions that can reach the network, the file system,
# or other sessions. Matched against identifiers used in the query.
BLOCKED_NAME_PREFIXES = ("DBMS_", "UTL_", "HTTPURITYPE", "XMLTYPE")
BLOCKED_NAMES = {"SYS"}

# Second layer: some package calls (e.g. DBMS_RANDOM.VALUE) are normalized by the
# parser and lose their package name, so also scan the raw text, ignoring string literals.
_STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")
_BLOCKED_TEXT = re.compile(r"\b(?:DBMS_|UTL_|HTTPURITYPE|XMLTYPE|SYS\s*\.)", re.IGNORECASE)

ALLOWED_ROOTS = tuple(
    getattr(exp, name)
    for name in ("Select", "Union", "Intersect", "Except")
    if hasattr(exp, name)
)

FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in (
        "Insert",
        "Update",
        "Delete",
        "Merge",
        "Create",
        "Drop",
        "Alter",
        "Command",
        "Grant",
        "Into",
        "Transaction",
        "Commit",
        "Rollback",
        "Set",
    )
    if hasattr(exp, name)
)


class GuardError(ValueError):
    """The SQL was rejected by the safety checks. The message is safe to show the user."""


def _blocked(name: str | None) -> bool:
    if not name:
        return False
    upper = name.upper()
    return upper in BLOCKED_NAMES or upper.startswith(BLOCKED_NAME_PREFIXES)


def validate_select(sql: str, allowed_tables: Iterable[str]) -> str:
    """Return the cleaned SQL if it is a single read-only SELECT over allowed names.

    Raises GuardError otherwise.
    """
    if not isinstance(sql, str) or not sql.strip():
        raise GuardError("SQL is empty.")

    cleaned = sql.strip().rstrip(";").strip()
    if len(cleaned) > MAX_SQL_CHARS:
        raise GuardError(f"SQL is longer than {MAX_SQL_CHARS} characters.")

    if _BLOCKED_TEXT.search(_STRING_LITERAL.sub("''", cleaned)):
        raise GuardError("Package or schema references are not allowed.")

    try:
        statements = [s for s in sqlglot.parse(cleaned, read="oracle") if s is not None]
    except ParseError as exc:
        raise GuardError(f"Could not parse the SQL as Oracle: {exc}") from exc

    if len(statements) != 1:
        raise GuardError("Only one SQL statement is allowed.")

    tree = statements[0]
    if not isinstance(tree, ALLOWED_ROOTS):
        raise GuardError("Only SELECT queries are allowed.")

    allowed = {name.upper() for name in allowed_tables}
    cte_names = {cte.alias_or_name.upper() for cte in tree.find_all(exp.CTE)}

    for node in tree.find_all(exp.Expression):
        if isinstance(node, FORBIDDEN_NODES):
            raise GuardError(f"Statement type not allowed: {type(node).__name__}")
        if isinstance(node, exp.Select) and node.args.get("locks"):
            raise GuardError("FOR UPDATE is not allowed.")

    for table in tree.find_all(exp.Table):
        if table.args.get("db") or table.args.get("catalog"):
            raise GuardError(
                f"Schema-qualified names are not allowed: {table.sql(dialect='oracle')}"
            )
        name = table.name.upper()
        if name in cte_names:
            continue
        if _blocked(name):
            raise GuardError(f"Name not allowed: {name}")
        if name not in allowed:
            raise GuardError(f"Table or view not allowed: {name}")

    for column in tree.find_all(exp.Column):
        if _blocked(column.table) or _blocked(column.db):
            raise GuardError("Package or schema references are not allowed.")

    for func in tree.find_all(exp.Anonymous):
        if _blocked(func.name):
            raise GuardError(f"Function not allowed: {func.name}")

    return cleaned
