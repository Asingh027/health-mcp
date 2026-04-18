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
from health_mcp.tools.positions import (
    add_position,
    update_position,
    sell_position,
    get_positions_list,
    get_portfolio_summary,
    get_position_history,
    remove_position,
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
    instructions=(
        "Personal health and macro tracking server for Avneet. "
        "Use the tools here to log food, query daily macros, manage the known-foods "
        "database, update targets, and import Lose It CSV exports. "
        "This server pairs with the Hevy MCP server for cross-domain health + workout queries."
    ),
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
# Tools — portfolio / position tracking
# ---------------------------------------------------------------------------


@mcp.tool()
def add_position_tool(
    ticker: str,
    shares: float,
    cost_basis: float,
    account: str = "schwab",
    date_acquired: str | None = None,
    notes: str | None = None,
) -> str:
    """Add a new holding or accumulate shares in an existing position.

    If the ticker already exists in this account, shares are added and the
    cost basis is recalculated as a weighted average.

    Args:
        ticker: Stock ticker symbol (e.g. "AMZN").
        shares: Number of shares to add.
        cost_basis: Price per share paid.
        account: Brokerage account label. Defaults to "schwab".
        date_acquired: Optional acquisition date (e.g. "2024-03-15").
        notes: Free-text notes (lot details, strategy, etc.).
    """
    return add_position(ticker, shares, cost_basis, account=account,
                        date_acquired=date_acquired, notes=notes)


@mcp.tool()
def update_position_tool(
    ticker: str,
    shares: float | None = None,
    cost_basis: float | None = None,
    account: str = "schwab",
    notes: str | None = None,
) -> str:
    """Directly overwrite position shares and/or cost basis (for corrections).

    This is a hard set — not weighted-average accumulation. Use
    ``add_position_tool`` for normal buys.

    Args:
        ticker: Stock ticker symbol.
        shares: New share count (omit to keep current).
        cost_basis: New cost basis per share (omit to keep current).
        account: Brokerage account. Defaults to "schwab".
        notes: Optional notes update.
    """
    return update_position(ticker, shares=shares, cost_basis=cost_basis,
                           account=account, notes=notes)


@mcp.tool()
def sell_position_tool(
    ticker: str,
    shares: float,
    price: float,
    account: str = "schwab",
    notes: str | None = None,
) -> str:
    """Record a sale, reduce share count, and calculate realized P&L.

    If all remaining shares are sold the position is closed and deleted.

    Args:
        ticker: Stock ticker symbol.
        shares: Number of shares sold.
        price: Sale price per share.
        account: Brokerage account. Defaults to "schwab".
        notes: Optional notes (e.g. "took profit before earnings").
    """
    return sell_position(ticker, shares, price, account=account, notes=notes)


@mcp.tool()
def get_positions_tool(account: str | None = None) -> str:
    """Return all holdings with shares, cost basis, and allocation %.

    Live prices are not shown here — call get_stock_latest_quote (alpaca-mcp)
    for current prices to compute unrealized P&L.

    Args:
        account: Optional filter (e.g. "schwab", "alpaca"). Omit for all accounts.
    """
    return get_positions_list(account=account)


@mcp.tool()
def get_portfolio_summary_tool(account: str | None = None) -> str:
    """Return cost-basis portfolio overview with allocation percentages.

    Args:
        account: Optional account filter. Omit for all accounts.
    """
    return get_portfolio_summary(account=account)


@mcp.tool()
def get_position_history_tool(
    ticker: str | None = None,
    account: str | None = None,
    days: int = 30,
) -> str:
    """Return the position transaction log (buys, sells, corrections).

    Args:
        ticker: Filter by ticker (optional).
        account: Filter by account (optional).
        days: How many days back to look. Defaults to 30.
    """
    return get_position_history(ticker=ticker, account=account, days=days)


@mcp.tool()
def remove_position_tool(ticker: str, account: str = "schwab") -> str:
    """Delete a position entirely (for data corrections, not real sells).

    Use ``sell_position_tool`` for actual sales. This is only for removing
    erroneous entries.

    Args:
        ticker: Stock ticker symbol.
        account: Brokerage account. Defaults to "schwab".
    """
    return remove_position(ticker, account=account)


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
