"""Tools for logging food intake.

``log_food``        — free-text entry with fuzzy DB lookup
``log_known_food``  — strict name match against foods DB (fast path for staples)
"""

from __future__ import annotations

import sqlite3

from health_mcp.db import (
    get_connection,
    init_db,
    insert_meal,
    search_foods_fuzzy,
    get_food_by_name,
)


def log_food(
    description: str,
    servings: float = 1.0,
    meal_type: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Log a food by free-text description.

    First attempts a fuzzy match against the known foods database. If exactly
    one match is found it logs that food. If multiple matches are found the
    top-3 options are returned for the user to pick from. If no match is found
    a message is returned suggesting a USDA lookup or manual ``add_food_to_db``
    call.

    Args:
        description: Free-text food name (e.g. "honey chipotle burrito").
        servings: Number of servings eaten (default 1).
        meal_type: Optional meal context — "breakfast", "lunch", "dinner",
                   "snack", etc.
        conn: Optional DB connection (injected by tests).

    Returns:
        A confirmation string with the logged macros, or a disambiguation /
        "not found" message.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    matches = search_foods_fuzzy(_conn, description)

    if len(matches) == 0:
        return (
            f"No food matching '{description}' found in the database.\n"
            "Options:\n"
            "  • Use `search_foods` to try different keywords.\n"
            "  • Use `add_food_to_db` to add it manually.\n"
            "  • Ask Claude to estimate macros then call `add_food_to_db`.\n"
            "  • (Phase 1B) Use `usda_lookup` for an automatic search."
        )

    if len(matches) > 1:
        lines = [f"Multiple matches for '{description}'. Use `log_known_food` with the exact name:\n"]
        for m in matches[:5]:
            lines.append(
                f"  • {m['name']}  —  {m['kcal']:.0f} kcal / {m['protein']:.1f}g protein"
            )
        if len(matches) > 5:
            lines.append(f"  … and {len(matches) - 5} more. Use `search_foods` to narrow down.")
        return "\n".join(lines)

    # Exactly one match — log it.
    food = matches[0]
    kcal = food["kcal"] * servings
    protein = food["protein"] * servings
    fat = (food["fat"] * servings) if food["fat"] is not None else None
    carbs = (food["carbs"] * servings) if food["carbs"] is not None else None

    meal_id = insert_meal(
        _conn,
        food_name=food["name"],
        food_id=food["id"],
        kcal=kcal,
        protein=protein,
        fat=fat,
        carbs=carbs,
        servings=servings,
        meal_type=meal_type,
        source="manual",
    )

    fat_str = f"{fat:.1f}g" if fat is not None else "—"
    carbs_str = f"{carbs:.1f}g" if carbs is not None else "—"

    return (
        f"Logged: {food['name']} × {servings}\n"
        f"  Calories: {kcal:.0f} kcal\n"
        f"  Protein:  {protein:.1f}g\n"
        f"  Fat:      {fat_str}\n"
        f"  Carbs:    {carbs_str}\n"
        f"  Meal type: {meal_type or 'unspecified'}\n"
        f"  (meal id {meal_id})"
    )


def log_known_food(
    food_name: str,
    servings: float = 1.0,
    meal_type: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Log a food by exact name match against the foods database.

    This is the fast path for known staples — no fuzzy matching, no
    ambiguity. Fails loudly if the name is not found.

    Args:
        food_name: Exact name as stored in the foods table (case-insensitive).
        servings: Number of servings eaten (default 1).
        meal_type: Optional meal context ("breakfast", "lunch", "dinner",
                   "snack", etc.)
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation string with the logged macros.

    Raises:
        ValueError: If *food_name* is not found in the foods database.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    food = get_food_by_name(_conn, food_name)
    if food is None:
        # Return helpful message rather than raising so Claude can relay it
        suggestions = search_foods_fuzzy(_conn, food_name[:10])
        hint = ""
        if suggestions:
            hint = "\nDid you mean:\n" + "\n".join(f"  • {s['name']}" for s in suggestions[:3])
        return (
            f"Food '{food_name}' not found in database.{hint}\n"
            "Use `search_foods` or `add_food_to_db` to add it first."
        )

    kcal = food["kcal"] * servings
    protein = food["protein"] * servings
    fat = (food["fat"] * servings) if food["fat"] is not None else None
    carbs = (food["carbs"] * servings) if food["carbs"] is not None else None

    meal_id = insert_meal(
        _conn,
        food_name=food["name"],
        food_id=food["id"],
        kcal=kcal,
        protein=protein,
        fat=fat,
        carbs=carbs,
        servings=servings,
        meal_type=meal_type,
        source="manual",
    )

    fat_str = f"{fat:.1f}g" if fat is not None else "—"
    carbs_str = f"{carbs:.1f}g" if carbs is not None else "—"

    return (
        f"Logged: {food['name']} × {servings}\n"
        f"  Calories: {kcal:.0f} kcal\n"
        f"  Protein:  {protein:.1f}g\n"
        f"  Fat:      {fat_str}\n"
        f"  Carbs:    {carbs_str}\n"
        f"  Meal type: {meal_type or 'unspecified'}\n"
        f"  (meal id {meal_id})"
    )
