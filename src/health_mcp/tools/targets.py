"""Tools for managing daily macro targets.

``update_targets`` — versioned insert of new targets (effective from today)
``get_targets``    — return current effective targets
"""

from __future__ import annotations

import sqlite3

from health_mcp.db import (
    get_connection,
    get_current_targets,
    init_db,
    insert_target,
)


def update_targets(
    kcal: float | None = None,
    protein: float | None = None,
    fat: float | None = None,
    carbs: float | None = None,
    water_gallons: float | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Set new daily macro targets, effective from today.

    A new row is inserted into the ``targets`` table rather than updating the
    existing one. This preserves the full history of target changes.

    Any macro not specified inherits the value from the current target row. If
    no current row exists and a required field (kcal, protein) is omitted, a
    sensible default is used.

    Args:
        kcal: Daily calorie target (hard cap).
        protein: Daily protein target in grams (minimum).
        fat: Daily fat target in grams (optional).
        carbs: Daily carbs target in grams (optional).
        water_gallons: Daily water target in gallons.
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation string showing the new targets.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    current = get_current_targets(_conn)

    def _inherit(new_val: float | None, field: str, default: float | None = None) -> float | None:
        if new_val is not None:
            return new_val
        if current and current.get(field) is not None:
            return current[field]
        return default

    new_kcal = _inherit(kcal, "kcal_target", 2200)
    new_protein = _inherit(protein, "protein_target", 150)
    new_fat = _inherit(fat, "fat_target")
    new_carbs = _inherit(carbs, "carbs_target")
    new_water = _inherit(water_gallons, "water_gallons_target", 1.5)

    insert_target(
        _conn,
        kcal_target=new_kcal,          # type: ignore[arg-type]
        protein_target=new_protein,    # type: ignore[arg-type]
        fat_target=new_fat,
        carbs_target=new_carbs,
        water_gallons_target=new_water,  # type: ignore[arg-type]
    )

    fat_str = f"{new_fat:.0f}g" if new_fat is not None else "not set"
    carbs_str = f"{new_carbs:.0f}g" if new_carbs is not None else "not set"

    return (
        "Targets updated (effective today):\n"
        f"  Calories:  {new_kcal:.0f} kcal/day  (hard cap)\n"
        f"  Protein:   {new_protein:.0f}g/day  (minimum)\n"
        f"  Fat:       {fat_str}\n"
        f"  Carbs:     {carbs_str}\n"
        f"  Water:     {new_water} gallons/day"
    )


def get_targets(conn: sqlite3.Connection | None = None) -> str:
    """Return the current effective daily targets.

    Args:
        conn: Optional DB connection (injected by tests).

    Returns:
        A human-readable summary of current targets.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    targets = get_current_targets(_conn)

    if targets is None:
        return "No targets configured. Use `update_targets` to set them."

    fat_str = f"{targets['fat_target']:.0f}g" if targets["fat_target"] is not None else "not set"
    carbs_str = f"{targets['carbs_target']:.0f}g" if targets["carbs_target"] is not None else "not set"

    return (
        f"Current targets (effective from {targets['effective_from']}):\n"
        f"  Calories:  {targets['kcal_target']:.0f} kcal/day  (hard cap)\n"
        f"  Protein:   {targets['protein_target']:.0f}g/day  (minimum)\n"
        f"  Fat:       {fat_str}\n"
        f"  Carbs:     {carbs_str}\n"
        f"  Water:     {targets['water_gallons_target']} gallons/day"
    )
