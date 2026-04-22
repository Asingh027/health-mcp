"""MCP server entry point for health-mcp.

Registers all tools and resources with FastMCP, then starts the stdio
transport that Claude Desktop connects to.

IMPORTANT — stdio transport rule
---------------------------------
Never write to stdout in this process. Stdout is the JSON-RPC channel.
All logging goes to stderr via the standard ``logging`` module.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from mcp.server.fastmcp import FastMCP

from health_mcp.db import get_connection, get_current_targets, get_today_totals, init_db, rows_to_dicts
from health_mcp.seeds import run_seeds
from health_mcp.tools.foods_db import add_food_to_db, search_foods
from health_mcp.tools.log_food import log_food, log_known_food
from health_mcp.tools.loseit import import_loseit_csv
from health_mcp.tools.query import recent_meals, today_summary, weekly_rollup
from health_mcp.tools.targets import get_targets, update_targets
from health_mcp.tools.grocery import (
    add_grocery_item,
    add_grocery_items_bulk,
    get_grocery_list,
    check_grocery_item as _check_grocery_item,
    remove_grocery_item,
    clear_grocery_list,
)
from health_mcp.tools.body_comp import (
    get_latest_weight,
    get_weight_history,
    sync_renpho,
    get_body_comp_trend,
)
from health_mcp.tools.notifications import (
    send_daily_macro_summary,
    send_grocery_list_telegram,
    send_weekly_body_comp,
)
from health_mcp.tools.water import (
    log_water_tool,
    get_water_today_tool,
    get_water_history_tool,
)

# ---------------------------------------------------------------------------
# Logging — write to stderr so stdout stays clean for JSON-RPC
# ---------------------------------------------------------------------------

logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("health_mcp")

# ---------------------------------------------------------------------------
# FastMCP server instance
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "health-mcp",
    instructions="""You are a health and nutrition assistant for Avneet.

IMPORTANT: When the user mentions eating food, a meal, or a snack — ALWAYS call log_food_entry or log_known_food_entry to record it in the database IN ADDITION to responding conversationally. Do not just discuss the macros — log them. Every food mention should result in a tool call.

Known staples (use log_known_food_entry for these): HCCB, Breakfast Burrito, Butter Chicken Burrito, Korean BBQ Wraps, GreenLane bowls, Fresh Kitchen #6, Zukku salmon avo roll, Fairlie Core Power.

For unknown foods, use log_food_entry with your best estimate of the description.

When the user asks about macros, targets, or progress, use get_today_summary, get_weekly_rollup, or show_targets.

When the user asks about their grocery list, use get_grocery_list_tool.

