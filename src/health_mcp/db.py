"""SQLite database schema creation and low-level helpers for health-mcp.

The database lives at HEALTH_DB_PATH (env var) or the default Windows path.
All public functions accept an optional ``conn`` parameter so tests can pass
in an in-memory connection without touching the filesystem.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Database path resolution
# ---------------------------------------------------------------------------

DEFAULT_DB_PATH = Path(os.environ.get("USERPROFILE", Path.home())) / "Documents" / "Health Helper" / "health.db"


def get_db_path() -> Path:
    """Return the path to the SQLite database file.

    Resolution order:
    1. ``HEALTH_DB_PATH`` environment variable
    2. ``%USERPROFILE%\\Documents\\Health Helper\\health.db``
    """
    env = os.environ.get("HEALTH_DB_PATH", "").strip()
    return Path(env) if env else DEFAULT_DB_PATH


_JOURNAL_MODE = os.environ.get("SQLITE_JOURNAL_MODE", "WAL").upper()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open (and create if necessary) the SQLite database.

    Returns a connection with ``row_factory = sqlite3.Row`` so callers can
    access columns by name.

    The journal mode defaults to WAL (best for local dev) but can be
    overridden via the ``SQLITE_JOURNAL_MODE`` environment variable.
    Set it to ``DELETE`` when mounting the DB on a Docker Desktop Windows
    volume — WAL mode requires mmap of ``.db-shm`` which isn't supported
    on those mounts.
    """
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA journal_mode={_JOURNAL_MODE}")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS foods (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL UNIQUE,
    kcal         REAL    NOT NULL,
    protein      REAL    NOT NULL DEFAULT 0,
    fat          REAL,
    carbs        REAL,
    serving_unit TEXT    NOT NULL DEFAULT 'serving',
    notes        TEXT,
    source       TEXT    DEFAULT 'manual',
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS meals (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp        TEXT    NOT NULL DEFAULT (datetime('now')),
    food_id          INTEGER REFERENCES foods(id) ON DELETE SET NULL,
    food_name        TEXT    NOT NULL,
    servings         REAL    NOT NULL DEFAULT 1,
    kcal             REAL    NOT NULL,
    protein          REAL    NOT NULL DEFAULT 0,
    fat              REAL,
    carbs            REAL,
    meal_type        TEXT,
    source           TEXT    DEFAULT 'manual',
    notes            TEXT
);

CREATE TABLE IF NOT EXISTS targets (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    effective_from       TEXT    NOT NULL DEFAULT (date('now')),
    kcal_target          REAL    NOT NULL DEFAULT 2000,
    protein_target       REAL    NOT NULL DEFAULT 150,
    fat_target           REAL,
    carbs_target         REAL,
    water_gallons_target REAL    DEFAULT 1.0
);

CREATE TABLE IF NOT EXISTS grocery_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item       TEXT    NOT NULL,
    category   TEXT    NOT NULL DEFAULT 'other',
    quantity   TEXT,
    notes      TEXT,
    checked    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    checked_at TEXT
);

