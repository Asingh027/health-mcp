"""Seed the database with Avneet's baseline meal-prep staples and daily targets.

Run directly::

    uv run python -m health_mcp.seeds

Or it is called automatically on server startup if the foods table is empty.
"""

from __future__ import annotations

import logging
import sqlite3

from health_mcp.db import (
    get_connection,
    init_db,
    insert_food,
    insert_grocery_item,
    insert_target,
    upsert_position,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Baseline foods — Avneet's meal-prep staples
# ---------------------------------------------------------------------------

BASELINE_FOODS: list[dict] = [
    # name, kcal, protein, fat, carbs, serving_unit, source
    {
        "name": "Honey Chipotle Chicken Burrito (HCCB)",
        "kcal": 551,
        "protein": 82.7,
        "fat": None,
        "carbs": None,
        "serving_unit": "burrito",
        "notes": "Meal-prep staple",
        "source": "seed",
    },
    {
        "name": "Breakfast Burrito",
        "kcal": 402,
        "protein": 36.1,
        "fat": None,
        "carbs": None,
        "serving_unit": "burrito",
        "notes": "Meal-prep staple",
        "source": "seed",
    },
    {
        "name": "Butter Chicken Burrito",
        "kcal": 456,
        "protein": 53.3,
        "fat": None,
        "carbs": None,
        "serving_unit": "burrito",
        "notes": "Meal-prep staple",
        "source": "seed",
    },
    {
        "name": "Korean BBQ Wraps",
        "kcal": 690,
        "protein": 51.0,
        "fat": None,
        "carbs": None,
        "serving_unit": "wrap",
        "notes": "Meal-prep staple",
        "source": "seed",
    },
    {
        "name": "GreenLane Buffalo Caesar w/ Double Chicken",
        "kcal": 500,
        "protein": 39.0,
        "fat": None,
        "carbs": None,
        "serving_unit": "bowl",
        "notes": "GreenLane restaurant order",
        "source": "seed",
    },
    {
        "name": "GreenLane Sweet Potato Bowl w/ Rosemary Chicken",
        "kcal": 720,
        "protein": 63.0,
        "fat": None,
        "carbs": None,
        "serving_unit": "bowl",
        "notes": "GreenLane restaurant order",
        "source": "seed",
    },
    {
        "name": "Fresh Kitchen #6 Bowl",
        "kcal": 720,
        "protein": 64.0,
        "fat": None,
        "carbs": None,
        "serving_unit": "bowl",
        "notes": "Fresh Kitchen restaurant",
        "source": "seed",
    },
    {
        "name": "Zukku Salmon Avocado Roll",
        "kcal": 160,
        "protein": 8.0,
        "fat": None,
        "carbs": None,
        "serving_unit": "roll",
        "notes": "Zukku sushi; 1 serving = 1 roll",
        "source": "seed",
    },
    {
        "name": "Fairlife Core Power",
        "kcal": 170,
        "protein": 26.0,
        "fat": None,
        "carbs": None,
        "serving_unit": "bottle",
        "notes": "Protein shake",
        "source": "seed",
    },
]

# ---------------------------------------------------------------------------
# Baseline targets
# ---------------------------------------------------------------------------

BASELINE_TARGETS = {
    "kcal_target": 2200,
    "protein_target": 220,
    "fat_target": None,
    "carbs_target": None,
    "water_gallons_target": 1.5,
}


# ---------------------------------------------------------------------------
# Baseline grocery items — Avneet's recurring shopping staples
# ---------------------------------------------------------------------------

BASELINE_GROCERY_ITEMS: list[dict] = [
    {"item": "Berries (strawberries or blueberries)", "category": "produce", "notes": "daily fruit gap"},
    {"item": "Spinach or bell peppers", "category": "produce", "notes": "for next burrito batch"},
    {"item": "Fish oil supplement", "category": "supplements", "quantity": "2 caps daily"},
    {"item": "Apples or oranges", "category": "produce", "notes": "grab and go fruit"},
    {"item": "Oat flour", "category": "pantry", "notes": "for protein cookie dough recipe"},
    {"item": "Vanilla protein powder", "category": "protein", "notes": "for protein cookie dough recipe"},
    {"item": "Nonfat Greek yogurt", "category": "dairy", "notes": "for protein cookie dough recipe"},
    {"item": "Cacao nibs", "category": "pantry", "notes": "for protein cookie dough recipe, sub for chocolate chips"},
]

# ---------------------------------------------------------------------------
# Baseline positions — Avneet's known Schwab holdings (Apr 10 trading report)
# ---------------------------------------------------------------------------
# XOM weighted avg: (7 * 147.50 + 8 * 160.65) / 15 = $154.51

BASELINE_POSITIONS: list[dict] = [
    {
        "ticker": "AMZN",
        "shares": 4,
        "cost_basis": 219.18,
        "account": "schwab",
        "notes": "2 lots: 2@$206.90 + 2@$231.45",
    },
    {
        "ticker": "NVDA",
        "shares": 10,
        "cost_basis": 178.00,
        "account": "schwab",
        "notes": None,
    },
    {
        "ticker": "PLTR",
        "shares": 15,
        "cost_basis": 0.01,  # placeholder — cost basis TBD
        "account": "schwab",
        "notes": "cost basis TBD",
    },
    {
        "ticker": "NFLX",
        "shares": 20,
        "cost_basis": 93.00,
        "account": "schwab",
        "notes": "multiple lots, see trading report for details",
    },
    {
        "ticker": "COIN",
        "shares": 10,
        "cost_basis": 0.01,  # placeholder — cost basis TBD
        "account": "schwab",
        "notes": "cost basis TBD - down ~16.68% as of Apr 10 trading report",
    },
    {
        "ticker": "IBM",
        "shares": 11,
        "cost_basis": 277.00,
        "account": "schwab",
        "notes": "down ~11.99% as of Apr 10 report",
    },
    {
        "ticker": "DDOG",
        "shares": 5,
        "cost_basis": 122.00,
        "account": "schwab",
        "notes": "down ~5.87% as of Apr 10 report",
    },
    {
        "ticker": "XOM",
        "shares": 15,
        "cost_basis": 154.51,  # weighted avg of 7@$147.50 + 8@$160.65
        "account": "schwab",
        "notes": "7@$147.50 + 8@$160.65",
    },
]


# ---------------------------------------------------------------------------
# Seed functions
# ---------------------------------------------------------------------------

def seed_foods(conn: sqlite3.Connection, *, force: bool = False) -> int:
    """Insert baseline foods. Skips foods that already exist by name.

    Args:
        conn: Open database connection.
        force: If True, attempt to insert even if rows exist (will skip dupes
               due to UNIQUE constraint).

    Returns:
        Number of rows actually inserted.
    """
    existing_count = conn.execute("SELECT COUNT(*) FROM foods").fetchone()[0]
    if existing_count > 0 and not force:
        logger.info("Foods table already populated (%d rows), skipping seed.", existing_count)
        return 0

    inserted = 0
    for food in BASELINE_FOODS:
        try:
            insert_food(
                conn,
                name=food["name"],
                kcal=food["kcal"],
                protein=food["protein"],
                fat=food.get("fat"),
                carbs=food.get("carbs"),
                serving_unit=food.get("serving_unit", "serving"),
                notes=food.get("notes"),
                source=food.get("source", "seed"),
            )
            inserted += 1
        except Exception as exc:  # pragma: no cover — UNIQUE constraint
            logger.debug("Skipping '%s': %s", food["name"], exc)

    logger.info("Seeded %d foods.", inserted)
    return inserted


def seed_targets(conn: sqlite3.Connection, *, force: bool = False) -> bool:
    """Insert baseline targets if none exist yet.

    Args:
        conn: Open database connection.
        force: If True, insert regardless of existing rows.

    Returns:
        True if a row was inserted.
    """
    existing_count = conn.execute("SELECT COUNT(*) FROM targets").fetchone()[0]
    if existing_count > 0 and not force:
        logger.info("Targets table already populated (%d rows), skipping seed.", existing_count)
        return False

    insert_target(conn, **BASELINE_TARGETS)  # type: ignore[arg-type]
    logger.info("Seeded baseline targets: %s", BASELINE_TARGETS)
    return True


def seed_grocery_items(conn: sqlite3.Connection, *, force: bool = False) -> int:
    """Insert baseline grocery items if the list is empty.

    Args:
        conn: Open database connection.
        force: If True, insert even if rows already exist.

    Returns:
        Number of rows inserted.
    """
    existing_count = conn.execute("SELECT COUNT(*) FROM grocery_items").fetchone()[0]
    if existing_count > 0 and not force:
        logger.info("Grocery list already populated (%d rows), skipping seed.", existing_count)
        return 0

    inserted = 0
    for g in BASELINE_GROCERY_ITEMS:
        try:
            insert_grocery_item(
                conn,
                item=g["item"],
                category=g.get("category", "other"),
                quantity=g.get("quantity"),
                notes=g.get("notes"),
            )
            inserted += 1
        except Exception as exc:  # pragma: no cover
            logger.debug("Skipping grocery item '%s': %s", g["item"], exc)

    logger.info("Seeded %d grocery items.", inserted)
    return inserted


def seed_positions(conn: sqlite3.Connection, *, force: bool = False) -> int:
    """Insert baseline portfolio positions if the positions table is empty.

    Args:
        conn: Open database connection.
        force: If True, insert even if rows already exist.

    Returns:
        Number of positions inserted.
    """
    existing_count = conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0]
    if existing_count > 0 and not force:
        logger.info("Positions table already populated (%d rows), skipping seed.", existing_count)
        return 0

    inserted = 0
    for pos in BASELINE_POSITIONS:
        try:
            upsert_position(
                conn,
                ticker=pos["ticker"],
                shares=pos["shares"],
                cost_basis=pos["cost_basis"],
                account=pos.get("account", "schwab"),
                notes=pos.get("notes"),
                action="seed",
            )
            inserted += 1
        except Exception as exc:  # pragma: no cover
            logger.debug("Skipping position '%s': %s", pos["ticker"], exc)

    logger.info("Seeded %d positions.", inserted)
    return inserted


