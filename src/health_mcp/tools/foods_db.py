"""Tools for managing the known-foods database.

``add_food_to_db``  — add a new food with macros
``search_foods``    — fuzzy search the foods table
"""

from __future__ import annotations

import sqlite3

from health_mcp.db import (
    get_connection,
    init_db,
    insert_food,
    search_foods_fuzzy,
)


def add_food_to_db(
    name: str,
    kcal: float,
    protein: float,
    fat: float | None = None,
    carbs: float | None = None,
    serving_unit: str = "serving",
    notes: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Add a new food entry to the known-foods database.

    Args:
        name: Display name for the food (must be unique).
        kcal: Calories per serving.
        protein: Grams of protein per serving.
        fat: Grams of fat per serving (optional).
        carbs: Grams of carbohydrates per serving (optional).
        serving_unit: Unit label for one serving, e.g. "burrito", "cup",
                      "100g". Defaults to "serving".
        notes: Any free-text notes (restaurant, brand, caveats, etc.).
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation string with the new food_id.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    try:
        food_id = insert_food(
            _conn,
            name=name,
            kcal=kcal,
            protein=protein,
            fat=fat,
            carbs=carbs,
            serving_unit=serving_unit,
            notes=notes,
            source="manual",
        )
    except Exception as exc:
        return f"Failed to add food '{name}': {exc}"

    fat_str = f"{fat:.1f}g" if fat is not None else "—"
    carbs_str = f"{carbs:.1f}g" if carbs is not None else "—"

    return (
        f"Added food to database (id {food_id}):\n"
        f"  Name:    {name}\n"
        f"  Serving: 1 {serving_unit}\n"
        f"  Calories: {kcal:.0f} kcal\n"
        f"  Protein:  {protein:.1f}g\n"
        f"  Fat:      {fat_str}\n"
        f"  Carbs:    {carbs_str}"
    )


def search_foods(query: str, conn: sqlite3.Connection | None = None) -> str:
    """Fuzzy search the foods database by name.

    Args:
        query: Partial food name to search for (case-insensitive substring
               match).
        conn: Optional DB connection (injected by tests).

    Returns:
        Formatted list of matching foods with macros, or a "not found"
        message.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    matches = search_foods_fuzzy(_conn, query)

    if not matches:
        return f"No foods found matching '{query}'."

    lines = [f"Found {len(matches)} food(s) matching '{query}':\n"]
    for food in matches:
        fat_str = f"{food['fat']:.1f}g fat" if food["fat"] is not None else "fat —"
        carbs_str = f"{food['carbs']:.1f}g carbs" if food["carbs"] is not None else "carbs —"
        lines.append(
            f"  [{food['id']}] {food['name']}\n"
            f"        {food['kcal']:.0f} kcal  |  {food['protein']:.1f}g protein  |  "
            f"{fat_str}  |  {carbs_str}  |  per {food['serving_unit']}"
        )

    return "\n".join(lines)
