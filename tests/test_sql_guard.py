import pytest

from app.sql_guard import GuardError, validate_select

ALLOWED = ("CUSTOMERS", "ORDERS", "PRODUCTS")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM ORDERS",
        "select name, country from customers where segment = 'SMB' order by name fetch first 5 rows only",
        "WITH recent AS (SELECT * FROM ORDERS WHERE ORDER_DATE >= '2025-01-01') SELECT COUNT(*) FROM recent",
        "SELECT c.NAME, SUM(o.TOTAL_AMOUNT) FROM CUSTOMERS c JOIN ORDERS o ON o.CUSTOMER_ID = c.ID GROUP BY c.NAME;",
        "SELECT STATUS FROM ORDERS UNION SELECT NAME FROM PRODUCTS",
    ],
)
def test_allows_read_only_select_over_allowed_tables(sql):
    assert validate_select(sql, ALLOWED)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM ORDERS",
        "UPDATE CUSTOMERS SET NAME = 'x'",
        "DROP TABLE ORDERS",
        "INSERT INTO PRODUCTS VALUES (1, 'a', 'b', 1)",
        "SELECT 1 FROM ORDERS; DROP TABLE ORDERS",
        "SELECT * FROM SECRET_SALARIES",
        "SELECT * FROM HR.EMPLOYEES",
        "SELECT * FROM ORDERS FOR UPDATE",
        "SELECT DBMS_RANDOM.VALUE FROM ORDERS",
        "SELECT UTL_HTTP.REQUEST('http://example.com') FROM ORDERS",
        "SELECT * FROM ORDERS WHERE ID IN (SELECT ID FROM SECRET_SALARIES)",
        "",
        "   ",
    ],
)
def test_rejects_unsafe_or_out_of_scope_sql(sql):
    with pytest.raises(GuardError):
        validate_select(sql, ALLOWED)


def test_rejects_oversized_sql():
    with pytest.raises(GuardError):
        validate_select("SELECT " + "1 + " * 2000 + "1 FROM ORDERS", ALLOWED)
