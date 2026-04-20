"""Body composition tracking tools.

Reads from the ``body_measurements`` table and syncs from the Renpho API.

``get_latest_weight``    — most recent measurement, all fields
``get_weight_history``   — measurements for the past N days
``sync_renpho``          — pull from Renpho API, insert new rows
``get_body_comp_trend``  — weight/fat/muscle trend with direction indicators
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

try:
    from health_mcp.notify_utils import send as notify_send
except ImportError:
    def notify_send(*a: Any, **kw: Any) -> None:  # type: ignore[misc]
        pass

from health_mcp.db import (
    get_body_measurements_for_range,
    get_connection,
    get_latest_body_measurement,
    init_db,
    insert_body_measurement,
)

# ---------------------------------------------------------------------------
# File-based "last notified" guard — persists across server restarts
# ---------------------------------------------------------------------------

def _notified_path() -> Path:
    return Path(os.environ.get(
        "RENPHO_NOTIFIED_PATH",
        str(Path.home() / "Documents" / "Health Helper" / "renpho_last_notified.txt"),
    ))


def _read_last_notified() -> str | None:
    try:
        return _notified_path().read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        return None


def _write_last_notified(key: str) -> None:
    p = _notified_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(key, encoding="utf-8")


def get_latest_weight(conn: sqlite3.Connection | None = None) -> str:
    """Return the most recent body composition measurement.

    Args:
        conn: Optional DB connection (injected by tests).

    Returns:
        Formatted string with all body comp fields.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    m = get_latest_body_measurement(_conn)
    if not m:
        return "No body measurements recorded yet. Run `sync_renpho` to pull from your scale."

    lines = [
        f"=== Latest Body Composition ({m['timestamp'][:10]}) ===",
        f"  Weight:            {m['weight_lbs']:.1f} lbs" if m["weight_lbs"] else "",
        f"  Body fat:          {m['body_fat_pct']:.1f}%" if m["body_fat_pct"] else "",
        (f"  Skeletal muscle:   {m['skeletal_muscle_pct']:.1f}%"
         + (f"  ({m['muscle_mass_lbs']:.1f} lbs)" if m["muscle_mass_lbs"] else "")) if m["skeletal_muscle_pct"] else "",
        f"  Visceral fat:      {m['visceral_fat']:.0f}" if m["visceral_fat"] else "",
        f"  Body water:        {m['body_water_pct']:.1f}%" if m["body_water_pct"] else "",
        f"  Bone mass:         {m['bone_mass_lbs']:.2f} lbs" if m["bone_mass_lbs"] else "",
        f"  Subcutaneous fat:  {m['subcutaneous_fat_pct']:.1f}%" if m["subcutaneous_fat_pct"] else "",
        f"  Protein:           {m['protein_pct']:.1f}%" if m["protein_pct"] else "",
        f"  BMR:               {m['bmr']:.0f} kcal/day" if m["bmr"] else "",
        f"  Metabolic age:     {m['metabolic_age']:.0f} yrs" if m["metabolic_age"] else "",
        f"  Source:            {m['source']}",
    ]
    return "\n".join(l for l in lines if l)


def get_weight_history(days: int = 30, conn: sqlite3.Connection | None = None) -> str:
    """Return body measurements for the past N days.

    Args:
        days: How many days of history to show (default 30).
        conn: Optional DB connection (injected by tests).

    Returns:
        Formatted table of measurements.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    rows = get_body_measurements_for_range(_conn, days)
    if not rows:
        return f"No body measurements in the past {days} day(s). Run `sync_renpho` to pull from your scale."

    lines = [f"=== Weight History (past {days} days) — {len(rows)} measurement(s) ===\n"]
    for m in rows:
        fat_str = f"  fat {m['body_fat_pct']:.1f}%" if m["body_fat_pct"] else ""
        muscle_str = f"  muscle {m['skeletal_muscle_pct']:.1f}%" if m["skeletal_muscle_pct"] else ""
        lines.append(
            f"  {m['timestamp'][:10]}  {m['weight_lbs']:.1f} lbs{fat_str}{muscle_str}"
            if m["weight_lbs"] else f"  {m['timestamp'][:10]}  (no weight)"
        )

    return "\n".join(lines)


def sync_renpho(days: int = 30, conn: sqlite3.Connection | None = None) -> str:
    """Pull body measurements from the Renpho API and save new ones to the DB.

    Skips measurements already in the database (deduplicated by Renpho timestamp).

    Args:
        days: How many days back to fetch from Renpho (default 30).
        conn: Optional DB connection (injected by tests).

    Returns:
        Summary string with count of new records inserted.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    try:
        from health_mcp.data.renpho import fetch_measurements
        measurements = fetch_measurements(days=days)
    except ValueError as e:
        return f"Configuration error: {e}"
    except Exception as e:
        return f"Renpho API error: {e}"

    inserted = 0
    skipped = 0
    newest_inserted: dict | None = None
    for m in measurements:
        ts = m.get("renpho_ts")

        # Explicit COUNT — catches ts=0 and ts=None separately from the exists check.
        # Measurements without a renpho_ts can't be reliably deduped, so we skip them
        # entirely (they're likely corrupted/partial Renpho records, not real weigh-ins).
        if ts is None:
            skipped += 1
            continue

        count = _conn.execute(
            "SELECT COUNT(*) FROM body_measurements WHERE renpho_ts = ?", (ts,)
        ).fetchone()[0]
        if count > 0:
            skipped += 1
            continue

        new_id = insert_body_measurement(
            _conn,
            timestamp=m["timestamp"],
            renpho_ts=ts,
            weight_lbs=m.get("weight_lbs"),
            body_fat_pct=m.get("body_fat_pct"),
            muscle_mass_lbs=m.get("muscle_mass_lbs"),
            visceral_fat=m.get("visceral_fat"),
            body_water_pct=m.get("body_water_pct"),
            bone_mass_lbs=m.get("bone_mass_lbs"),
            bmr=m.get("bmr"),
            metabolic_age=m.get("metabolic_age"),
            subcutaneous_fat_pct=m.get("subcutaneous_fat_pct"),
            skeletal_muscle_pct=m.get("skeletal_muscle_pct"),
            protein_pct=m.get("protein_pct"),
            source="renpho",
        )
        if new_id and newest_inserted is None:  # measurements are newest-first from Renpho
            newest_inserted = m
        if new_id:
            inserted += 1

    # One notification per sync call, gated on file-based per-measurement dedup
    if inserted > 0 and newest_inserted is not None:
        _send_weigh_in_notification(_conn, newest_inserted)

    return (
        f"Renpho sync complete (past {days} days).\n"
        f"  New measurements inserted: {inserted}\n"
        f"  Already in DB (skipped):   {skipped}\n"
        f"  Total fetched from API:    {inserted + skipped}"
    )