# ---------------------------------------------------------------------------
# Historical macro backfill — Apr 12–18 2026
# ---------------------------------------------------------------------------
# One row per day (synthetic noon timestamp). These are daily totals given
# by Avneet, not individual meal entries.
# Targets: 2200 kcal hard cap, 220g protein minimum.

MACRO_BACKFILL: list[dict] = [
    {"date": "2026-04-12", "kcal": 3325, "protein": 241, "notes": "BBQ + beer + HCCB"},
    {"date": "2026-04-13", "kcal": 2409, "protein": 268, "notes": "3 HCCBs + smoothie + Sweetgreen"},
    {"date": "2026-04-14", "kcal": 2480, "protein": 191, "notes": "No burritos — eggs/parathas day"},
    {"date": "2026-04-15", "kcal": 2433, "protein": 268, "notes": "Push day — smoothie + Sweetgreen + HBCB"},
    {"date": "2026-04-16", "kcal": 2244, "protein": 256, "notes": "Pull day — 3 HBCBs + sushi"},
    {"date": "2026-04-17", "kcal": 2651, "protein": 227, "notes": "Fried chicken sandwich + HBCB"},
    {"date": "2026-04-18", "kcal": 548,  "protein": 77,  "notes": "In progress (partial day)"},
]


def seed_macro_backfill(conn: sqlite3.Connection) -> int:
    """Insert Avneet's Apr 12–18 macro backfill into the meals table.

    Idempotent: skips any date that already has a 'manual_backfill' meal row.

    Returns:
        Number of rows inserted.
    """
    inserted = 0
    for entry in MACRO_BACKFILL:
        date = entry["date"]
        existing = conn.execute(
            "SELECT id FROM meals WHERE source = 'manual_backfill' AND date(timestamp) = ?",
            (date,),
        ).fetchone()
        if existing:
            logger.debug("Backfill row already exists for %s, skipping.", date)
            continue
        conn.execute(
            """
            INSERT INTO meals
                (timestamp, food_name, servings, kcal, protein, fat, carbs, source, notes)
            VALUES (?, ?, 1, ?, ?, NULL, NULL, 'manual_backfill', ?)
            """,
            (f"{date}T12:00:00", "Daily total (backfill)", entry["kcal"], entry["protein"], entry["notes"]),
        )
        inserted += 1

    conn.commit()
    logger.info("Macro backfill: inserted %d rows.", inserted)
    return inserted


def run_seeds(conn: sqlite3.Connection | None = None) -> None:
    """Run all seeds against the production database (or a provided conn)."""
    if conn is None:
        conn = get_connection()
        init_db(conn)

    seed_foods(conn)
    seed_targets(conn)
    seed_grocery_items(conn)
    seed_positions(conn)
    seed_macro_backfill(conn)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run_seeds()
    print("Seeds applied.")
