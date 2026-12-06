import sqlite3
from pathlib import Path

PRODUCTS = [
    ("p_001", "Canvas tote", 12),
    ("p_002", "Steel bottle", 0),
    ("p_003", "Desk lamp", 4),
    ("p_004", "Pocket notebook", 28),
    ("p_005", "Travel mug", 7),
    ("p_006", "USB-C cable", 18),
    ("p_007", "Laptop stand", 3),
    ("p_008", "Wool scarf", 0),
    ("p_009", "Pen set", 15),
    ("p_010", "Reading light", 6),
]
STATUSES = ("processing", "packed", "shipped", "delivered", "cancelled")


def initialize(path: Path) -> None:
    with sqlite3.connect(path, timeout=3) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                stock INTEGER NOT NULL CHECK (stock >= 0)
            );
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                product_id TEXT NOT NULL REFERENCES products(id),
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                status TEXT NOT NULL CHECK (
                    status IN ('processing','packed','shipped','delivered','cancelled')
                )
            );
        """)
        db.executemany("INSERT OR IGNORE INTO products VALUES (?, ?, ?)", PRODUCTS)
        db.executemany(
            "INSERT OR IGNORE INTO orders VALUES (?, ?, ?, ?, ?)",
            [
                (
                    f"o_{i:03}",
                    "c_001" if i <= 5 else "c_002",
                    f"p_{i:03}",
                    1,
                    STATUSES[(i - 1) % len(STATUSES)],
                )
                for i in range(1, 11)
            ],
        )


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    db.row_factory = sqlite3.Row
    return db