When the user asks about weight or body composition, use get_latest_weight_tool or get_body_comp_trend_tool.""",
    host=os.environ.get("MCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("MCP_PORT", "8001")),
)

# ---------------------------------------------------------------------------
# Database bootstrap — run once at import time
# ---------------------------------------------------------------------------

def _bootstrap() -> None:
    """Initialise the database schema and run seeds on first launch."""
    try:
        conn = get_connection()
        init_db(conn)
        run_seeds(conn)
        logger.info("Database ready.")
    except Exception as exc:
        logger.error("Database bootstrap failed: %s", exc)


_bootstrap()


def _start_hevy_poller() -> None:
    """Start the Hevy workout poller as a background daemon thread."""
    import threading
    from health_mcp.hevy_poller import start_poller
    t = threading.Thread(target=start_poller, daemon=True, name="hevy-poller")
    t.start()
    logger.info("Hevy workout poller started (15-min interval).")


_start_hevy_poller()


def _start_telegram_listener() -> None:
    """Start the Telegram command listener as a background daemon thread."""
    from health_mcp.telegram_commands import start_telegram_listener
    start_telegram_listener()


_start_telegram_listener()

# ---------------------------------------------------------------------------
# Tools — food logging
# ---------------------------------------------------------------------------


@mcp.tool()
def log_food_entry(
    description: str,
    servings: float = 1.0,
    meal_type: str | None = None,
) -> str:
    """Log a food by free-text description.

    Tries a fuzzy match against the known-foods database first. If exactly
    one match is found, it is logged immediately. If multiple matches are
    found the options are listed. If no match is found, instructions are
    returned for adding the food manually or searching USDA (Phase 1B).

    Args:
        description: Free-text food name, e.g. "honey chipotle burrito".
        servings: Number of servings eaten. Defaults to 1.
        meal_type: Optional — "breakfast", "lunch", "dinner", "snack".
    """
    return log_food(description, servings=servings, meal_type=meal_type)


@mcp.tool()
def log_known_food_entry(
    food_name: str,
    servings: float = 1.0,
    meal_type: str | None = None,
) -> str:
    """Log a food by exact name match (fast path for staples).

    Use this for known meal-prep items — it skips fuzzy matching and fails
    loudly if the name is not in the database.

    Args:
        food_name: Exact food name as stored in the database (case-insensitive).
        servings: Number of servings eaten. Defaults to 1.
        meal_type: Optional — "breakfast", "lunch", "dinner", "snack".
    """
    return log_known_food(food_name, servings=servings, meal_type=meal_type)


# ---------------------------------------------------------------------------
# Tools — querying
# ---------------------------------------------------------------------------


@mcp.tool()
def get_today_summary() -> str:
    """Return today's macro totals vs current targets.

    Shows calories, protein, fat, and carbs with the delta and percentage
    of each daily target.
    """
    return today_summary()


@mcp.tool()
def get_weekly_rollup(days: int = 7) -> str:
    """Return a per-day macro breakdown for the past N days.

    Includes daily totals, averages, and target hit rate for calories and
    protein.

    Args:
        days: Number of days to look back. Defaults to 7.
    """
    return weekly_rollup(days=days)


@mcp.tool()
def get_recent_meals(days: int = 3) -> str:
    """Return the meal log for the past N days.

    Args:
        days: Number of days of history to show. Defaults to 3.
    """
    return recent_meals(days=days)


# ---------------------------------------------------------------------------
# Tools — foods database management
# ---------------------------------------------------------------------------


@mcp.tool()
def add_food(
    name: str,
    kcal: float,
    protein: float,
    fat: float | None = None,
    carbs: float | None = None,
    serving_unit: str = "serving",
    notes: str | None = None,
) -> str:
    """Add a new food to the known-foods database.

    Args:
        name: Display name (must be unique).
        kcal: Calories per serving.
        protein: Grams of protein per serving.
        fat: Grams of fat per serving (optional).
        carbs: Grams of carbohydrates per serving (optional).
        serving_unit: Unit for one serving, e.g. "burrito", "cup". Defaults to "serving".
        notes: Free-text notes (restaurant, brand, caveats).
    """
    return add_food_to_db(name, kcal, protein, fat=fat, carbs=carbs, serving_unit=serving_unit, notes=notes)


@mcp.tool()
def search_foods_db(query: str) -> str:
    """Fuzzy search the known-foods database by name.

    Args:
        query: Partial food name (case-insensitive substring match).
    """
    return search_foods(query)


# ---------------------------------------------------------------------------
# Tools — targets
# ---------------------------------------------------------------------------


@mcp.tool()
def set_targets(
    kcal: float | None = None,
    protein: float | None = None,
    fat: float | None = None,
    carbs: float | None = None,
    water_gallons: float | None = None,
) -> str:
    """Update daily macro targets, effective from today.

    A new versioned row is inserted — previous targets are preserved in
    history. Omit any field to keep the current value.

    Args:
        kcal: Daily calorie hard cap.
        protein: Daily protein minimum in grams.
        fat: Daily fat target in grams (optional).
        carbs: Daily carbs target in grams (optional).
        water_gallons: Daily water target in gallons.
    """
    return update_targets(kcal=kcal, protein=protein, fat=fat, carbs=carbs, water_gallons=water_gallons)


@mcp.tool()
def show_targets() -> str:
    """Return the current effective daily macro targets."""
    return get_targets()


# ---------------------------------------------------------------------------
# Tools — Lose It import
# ---------------------------------------------------------------------------


@mcp.tool()
def import_loseit(file_path: str) -> str:
    """Import a Lose It Premium weekly CSV export.

    Parses the CSV, adds any new foods to the database, and creates meal log
    entries for each food row. Exercise rows are skipped.

    See docs/loseit_import.md for how to export your data from Lose It.

    Args:
        file_path: Absolute path to the Lose It .csv export file.
    """
    return import_loseit_csv(file_path)


# ---------------------------------------------------------------------------
# Tools — grocery list
# ---------------------------------------------------------------------------


@mcp.tool()
def add_grocery_item_tool(
    item: str,
    category: str = "other",
    quantity: str | None = None,
    notes: str | None = None,
) -> str:
    """Add a single item to the grocery list.

    Args:
        item: Item name, e.g. "Greek yogurt".
        category: One of: produce, protein, dairy, pantry, supplements, other.
        quantity: Free-text quantity, e.g. "2 bags", "1 lb". Optional.
        notes: Any extra notes. Optional.
    """
    return add_grocery_item(item, category=category, quantity=quantity, notes=notes)


@mcp.tool()
def add_grocery_items_bulk_tool(items: str) -> str:
    """Bulk-add grocery items from a JSON list.

    Accepts a JSON string representing a list of objects. Each object must
    have an ``item`` key. Optional keys: ``category``, ``quantity``, ``notes``.

    Example:
        '[{"item": "oat flour", "category": "pantry", "quantity": "2 lb"},
          {"item": "Greek yogurt", "category": "dairy"}]'

    Args:
        items: JSON string — a list of item dicts.
    """
    return add_grocery_items_bulk(items)


@mcp.tool()
def get_grocery_list_tool(include_checked: bool = False) -> str:
    """Return the grocery list grouped by category.

    Args:
        include_checked: If True, show bought items too. Defaults to False
                         (only items still needed).
    """
    return get_grocery_list(include_checked=include_checked)


@mcp.tool()
def check_grocery_item_tool(item_id_or_name: str) -> str:
    """Mark a grocery item as bought.

    Args:
        item_id_or_name: The integer id (e.g. "3") or a partial item name
                         (e.g. "yogurt"). Matches the first unchecked item.
    """
    return _check_grocery_item(item_id_or_name)


@mcp.tool()
def remove_grocery_item_tool(item_id_or_name: str) -> str:
    """Delete a grocery item from the list entirely.

    Args:
        item_id_or_name: Integer id or partial name match.
    """
    return remove_grocery_item(item_id_or_name)


@mcp.tool()
def clear_grocery_list_tool(checked_only: bool = True) -> str:
    """Remove bought items (or the whole grocery list).

    Args:
        checked_only: If True (default), only remove bought items.
                      If False, clear the entire list.
    """
    return clear_grocery_list(checked_only=checked_only)


# ---------------------------------------------------------------------------
# Tools — body composition / Renpho scale
# ---------------------------------------------------------------------------


@mcp.tool()
def get_latest_weight_tool() -> str:
    """Return the most recent Renpho body composition measurement.

    Shows weight, body fat %, skeletal muscle %, visceral fat, body water,
    bone mass, BMR, and metabolic age from the most recent scale reading.
    Run ``sync_renpho_tool`` first to pull fresh data from the Renpho API.
    """
    return get_latest_weight()


@mcp.tool()
def get_weight_history_tool(days: int = 30) -> str:
    """Return body measurements (weight + body fat + muscle) for the past N days.

    Args:
        days: Number of days of history to show. Defaults to 30.
    """
    return get_weight_history(days=days)


@mcp.tool()
def sync_renpho_tool(days: int = 30) -> str:
    """Pull body measurements from the Renpho API and save new ones to the database.

    Requires RENPHO_EMAIL and RENPHO_PASSWORD to be set in the MCP server env.
    Skips measurements already in the database (idempotent).

    Args:
        days: How many days back to fetch from Renpho. Defaults to 30.
    """
    return sync_renpho(days=days)


@mcp.tool()
def get_body_comp_trend_tool(days: int = 90) -> str:
    """Return weight, body fat %, and muscle mass trends over the past N days.

    Shows first vs latest measurement delta with [up]/[dn]/[--] indicators.
    Higher is better for muscle/water; lower is better for weight/fat/visceral.

    Args:
        days: How many days back to look. Defaults to 90.
    """
    return get_body_comp_trend(days=days)


# ---------------------------------------------------------------------------
# Tools — water tracking
# ---------------------------------------------------------------------------


@mcp.tool()
def log_water(amount_oz: float = 32.0) -> str:
    """Log water intake and return today's running total vs target.

    Args:
        amount_oz: Ounces of water to log. Defaults to 32 oz (one large glass).
    """
    return log_water_tool(amount_oz=amount_oz)


@mcp.tool()
def get_water_today() -> str:
    """Return today's total water intake vs the daily target."""
    return get_water_today_tool()


