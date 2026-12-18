"""Create a small demo SQLite database so the prototype runs without Oracle.

Usage:  python demo/seed_demo_db.py [path]
"""

from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "demo.sqlite"


def create_demo_db(path: Path = DEFAULT_PATH) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    rng = random.Random(42)  # deterministic data
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE CUSTOMERS (
            ID INTEGER PRIMARY KEY,
            NAME TEXT NOT NULL,
            COUNTRY TEXT NOT NULL,
            SEGMENT TEXT NOT NULL,
            CREATED_DATE TEXT NOT NULL
        );
        CREATE TABLE PRODUCTS (
            ID INTEGER PRIMARY KEY,
            NAME TEXT NOT NULL,
            CATEGORY TEXT NOT NULL,
            UNIT_PRICE REAL NOT NULL
        );
        CREATE TABLE ORDERS (
            ID INTEGER PRIMARY KEY,
            CUSTOMER_ID INTEGER NOT NULL REFERENCES CUSTOMERS(ID),
            PRODUCT_ID INTEGER NOT NULL REFERENCES PRODUCTS(ID),
            ORDER_DATE TEXT NOT NULL,
            QUANTITY INTEGER NOT NULL,
            STATUS TEXT NOT NULL,
            TOTAL_AMOUNT REAL NOT NULL
        );
        """
    )

    countries = ["Germany", "France", "Spain", "Italy", "Netherlands"]
    segments = ["Enterprise", "SMB", "Consumer"]
    first = ["Anna", "Luca", "Marie", "Jan", "Sofia", "Tom", "Elena", "Max"]
    last = ["Keller", "Rossi", "Martin", "Visser", "Garcia", "Weber"]

    customers = []
    for i in range(1, 51):
        created = date(2023, 1, 1) + timedelta(days=rng.randint(0, 900))
        customers.append(
            (i, f"{rng.choice(first)} {rng.choice(last)}", rng.choice(countries),
             rng.choice(segments), created.isoformat())
        )
    conn.executemany("INSERT INTO CUSTOMERS VALUES (?,?,?,?,?)", customers)

    categories = ["Hardware", "Software", "Services"]
    products = []
    for i in range(1, 16):
        products.append(
            (i, f"Product {i:02d}", rng.choice(categories), round(rng.uniform(20, 900), 2))
        )
    conn.executemany("INSERT INTO PRODUCTS VALUES (?,?,?,?)", products)
    prices = {p[0]: p[3] for p in products}

    statuses = ["NEW", "SHIPPED", "SHIPPED", "SHIPPED", "CANCELLED"]
    orders = []
    for i in range(1, 401):
        product_id = rng.randint(1, 15)
        qty = rng.randint(1, 10)
        ordered = date(2024, 1, 1) + timedelta(days=rng.randint(0, 730))
        orders.append(
            (i, rng.randint(1, 50), product_id, ordered.isoformat(), qty,
             rng.choice(statuses), round(qty * prices[product_id], 2))
        )
    conn.executemany("INSERT INTO ORDERS VALUES (?,?,?,?,?,?,?)", orders)

    conn.commit()
    conn.close()
    return path


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    print(f"Demo database written to {create_demo_db(target)}")