def _send_weigh_in_notification(conn: sqlite3.Connection, m: dict) -> None:
    ts = m.get("renpho_ts")
    if ts is None:
        return  # no stable key to dedup on — skip

    ts_key = str(ts)
    if _read_last_notified() == ts_key:
        return  # already notified for this exact measurement (survives restarts)

    weight = m.get("weight_lbs")
    bf = m.get("body_fat_pct")
    muscle = m.get("muscle_mass_lbs")
    vf = m.get("visceral_fat")

    # Use the measurement right before the one just inserted for the delta
    prev = conn.execute(
        "SELECT weight_lbs FROM body_measurements "
        "WHERE renpho_ts != ? ORDER BY timestamp DESC LIMIT 1",
        (ts,),
    ).fetchone()
    prev_weight = prev[0] if prev else None

    parts: list[str] = []
    if weight is not None:
        parts.append(f"⚖️ <b>Weigh-in</b> {weight:.1f} lbs")
    if bf is not None:
        parts.append(f"BF: {bf:.1f}%")
    if muscle is not None:
        parts.append(f"Muscle: {muscle:.1f} lbs")
    if vf is not None:
        parts.append(f"VF: {vf:.0f}")

    delta = ""
    if prev_weight is not None and weight is not None:
        diff = weight - prev_weight
        arrow = "📉" if diff < 0 else "📈"
        delta = f"\n{arrow} {abs(diff):.1f} lbs since last weigh-in"

    notify_send(" | ".join(parts) + delta)
    _write_last_notified(ts_key)  # write AFTER send so a crash before send doesn't silence it


def get_body_comp_trend(days: int = 90, conn: sqlite3.Connection | None = None) -> str:
    """Return weight, body fat %, and muscle mass trends over the past N days.

    Shows first vs latest measurement delta with direction indicators.

    Args:
        days: How many days to look back (default 90).
        conn: Optional DB connection (injected by tests).

    Returns:
        Formatted trend summary.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    rows = get_body_measurements_for_range(_conn, days)
    if len(rows) < 2:
        return (
            f"Need at least 2 measurements to show a trend (found {len(rows)} "
            f"in the past {days} days). Run `sync_renpho` to pull more data."
        )

    # rows are newest-first; earliest = rows[-1], latest = rows[0]
    earliest = rows[-1]
    latest = rows[0]

    def _trend(val_now: float | None, val_then: float | None, higher_is_better: bool = False) -> str:
        if val_now is None or val_then is None:
            return "  n/a"
        delta = val_now - val_then
        if abs(delta) < 0.2:
            arrow = "--"
        elif delta > 0:
            arrow = "up" if higher_is_better else "dn"
        else:
            arrow = "dn" if higher_is_better else "up"
        sign = "+" if delta >= 0 else ""
        return f"[{arrow}]  {sign}{delta:.1f}"

    lines = [
        f"=== Body Comp Trend  {earliest['timestamp'][:10]} -> {latest['timestamp'][:10]} ({len(rows)} measurements) ===\n",
        f"  {'Metric':<22}  {'Start':>8}  {'Latest':>8}  {'Change':>14}",
        f"  {'-'*22}  {'-'*8}  {'-'*8}  {'-'*14}",
    ]

    def _row(label: str, field: str, fmt: str, unit: str, higher_is_better: bool = False) -> str:
        v0 = earliest.get(field)
        v1 = latest.get(field)
        s0 = f"{v0:{fmt}}{unit}" if v0 is not None else "  n/a"
        s1 = f"{v1:{fmt}}{unit}" if v1 is not None else "  n/a"
        trend = _trend(v1, v0, higher_is_better)
        return f"  {label:<22}  {s0:>8}  {s1:>8}  {trend:>14}"

    lines.append(_row("Weight (lbs)", "weight_lbs", ".1f", " lbs"))
    lines.append(_row("Body fat (%)", "body_fat_pct", ".1f", "%"))
    lines.append(_row("Skeletal muscle (%)", "skeletal_muscle_pct", ".1f", "%", higher_is_better=True))
    lines.append(_row("Muscle mass (lbs)", "muscle_mass_lbs", ".1f", " lbs", higher_is_better=True))
    lines.append(_row("Visceral fat", "visceral_fat", ".0f", ""))
    lines.append(_row("Body water (%)", "body_water_pct", ".1f", "%", higher_is_better=True))
    lines.append(_row("BMR (kcal)", "bmr", ".0f", ""))
    lines.append(_row("Metabolic age", "metabolic_age", ".0f", " yrs"))

    return "\n".join(lines)
