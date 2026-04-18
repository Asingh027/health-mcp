"""Tools for querying logged meals and macro summaries.

``today_summary``  — today's totals vs targets
``weekly_rollup``  — last N days day-by-day breakdown
``recent_meals``   — recent meal log entries
"""

from __future__ import annotations

import sqlite3

from health_mcp.db import (
    get_connection,
    get_current_targets,
    get_daily_totals_for_range,
    get_meals_for_range,
    get_today_totals,
    init_db,
)


def today_summary(conn: sqlite3.Connection | None = None) -> str:
    """Return today's macro totals vs current targets.

    Shows calories, protein, fat, and carbs with absolute deltas and
    percentage-of-target for each macro.

    Args:
        conn: Optional DB connection (injected by tests).

    Returns:
        A human-readable summary string.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    totals = get_today_totals(_conn)
    targets = get_current_targets(_conn)

    lines = ["=== Today's Macros ===", f"Meals logged: {totals['meal_count']}"]

    def _fmt_macro(label: str, actual: float, target: float | None, unit: str = "g") -> str:
        if target:
            pct = (actual / target) * 100
            delta = actual - target
            sign = "+" if delta >= 0 else ""
            return f"  {label:<10} {actual:>7.1f}{unit}  /  {target:.0f}{unit}  ({pct:.0f}%,  {sign}{delta:.1f}{unit})"
        return f"  {label:<10} {actual:>7.1f}{unit}  (no target set)"

    if targets:
        lines.append(_fmt_macro("Calories", totals["kcal"], targets["kcal_target"], "kcal"))
        lines.append(_fmt_macro("Protein", totals["protein"], targets["protein_target"]))
        lines.append(_fmt_macro("Fat", totals["fat"], targets["fat_target"]))
        lines.append(_fmt_macro("Carbs", totals["carbs"], targets["carbs_target"]))
        lines.append(f"\n  Water target: {targets['water_gallons_target']} gallons/day  (log water separately)")
    else:
        lines.append(f"  Calories: {totals['kcal']:.0f} kcal")
        lines.append(f"  Protein:  {totals['protein']:.1f}g")
        lines.append(f"  Fat:      {totals['fat']:.1f}g")
        lines.append(f"  Carbs:    {totals['carbs']:.1f}g")
        lines.append("  (No targets configured — use `update_targets` to set them)")

    return "\n".join(lines)


def weekly_rollup(days: int = 7, conn: sqlite3.Connection | None = None) -> str:
    """Return per-day macro breakdown for the past *days* days.

    Includes averages and target-hit rate for calories and protein.

    Args:
        days: How many days to look back (default 7).
        conn: Optional DB connection (injected by tests).

    Returns:
        A human-readable multi-line summary string.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    daily = get_daily_totals_for_range(_conn, days)
    targets = get_current_targets(_conn)

    lines = [f"=== {days}-Day Rollup ==="]

    if not daily:
        lines.append("  No meals logged in this period.")
        return "\n".join(lines)

    kcal_target = targets["kcal_target"] if targets else None
    protein_target = targets["protein_target"] if targets else None

    kcal_hits = 0
    protein_hits = 0
    total_kcal = 0.0
    total_protein = 0.0

    for row in daily:
        day_kcal = row["kcal"]
        day_protein = row["protein"]
        total_kcal += day_kcal
        total_protein += day_protein

        kcal_flag = ""
        if kcal_target:
            if day_kcal <= kcal_target:
                kcal_hits += 1
                kcal_flag = " [OK]"
            else:
                kcal_flag = f" (over by {day_kcal - kcal_target:.0f})"

        protein_flag = ""
        if protein_target:
            if day_protein >= protein_target:
                protein_hits += 1
                protein_flag = " [OK]"
            else:
                protein_flag = f" (short by {protein_target - day_protein:.0f}g)"

        lines.append(
            f"  {row['day']}  |  {day_kcal:>6.0f} kcal{kcal_flag}  |  "
            f"{day_protein:>5.1f}g protein{protein_flag}"
        )

    n = len(daily)
    lines.append(f"\n  Averages  |  {total_kcal/n:>6.0f} kcal/day  |  {total_protein/n:>5.1f}g protein/day")

    if kcal_target:
        lines.append(f"  Calorie target (≤{kcal_target:.0f}): hit {kcal_hits}/{n} days")
    if protein_target:
        lines.append(f"  Protein target (≥{protein_target:.0f}g): hit {protein_hits}/{n} days")

    return "\n".join(lines)


def recent_meals(days: int = 3, conn: sqlite3.Connection | None = None) -> str:
    """Return the meal log for the past *days* days.

    Args:
        days: How many days of history to show (default 3).
        conn: Optional DB connection (injected by tests).

    Returns:
        A human-readable meal log string.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    meals = get_meals_for_range(_conn, days)

    if not meals:
        return f"No meals logged in the past {days} day(s)."

    lines = [f"=== Recent Meals (past {days} days) ==="]
    current_date = None

    for meal in meals:
        date_part = meal["timestamp"][:10]
        if date_part != current_date:
            current_date = date_part
            lines.append(f"\n  {date_part}")

        fat_str = f"  fat {meal['fat']:.1f}g" if meal["fat"] is not None else ""
        carbs_str = f"  carbs {meal['carbs']:.1f}g" if meal["carbs"] is not None else ""
        meal_type_str = f" [{meal['meal_type']}]" if meal["meal_type"] else ""

        lines.append(
            f"    {meal['timestamp'][11:16]}{meal_type_str}  {meal['food_name']}  ×{meal['servings']}"
            f"  →  {meal['kcal']:.0f} kcal  protein {meal['protein']:.1f}g{fat_str}{carbs_str}"
        )

    return "\n".join(lines)