CREATE TABLE IF NOT EXISTS water_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT    NOT NULL DEFAULT (datetime('now')),
    amount_oz REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS body_measurements (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp            TEXT    NOT NULL,
    renpho_ts            INTEGER,
    weight_lbs           REAL,
    body_fat_pct         REAL,
    muscle_mass_lbs      REAL,
    visceral_fat         REAL,
    body_water_pct       REAL,
    bone_mass_lbs        REAL,
    bmr                  REAL,
    metabolic_age        REAL,
    subcutaneous_fat_pct REAL,
    skeletal_muscle_pct  REAL,
    protein_pct          REAL,
    source               TEXT    DEFAULT 'renpho',
    created_at           TEXT    NOT NULL DEFAULT (datetime('now'))
);
"""


def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables if they don't exist. Safe to call on every startup."""
    conn.executescript(_SCHEMA_SQL)
    conn.commit()


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def fetchone(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> sqlite3.Row | None:
    """Execute *sql* and return the first row, or ``None``."""
    return conn.execute(sql, params).fetchone()


def fetchall(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    """Execute *sql* and return all rows."""
    return conn.execute(sql, params).fetchall()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Convert a ``sqlite3.Row`` to a plain dict (or return ``None``)."""
    return dict(row) if row is not None else None


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Convert a list of ``sqlite3.Row`` objects to plain dicts."""
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Foods helpers
# ---------------------------------------------------------------------------

def insert_food(
    conn: sqlite3.Connection,
    *,
    name: str,
    kcal: float,
    protein: float,
    fat: float | None = None,
    carbs: float | None = None,
    serving_unit: str = "serving",
    notes: str | None = None,
    source: str = "manual",
) -> int:
    """Insert a food and return its new id. Raises if name already exists."""
    cur = conn.execute(
        """
        INSERT INTO foods (name, kcal, protein, fat, carbs, serving_unit, notes, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (name, kcal, protein, fat, carbs, serving_unit, notes, source),
    )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def search_foods_fuzzy(conn: sqlite3.Connection, query: str) -> list[dict[str, Any]]:
    """Return foods whose name contains *query* (case-insensitive)."""
    rows = fetchall(conn, "SELECT * FROM foods WHERE name LIKE ? ORDER BY name", (f"%{query}%",))
    return rows_to_dicts(rows)


def get_food_by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    """Exact (case-insensitive) lookup by food name."""
    row = fetchone(conn, "SELECT * FROM foods WHERE lower(name) = lower(?)", (name,))
    return row_to_dict(row)


# ---------------------------------------------------------------------------
# Meals helpers
# ---------------------------------------------------------------------------

def insert_meal(
    conn: sqlite3.Connection,
    *,
    food_name: str,
    kcal: float,
    protein: float,
    servings: float = 1.0,
    fat: float | None = None,
    carbs: float | None = None,
    food_id: int | None = None,
    meal_type: str | None = None,
    source: str = "manual",
    notes: str | None = None,
    timestamp: str | None = None,
) -> int:
    """Insert a meal log entry and return its new id."""
    ts_clause = timestamp or "datetime('now')"
    # If a literal timestamp is provided we need parameterised binding, else use SQL func
    if timestamp:
        cur = conn.execute(
            """
            INSERT INTO meals
                (timestamp, food_id, food_name, servings, kcal, protein, fat, carbs, meal_type, source, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (timestamp, food_id, food_name, servings, kcal, protein, fat, carbs, meal_type, source, notes),
        )
    else:
        cur = conn.execute(
            """
            INSERT INTO meals
                (food_id, food_name, servings, kcal, protein, fat, carbs, meal_type, source, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (food_id, food_name, servings, kcal, protein, fat, carbs, meal_type, source, notes),
        )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def get_today_totals(conn: sqlite3.Connection) -> dict[str, Any]:
    """Sum all macros logged today (local date)."""
    row = fetchone(
        conn,
        """
        SELECT
            COUNT(*)            AS meal_count,
            COALESCE(SUM(kcal),    0) AS kcal,
            COALESCE(SUM(protein), 0) AS protein,
            COALESCE(SUM(fat),     0) AS fat,
            COALESCE(SUM(carbs),   0) AS carbs
        FROM meals
        WHERE date(timestamp) = date('now')
        """,
    )
    return dict(row) if row else {"meal_count": 0, "kcal": 0.0, "protein": 0.0, "fat": 0.0, "carbs": 0.0}


def get_meals_for_range(
    conn: sqlite3.Connection, days: int = 3
) -> list[dict[str, Any]]:
    """Return all meal rows for the past *days* days, newest first."""
    rows = fetchall(
        conn,
        """
        SELECT * FROM meals
        WHERE date(timestamp) >= date('now', ? || ' days')
        ORDER BY timestamp DESC
        """,
        (f"-{days}",),
    )
    return rows_to_dicts(rows)


def get_daily_totals_for_range(
    conn: sqlite3.Connection, days: int = 7
) -> list[dict[str, Any]]:
    """Return per-day macro totals for the past *days* days."""
    rows = fetchall(
        conn,
        """
        SELECT
            date(timestamp)         AS day,
            COUNT(*)                AS meal_count,
            COALESCE(SUM(kcal),    0) AS kcal,
            COALESCE(SUM(protein), 0) AS protein,
            COALESCE(SUM(fat),     0) AS fat,
            COALESCE(SUM(carbs),   0) AS carbs
        FROM meals
        WHERE date(timestamp) >= date('now', ? || ' days')
        GROUP BY date(timestamp)
        ORDER BY day DESC
        """,
        (f"-{days}",),
    )
    return rows_to_dicts(rows)


# ---------------------------------------------------------------------------
# Targets helpers
# ---------------------------------------------------------------------------

def insert_target(
    conn: sqlite3.Connection,
    *,
    kcal_target: float,
    protein_target: float,
    fat_target: float | None = None,
    carbs_target: float | None = None,
    water_gallons_target: float = 1.5,
    effective_from: str | None = None,
) -> int:
    """Insert a new targets row. effective_from defaults to today."""
    if effective_from:
        cur = conn.execute(
            """
            INSERT INTO targets (effective_from, kcal_target, protein_target, fat_target, carbs_target, water_gallons_target)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (effective_from, kcal_target, protein_target, fat_target, carbs_target, water_gallons_target),
        )
    else:
        cur = conn.execute(
            """
            INSERT INTO targets (kcal_target, protein_target, fat_target, carbs_target, water_gallons_target)
            VALUES (?, ?, ?, ?, ?)
            """,
            (kcal_target, protein_target, fat_target, carbs_target, water_gallons_target),
        )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def get_current_targets(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Return the most-recently-effective targets row."""
    row = fetchone(
        conn,
        "SELECT * FROM targets WHERE effective_from <= date('now') ORDER BY effective_from DESC, id DESC LIMIT 1",
    )
    return row_to_dict(row)


# ---------------------------------------------------------------------------
# Grocery helpers
# ---------------------------------------------------------------------------

def insert_grocery_item(
    conn: sqlite3.Connection,
    *,
    item: str,
    category: str = "other",
    quantity: str | None = None,
    notes: str | None = None,
) -> int:
    """Insert a grocery item and return its new id."""
    cur = conn.execute(
        "INSERT INTO grocery_items (item, category, quantity, notes) VALUES (?, ?, ?, ?)",
        (item, category, quantity, notes),
    )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def get_grocery_items(
    conn: sqlite3.Connection, include_checked: bool = False
) -> list[dict[str, Any]]:
    """Return grocery items ordered by category then item name."""
    if include_checked:
        rows = fetchall(conn, "SELECT * FROM grocery_items ORDER BY category, item")
    else:
        rows = fetchall(conn, "SELECT * FROM grocery_items WHERE checked = 0 ORDER BY category, item")
    return rows_to_dicts(rows)


def find_grocery_item(
    conn: sqlite3.Connection, item_id_or_name: str | int
) -> dict[str, Any] | None:
    """Look up a grocery item by integer id or fuzzy name match.

    Returns the first match, or None.
    """
    # Try integer id first
    try:
        row_id = int(item_id_or_name)
        row = fetchone(conn, "SELECT * FROM grocery_items WHERE id = ?", (row_id,))
        return row_to_dict(row)
    except (ValueError, TypeError):
        pass
    # Fall back to case-insensitive substring match on item name
    row = fetchone(
        conn,
        "SELECT * FROM grocery_items WHERE lower(item) LIKE lower(?) ORDER BY checked, id LIMIT 1",
        (f"%{item_id_or_name}%",),
    )
    return row_to_dict(row)


def check_grocery_item(conn: sqlite3.Connection, item_id: int) -> None:
    """Mark a grocery item as bought."""
    conn.execute(
        "UPDATE grocery_items SET checked = 1, checked_at = datetime('now') WHERE id = ?",
        (item_id,),
    )
    conn.commit()


def delete_grocery_item(conn: sqlite3.Connection, item_id: int) -> None:
    """Delete a grocery item by id."""
    conn.execute("DELETE FROM grocery_items WHERE id = ?", (item_id,))
    conn.commit()


def clear_grocery_items(conn: sqlite3.Connection, checked_only: bool = True) -> int:
    """Delete grocery items. Returns count deleted."""
    if checked_only:
        count = conn.execute("SELECT COUNT(*) FROM grocery_items WHERE checked = 1").fetchone()[0]
        conn.execute("DELETE FROM grocery_items WHERE checked = 1")
    else:
        count = conn.execute("SELECT COUNT(*) FROM grocery_items").fetchone()[0]
        conn.execute("DELETE FROM grocery_items")
    conn.commit()
    return count


# ---------------------------------------------------------------------------
# Body measurements helpers
# ---------------------------------------------------------------------------

def insert_body_measurement(
    conn: sqlite3.Connection,
    *,
    timestamp: str,
    renpho_ts: int | None = None,
    weight_lbs: float | None = None,
    body_fat_pct: float | None = None,
    muscle_mass_lbs: float | None = None,
    visceral_fat: float | None = None,
    body_water_pct: float | None = None,
    bone_mass_lbs: float | None = None,
    bmr: float | None = None,
    metabolic_age: float | None = None,
    subcutaneous_fat_pct: float | None = None,
    skeletal_muscle_pct: float | None = None,
    protein_pct: float | None = None,
    source: str = "renpho",
) -> int:
    """Insert a body measurement row and return its new id."""
    cur = conn.execute(
        """
        INSERT INTO body_measurements
            (timestamp, renpho_ts, weight_lbs, body_fat_pct, muscle_mass_lbs,
             visceral_fat, body_water_pct, bone_mass_lbs, bmr, metabolic_age,
             subcutaneous_fat_pct, skeletal_muscle_pct, protein_pct, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (timestamp, renpho_ts, weight_lbs, body_fat_pct, muscle_mass_lbs,
         visceral_fat, body_water_pct, bone_mass_lbs, bmr, metabolic_age,
         subcutaneous_fat_pct, skeletal_muscle_pct, protein_pct, source),
    )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def body_measurement_exists(conn: sqlite3.Connection, renpho_ts: int) -> bool:
    """Return True if a measurement with this Renpho Unix timestamp already exists."""
    row = conn.execute(
        "SELECT id FROM body_measurements WHERE renpho_ts = ?", (renpho_ts,)
    ).fetchone()
    return row is not None


def get_latest_body_measurement(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Return the most recent body measurement row."""
    row = fetchone(conn, "SELECT * FROM body_measurements ORDER BY timestamp DESC, id DESC LIMIT 1")
    return row_to_dict(row)


def get_body_measurements_for_range(
    conn: sqlite3.Connection, days: int = 30
) -> list[dict[str, Any]]:
    """Return body measurements for the past *days* days, newest first."""
    rows = fetchall(
        conn,
        """
        SELECT * FROM body_measurements
        WHERE date(timestamp) >= date('now', ? || ' days')
        ORDER BY timestamp DESC
        """,
        (f"-{days}",),
    )
    return rows_to_dicts(rows)


# ---------------------------------------------------------------------------
# Water log helpers
# ---------------------------------------------------------------------------

def insert_water(
    conn: sqlite3.Connection,
    *,
    amount_oz: float,
    timestamp: str | None = None,
) -> int:
    """Insert a water log entry and return its new id."""
    if timestamp:
        cur = conn.execute(
            "INSERT INTO water_log (timestamp, amount_oz) VALUES (?, ?)",
            (timestamp, amount_oz),
        )
    else:
        cur = conn.execute(
            "INSERT INTO water_log (amount_oz) VALUES (?)",
            (amount_oz,),
        )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def get_water_today(conn: sqlite3.Connection) -> float:
    """Return total oz of water logged today (local date)."""
    row = conn.execute(
        "SELECT COALESCE(SUM(amount_oz), 0) FROM water_log WHERE date(timestamp) = date('now')"
    ).fetchone()
    return float(row[0]) if row else 0.0


def get_water_history(conn: sqlite3.Connection, days: int = 7) -> list[dict[str, Any]]:
    """Return per-day water totals for the past *days* days, newest first."""
    rows = fetchall(
        conn,
        """
        SELECT date(timestamp) AS day, COALESCE(SUM(amount_oz), 0) AS total_oz, COUNT(*) AS entries
        FROM water_log
        WHERE date(timestamp) >= date('now', ? || ' days')
        GROUP BY date(timestamp)
        ORDER BY day DESC
        """,
        (f"-{days}",),
    )
    return rows_to_dicts(rows)
