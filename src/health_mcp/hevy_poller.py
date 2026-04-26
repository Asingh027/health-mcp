"""Background Hevy workout poller with PPL rotation tracking.

Spawned as a daemon thread when the MCP server starts. Every 15 minutes it
calls the Hevy API for the most recent workout. When a new workout appears it:

  1. Determines Push / Pull / Legs from the workout title.
  2. Advances ppl_state.md to the next split.
  3. Sends a Telegram notification via the notify package.

State files (configurable via env vars for testing):
  PPL_STATE_PATH      — path to ppl_state.md
  HEVY_LAST_SEEN_PATH — path to hevy_last_seen.txt (persists last workout ID)
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("health_mcp.hevy_poller")

try:
    from health_mcp.notify_utils import send as notify_send
except ImportError:
    def notify_send(*a: Any, **kw: Any) -> None:  # type: ignore[misc]
        pass

_POLL_INTERVAL = 15 * 60  # seconds
_KG_TO_LBS = 2.20462
_ROTATION = ["Push", "Pull", "Legs"]

_NEXT_EXERCISES: dict[str, str] = {
    "Push": (
        "• Chest Press 4×10 @ 80 lb\n"
        "• Chest Fly 3×10 @ 120 lb\n"
        "• Shoulder Press 3×10 @ 40 lb\n"
        "• Lat Raise 3×12 @ 80 lb\n"
        "• Tricep Ext 3×10 @ 10 lb\n"
        "• Rope Pushdown 3×10 @ 12.5 lb"
    ),
    "Pull": (
        "• Lat Pulldown 4×10 @ 82.5 lb\n"
        "• Seated Row 4×10 @ 72.5 lb\n"
        "• Face Pull 3×12 @ 47.5 lb\n"
        "• Rear Delt Fly 3×10 @ 95 lb\n"
        "• Hammer Curl 3×10 @ 32.5 lb"
    ),
    "Legs": (
        "• Leg Press 4×10 @ 225 lb\n"
        "• Leg Ext 4×12 @ 75 lb\n"
        "• Leg Curl 4×10 @ 85 lb\n"
        "• Hip Abduction 3×12 @ 120 lb\n"
        "• Calf Raise 4×15 @ 220 lb"
    ),
}


# ---------------------------------------------------------------------------
# File path helpers (overridable via env for tests)
# ---------------------------------------------------------------------------

def _ppl_state_path() -> Path:
    return Path(os.environ.get(
        "PPL_STATE_PATH",
        str(Path.home() / "Documents" / "Health Helper" / "ppl_state.md"),
    ))


def _last_seen_path() -> Path:
    return Path(os.environ.get(
        "HEVY_LAST_SEEN_PATH",
        str(Path.home() / "Documents" / "Health Helper" / "hevy_last_seen.txt"),
    ))


# ---------------------------------------------------------------------------
# Last-seen workout ID (persisted across server restarts)
# ---------------------------------------------------------------------------

def _read_last_seen() -> str | None:
    try:
        text = _last_seen_path().read_text(encoding="utf-8").strip()
        return text or None
    except FileNotFoundError:
        return None


def _write_last_seen(workout_id: str) -> None:
    p = _last_seen_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(workout_id, encoding="utf-8")


# ---------------------------------------------------------------------------
# PPL state file
# ---------------------------------------------------------------------------

def _read_ppl_state() -> tuple[str | None, str | None]:
    """Return (next_session, last_completed_line) from ppl_state.md."""
    try:
        text = _ppl_state_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, None

    next_m = re.search(r"Next session:\s+\*\*(\w+)\*\*", text)
    last_m = re.search(r"Last completed:\s+(.+)", text)
    return (
        next_m.group(1) if next_m else None,
        last_m.group(1).strip() if last_m else None,
    )


def _write_ppl_state(next_session: str, completed_label: str) -> None:
    """Update Next session and Last completed lines in ppl_state.md."""
    p = _ppl_state_path()
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = (
            "# PPL Rotation State\n\n"
            "Next session: **Push**\n"
            "Last completed: —\n\n"
            "Rotation: Push → Pull → Legs → Push → Pull → Legs → ...\n"
        )

    text = re.sub(
        r"Next session:\s+\*\*\w+\*\*",
        f"Next session: **{next_session}**",
        text,
    )
    text = re.sub(
        r"Last completed:\s+.+",
        f"Last completed: {completed_label}",
        text,
    )
    p.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# PPL logic (pure functions — easy to test)
# ---------------------------------------------------------------------------

def determine_split(workout_title: str, fallback: str | None = None) -> str | None:
    """Return Push / Pull / Legs inferred from the workout title.

    Falls back to *fallback* (the scheduled split) if title is ambiguous.
    """
    title_lower = workout_title.lower()
    for split in _ROTATION:
        if split.lower() in title_lower:
            return split
    return fallback


def advance_rotation(completed: str) -> str:
    """Return the split that follows *completed* in the rotation."""
    try:
        idx = _ROTATION.index(completed)
    except ValueError:
        idx = -1
    return _ROTATION[(idx + 1) % len(_ROTATION)]


# ---------------------------------------------------------------------------
# Notification formatting (pure functions)
# ---------------------------------------------------------------------------

def format_duration(start_iso: str, end_iso: str) -> str:
    try:
        start = datetime.fromisoformat(start_iso)
        end = datetime.fromisoformat(end_iso)
        minutes = int((end - start).total_seconds() / 60)
        return f"{minutes} min"
    except Exception:
        return "?"


def format_top_exercises(exercises: list[dict]) -> str:
    """Return a bullet-list summary of the top exercises from a Hevy workout."""
    lines = []
    for ex in exercises[:5]:
        title = ex.get("title", "Unknown")
        sets = ex.get("sets", [])
        normal = [s for s in sets if s.get("set_type") in ("normal", None)]
        if not normal:
            normal = [s for s in sets if s.get("weight_kg")]
        if not normal:
            continue
        weight_kg = normal[0].get("weight_kg")
        reps = normal[0].get("reps", "?")
        n = len(normal)
        weight_str = f"{weight_kg * _KG_TO_LBS:.1f} lb" if weight_kg else "BW"
        lines.append(f"• {title}: {n}×{reps} @ {weight_str}")
    return "\n".join(lines) if lines else "(no exercise data)"


# ---------------------------------------------------------------------------
# New-workout handler
# ---------------------------------------------------------------------------

def _handle_new_workout(workout: dict) -> None:
    title = workout.get("title", "Workout")
    start = workout.get("start_time", "")
    end = workout.get("end_time", "")
    exercises = workout.get("exercises", [])

    duration = format_duration(start, end) if start and end else "?"
    top_ex = format_top_exercises(exercises)

    next_session_before, _ = _read_ppl_state()
    completed = determine_split(title, fallback=next_session_before)

    if completed and completed in _ROTATION:
        next_up = advance_rotation(completed)
        date_str = datetime.now().strftime("%Y-%m-%d")
        try:
            _write_ppl_state(next_up, f"{date_str} — {completed}")
            logger.info("PPL state: %s → %s", completed, next_up)
        except Exception as exc:
            logger.warning("ppl_state.md update failed: %s", exc)
        next_section = f"\n\nNext up: <b>{next_up}</b>\n{_NEXT_EXERCISES[next_up]}"
    else:
        logger.warning("Unknown PPL split for workout %r", title)
        next_section = ""

    msg = f"💪 <b>{title} Complete</b> ({duration})\n{top_ex}{next_section}"
    notify_send(msg)
    logger.info("Hevy notification sent for %r", title)


# ---------------------------------------------------------------------------
# Poll loop
# ---------------------------------------------------------------------------

def _poll_once(state: dict) -> None:
    """Single Hevy API poll. Mutates state['last_id'] on change."""
    try:
        import requests  # noqa: PLC0415 — lazy so server still starts without requests
    except ImportError:
        logger.error("requests not installed — Hevy poller disabled")
        return

    api_key = os.environ.get("HEVY_API_KEY", "")
    if not api_key:
        logger.error("HEVY_API_KEY not set — Hevy poller disabled")
        return
    try:
        resp = requests.get(
            "https://api.hevyapp.com/v1/workouts",
            headers={"api-key": api_key},
            params={"page": 1, "pageSize": 1},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.debug("Hevy poll failed: %s", exc)
        return

    workouts = data.get("workouts", [])
    if not workouts:
        return

    workout = workouts[0]
    workout_id = str(workout.get("id", ""))
    last_id = state.get("last_id")

    if last_id is None:
        # First poll after cold start — record current latest, don't notify
        state["last_id"] = workout_id
        _write_last_seen(workout_id)
        logger.info("Hevy poller init: latest workout=%s", workout_id)
        return

    if workout_id == last_id:
        return  # no new workout

    logger.info("New Hevy workout: %s (prev: %s)", workout_id, last_id)
    state["last_id"] = workout_id
    _write_last_seen(workout_id)
    _handle_new_workout(workout)


def start_poller(interval: int = _POLL_INTERVAL) -> None:
    """Blocking poll loop — run this in a daemon thread."""
    state: dict = {"last_id": _read_last_seen()}
    logger.info(
        "Hevy poller started (interval=%ds, resuming from %s)",
        interval,
        state["last_id"] or "cold",
    )
    while True:
        _poll_once(state)
        time.sleep(interval)