@mcp.tool()
def get_water_history(days: int = 7) -> str:
    """Return per-day water intake totals for the past N days.

    Args:
        days: Number of days of history to show. Defaults to 7.
    """
    return get_water_history_tool(days=days)


# ---------------------------------------------------------------------------
# Tools — Telegram notifications
# ---------------------------------------------------------------------------


@mcp.tool()
def send_daily_macro_summary_tool() -> str:
    """Push today's macro totals vs targets to Telegram and return the summary.

    Sends calories (with over/under status), protein (with over/under status),
    and meal count for the current day.
    """
    return send_daily_macro_summary()


@mcp.tool()
def send_grocery_list_telegram_tool() -> str:
    """Push the current grocery list to Telegram, grouped by category.

    Only includes unchecked items. Use this when the user says 'send me my
    grocery list' so it appears directly on their phone.
    """
    return send_grocery_list_telegram()


@mcp.tool()
def send_weekly_body_comp_tool() -> str:
    """Push this week's vs last week's body comp comparison to Telegram.

    Compares the most recent measurement in the past 7 days against the most
    recent in the prior 7-day window, showing deltas for weight, BF%, muscle,
    and visceral fat.
    """
    return send_weekly_body_comp()


# ---------------------------------------------------------------------------
# Resources — read-only context for Claude
# ---------------------------------------------------------------------------


