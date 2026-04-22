"""Water intake tracking tools."""

from __future__ import annotations

import sqlite3

from health_mcp.db import (
    get_connection,
    get_current_targets,
    get_water_history,
    get_water_today,
    init_db,
    insert_water,
)

_OZ_PER_GALLON = 128.0
_DEFAULT_TARGET_OZ = 192.0  # 1.5 gallons


def _water_target_oz(conn: sqlite3.Connection) -> float:
    targets = get_current_targets(conn)
    if targets and targets.get("water_gallons_target"):
        return targets["water_gallons_target"] * _OZ_PER_GALLON
    return _DEFAULT_TARGET_OZ


def log_water_tool(amount_oz: float = 32.0, conn: sqlite3.Connection | None = None) -> str:
    """Log an amount of water and return today's running total vs target.

    Args:
        amount_oz: Ounces to log. Defaults to 32 oz (1 large glass).
        conn: Optional DB connection (injected by tests).
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    insert_water(_conn, amount_oz=amount_oz)
    total = get_water_today(_conn)
    target = _water_target_oz(_conn)
    pct = min(100, int(total / target * 100)) if target else 0
    status = "✅" if total >= target else f"{target - total:.0f} oz to go"
    return (
        f"💧 Logged {amount_oz:.0f} oz — today: {total:.0f} / {target:.0f} oz ({pct}%) {status}"
    )


def get_water_today_tool(conn: sqlite3.Connection | None = None) -> str:
    """Return today's total water intake vs target.

    Args:
        conn: Optional DB connection (injected by tests).
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    total = get_water_today(_conn)
    target = _water_target_oz(_conn)
    pct = min(100, int(total / target * 100)) if target else 0
    status = "✅ Target hit!" if total >= target else f"{target - total:.0f} oz remaining"
    return f"💧 Water today: {total:.0f} / {target:.0f} oz ({pct}%) — {status}"


def get_water_history_tool(days: int = 7, conn: sqlite3.Connection | None = None) -> str:
    """Return per-day water intake for the past N days.

    Args:
        days: Number of days of history to show. Defaults to 7.
        conn: Optional DB connection (injected by tests).
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    rows = get_water_history(_conn, days=days)
    target = _water_target_oz(_conn)

    if not rows:
        return f"No water logged in the past {days} day(s)."

    lines = [f"=== Water History (past {days} days) — target {target:.0f} oz/day ===\n"]
    for r in rows:
        total_oz = r["total_oz"]
        pct = min(100, int(total_oz / target * 100)) if target else 0
        hit = "✅" if total_oz >= target else "  "
        lines.append(f"  {r['day']}  {total_oz:5.0f} oz  ({pct:3d}%) {hit}")
    return "\n".join(lines)
