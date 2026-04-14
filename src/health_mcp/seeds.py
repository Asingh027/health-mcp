"""Seed the database with Avneet's baseline meal-prep staples and daily targets.

Run directly::

    uv run python -m health_mcp.seeds

Or it is called automatically on server startup if the foods table is empty.
"""

from __future__ import annotations

import logging
import sqlite3

from health_mcp.db import get_connection, init_db, insert_food, insert_target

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


def run_seeds(conn: sqlite3.Connection | None = None) -> None:
    """Run all seeds against the production database (or a provided conn)."""
    if conn is None:
        conn = get_connection()
        init_db(conn)

    seed_foods(conn)
    seed_targets(conn)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run_seeds()
    print("Seeds applied.")
