"""Push notification tools — daily macro summary, grocery list, weekly body comp."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from health_mcp.db import get_connection, get_current_targets, get_water_today, init_db

try:
    from health_mcp.notify_utils import send as notify_send
except ImportError:
    def notify_send(text: str) -> bool:  # type: ignore[misc]
        return False


def send_daily_macro_summary(conn: sqlite3.Connection | None = None) -> str:
    """Generate today's macro summary and push it to Telegram.

    Also returns the message text so Claude can display it inline.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    today = datetime.now().strftime("%Y-%m-%d")

    row = _conn.execute(
        "SELECT COALESCE(SUM(kcal), 0), COALESCE(SUM(protein), 0), COUNT(*) "
        "FROM meals WHERE date(timestamp) = ?",
        (today,),
    ).fetchone()
    total_kcal = row[0] or 0.0
    total_protein = row[1] or 0.0
    meal_count = row[2] or 0

    targets = get_current_targets(_conn) or {}
    kcal_target = targets.get("kcal_target") or 2200
    protein_target = targets.get("protein_target") or 220
    water_target_oz = (targets.get("water_gallons_target") or 1.5) * 128.0

    kcal_pct = total_kcal / kcal_target * 100 if kcal_target else 0
    protein_pct = total_protein / protein_target * 100 if protein_target else 0
    total_water_oz = get_water_today(_conn)
    water_pct = min(100, total_water_oz / water_target_oz * 100) if water_target_oz else 0

    kcal_status = "✅" if total_kcal <= kcal_target else "⚠️ OVER"
    protein_status = "✅" if total_protein >= protein_target else "⚠️ SHORT"
    water_status = "✅" if total_water_oz >= water_target_oz else f"({water_target_oz - total_water_oz:.0f} oz to go)"

    msg = (
        f"🍽️ <b>Daily Macros — {today}</b>\n"
        f"Calories: {total_kcal:,.0f} / {kcal_target:,.0f} ({kcal_pct:.0f}%) {kcal_status}\n"
        f"Protein: {total_protein:.0f}g / {protein_target:.0f}g ({protein_pct:.0f}%) {protein_status}\n"
        f"💧 Water: {total_water_oz:.0f} / {water_target_oz:.0f} oz ({water_pct:.0f}%) {water_status}\n"
        f"Meals logged: {meal_count}"
    )
    notify_send(msg)
    return msg


def send_grocery_list_telegram(conn: sqlite3.Connection | None = None) -> str:
    """Format the current grocery list and push it to Telegram.

    Returns the message text so Claude can confirm inline.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    rows = _conn.execute(
        "SELECT item, category, quantity, notes "
        "FROM grocery_items WHERE checked = 0 ORDER BY category, item"
    ).fetchall()

    if not rows:
        msg = "🛒 <b>Grocery List</b>\nEmpty — nothing to buy!"
    else:
        by_cat: dict[str, list[tuple]] = {}
        for item, cat, qty, notes in rows:
            by_cat.setdefault(cat, []).append((item, qty, notes))

        _CAT_ORDER = ["produce", "protein", "dairy", "pantry", "supplements", "other"]
        lines: list[str] = ["🛒 <b>Grocery List</b>\n"]
        for cat in _CAT_ORDER:
            if cat not in by_cat:
                continue
            lines.append(f"<b>{cat.upper()}</b>")
            for item, qty, notes in by_cat[cat]:
                line = f"  • {item}"
                if qty:
                    line += f" ({qty})"
                if notes:
                    line += f" — {notes}"
                lines.append(line)
            lines.append("")

        msg = "\n".join(lines).rstrip()

    notify_send(msg)
    return msg


def send_weekly_body_comp(conn: sqlite3.Connection | None = None) -> str:
    """Compare this week's vs last week's body composition and push to Telegram.

    Returns the message text so Claude can display it inline.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    now = datetime.now()
    week_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    two_weeks_ago = (now - timedelta(days=14)).strftime("%Y-%m-%d")

    this_week = _conn.execute(
        "SELECT weight_lbs, body_fat_pct, muscle_mass_lbs, visceral_fat "
        "FROM body_measurements WHERE date(timestamp) >= ? "
        "ORDER BY timestamp DESC LIMIT 1",
        (week_ago,),
    ).fetchone()

    if not this_week:
        return "No body comp data in the past 7 days — run sync_renpho_tool first."

    last_week = _conn.execute(
        "SELECT weight_lbs, body_fat_pct, muscle_mass_lbs, visceral_fat "
        "FROM body_measurements "
        "WHERE date(timestamp) >= ? AND date(timestamp) < ? "
        "ORDER BY timestamp DESC LIMIT 1",
        (two_weeks_ago, week_ago),
    ).fetchone()

    w, bf, m, vf = this_week

    def _delta(curr: float | None, prev: float | None, unit: str, fewer_is_better: bool = False) -> str:
        if curr is None:
            return "N/A"
        if prev is None:
            return f"{curr:.1f}{unit}"
        diff = curr - prev
        good = (diff < 0) if fewer_is_better else (diff > 0)
        arrow = "📉" if diff < 0 else "📈"
        color = arrow if good else arrow  # arrow already encodes direction; keep it simple
        return f"{curr:.1f}{unit} ({color} {diff:+.1f})"

    lines = [f"📊 <b>Weekly Body Comp — {now.strftime('%Y-%m-%d')}</b>\n"]
    if last_week:
        pw, pbf, pm, pvf = last_week
        lines.append(f"Weight:  {_delta(w,  pw,  ' lbs', fewer_is_better=True)}")
        lines.append(f"BF:      {_delta(bf, pbf, '%',    fewer_is_better=True)}")
        lines.append(f"Muscle:  {_delta(m,  pm,  ' lbs')}")
        lines.append(f"VF:      {_delta(vf, pvf, '',     fewer_is_better=True)}")
    else:
        bf_str = f"{bf:.1f}%" if bf is not None else "N/A"
        m_str = f"{m:.1f} lbs" if m is not None else "N/A"
        vf_str = f"{vf:.0f}" if vf is not None else "N/A"
        lines.append(f"Weight: {w:.1f} lbs | BF: {bf_str} | Muscle: {m_str} | VF: {vf_str}")
        lines.append("(No prior-week data for comparison)")

    msg = "\n".join(lines)
    notify_send(msg)
    return msg