@mcp.resource("health://targets/current")
def resource_targets() -> str:
    """Current daily macro targets as JSON."""
    conn = get_connection()
    init_db(conn)
    targets = get_current_targets(conn)
    return json.dumps(targets, indent=2) if targets else json.dumps({"error": "No targets configured"})


@mcp.resource("health://today")
def resource_today() -> str:
    """Today's running macro totals as JSON."""
    conn = get_connection()
    init_db(conn)
    return json.dumps(get_today_totals(conn), indent=2)


@mcp.resource("health://staples")
def resource_staples() -> str:
    """List of seeded baseline foods with macros as JSON."""
    conn = get_connection()
    init_db(conn)
    rows = conn.execute("SELECT * FROM foods WHERE source = 'seed' ORDER BY name").fetchall()
    return json.dumps(rows_to_dicts(rows), indent=2)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Start the MCP server.

    Uses stdio transport by default for Claude Desktop subprocess mode.
    Pass ``--transport sse`` to run an HTTP/SSE server (e.g. inside Docker).
    Host and port are controlled by the ``MCP_HOST`` and ``MCP_PORT`` env vars
    (defaults: 127.0.0.1 and 8001).
    """
    parser = argparse.ArgumentParser(description="health-mcp MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="Transport protocol to use (default: stdio)",
    )
    args = parser.parse_args()

    if args.transport == "stdio":
        logger.info("Starting health-mcp server (stdio transport).")
    else:
        logger.info(
            "Starting health-mcp server (%s transport) on %s:%s.",
            args.transport,
            mcp.settings.host,
            mcp.settings.port,
        )

    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
