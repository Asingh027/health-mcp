"""Portfolio and position tracking tools.

Positions are stored in the ``positions`` table with a unique constraint on
(ticker, account). Every change is logged to ``position_history``.

Prices are NOT fetched automatically — this is cost-basis-only tracking.
Claude can look up live prices via alpaca-mcp or web search and compute P&L.

``add_position``          — add/accumulate a holding with weighted-avg cost basis
``update_position``       — direct overwrite for corrections
``sell_position``         — reduce shares, calculate realized P&L
``get_positions``         — list all holdings
``get_portfolio_summary`` — cost-basis allocation overview
``get_position_history``  — transaction log
``remove_position``       — delete entirely (for corrections)
"""

from __future__ import annotations

import sqlite3

from health_mcp.db import (
    delete_position,
    get_connection,
    get_position,
    get_position_history_rows,
    get_positions,
    init_db,
    sell_position_shares,
    update_position_direct,
    upsert_position,
)


def add_position(
    ticker: str,
    shares: float,
    cost_basis: float,
    account: str = "schwab",
    date_acquired: str | None = None,
    notes: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Add a new holding or accumulate shares in an existing position.

    If the ticker already exists for this account, shares are added and cost
    basis is recalculated as a weighted average. A position_history row is
    always inserted.

    Args:
        ticker: Stock ticker symbol (case-insensitive, stored uppercase).
        shares: Number of shares to add.
        cost_basis: Price per share paid.
        account: Brokerage account label. Defaults to "schwab".
        date_acquired: Optional acquisition date string (e.g. "2024-03-15").
        notes: Free-text notes (lot details, strategy, etc.).
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation string with position summary.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    position_id, created = upsert_position(
        _conn,
        ticker=ticker,
        shares=shares,
        cost_basis=cost_basis,
        account=account,
        date_acquired=date_acquired,
        notes=notes,
        action="buy",
    )

    pos = get_position(_conn, ticker, account)
    action_str = "Created new position" if created else "Added to existing position"
    total_cost = pos["shares"] * pos["cost_basis"]

    return (
        f"{action_str}: {pos['ticker']} ({account})\n"
        f"  Shares:        {pos['shares']:.4f}\n"
        f"  Avg cost basis: ${pos['cost_basis']:.2f}/share\n"
        f"  Total cost:    ${total_cost:,.2f}\n"
        f"  (position id {position_id})"
    )


def update_position(
    ticker: str,
    shares: float | None = None,
    cost_basis: float | None = None,
    account: str = "schwab",
    notes: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Directly overwrite position shares and/or cost basis (for corrections).

    This does NOT apply weighted-average logic — it is a hard set. Use
    ``add_position`` for normal accumulation.

    Args:
        ticker: Stock ticker symbol.
        shares: New share count (optional — leave None to keep current).
        cost_basis: New cost basis per share (optional).
        account: Brokerage account label. Defaults to "schwab".
        notes: Optional notes to update.
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation string or "not found" message.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    found = update_position_direct(
        _conn, ticker=ticker, account=account, shares=shares, cost_basis=cost_basis, notes=notes
    )
    if not found:
        return f"{ticker.upper()} not found in account '{account}'. Use `add_position` to create it."

    pos = get_position(_conn, ticker, account)
    total_cost = pos["shares"] * pos["cost_basis"]
    return (
        f"Updated {pos['ticker']} ({account}):\n"
        f"  Shares:        {pos['shares']:.4f}\n"
        f"  Avg cost basis: ${pos['cost_basis']:.2f}/share\n"
        f"  Total cost:    ${total_cost:,.2f}"
    )


def sell_position(
    ticker: str,
    shares: float,
    price: float,
    account: str = "schwab",
    notes: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Record a sale, reduce share count, and return realized P&L.

    If all remaining shares are sold the position is deleted.

    Args:
        ticker: Stock ticker symbol.
        shares: Number of shares sold.
        price: Sale price per share.
        account: Brokerage account. Defaults to "schwab".
        notes: Optional notes (e.g. "took profit before earnings").
        conn: Optional DB connection (injected by tests).

    Returns:
        Summary including realized P&L and remaining position.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    result = sell_position_shares(
        _conn, ticker=ticker, shares=shares, price=price, account=account, notes=notes
    )

    if "error" in result:
        return result["error"]

    pnl = result["realized_pnl"]
    pnl_str = f"+${pnl:,.2f}" if pnl >= 0 else f"-${abs(pnl):,.2f}"
    pnl_label = "GAIN" if pnl >= 0 else "LOSS"

    lines = [
        f"Sold {result['shares_sold']:.4f} shares of {result['ticker']} @ ${result['price']:.2f}",
        f"  Cost basis:       ${result['cost_basis']:.2f}/share",
        f"  Realized P&L:     {pnl_str} ({pnl_label})",
    ]
    if result["deleted"]:
        lines.append("  Position closed (all shares sold).")
    else:
        lines.append(f"  Shares remaining: {result['shares_remaining']:.4f}")
    return "\n".join(lines)


def get_positions_list(
    account: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Return all holdings, optionally filtered by account.

    Includes ticker, shares, cost basis, total cost, and allocation %.
    Live prices are not shown — use alpaca-mcp ``get_stock_latest_quote`` for
    current prices to compute unrealized P&L.

    Args:
        account: Optional account filter (e.g. "schwab", "alpaca").
        conn: Optional DB connection (injected by tests).

    Returns:
        Formatted position list.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    positions = get_positions(_conn, account=account)
    if not positions:
        scope = f"account '{account}'" if account else "any account"
        return f"No positions found for {scope}. Use `add_position` to add holdings."

    total_cost = sum(p["shares"] * p["cost_basis"] for p in positions)
    lines = [f"=== Positions ({'all accounts' if not account else account}) ===\n"]

    current_account = None
    for pos in positions:
        if not account and pos["account"] != current_account:
            current_account = pos["account"]
            lines.append(f"  -- {current_account.upper()} --")
        pct = (pos["shares"] * pos["cost_basis"] / total_cost * 100) if total_cost else 0
        date_str = f"  acq {pos['date_acquired']}" if pos["date_acquired"] else ""
        notes_str = f"  [{pos['notes']}]" if pos["notes"] else ""
        lines.append(
            f"  {pos['ticker']:<6}  {pos['shares']:>8.4f} sh  "
            f"@ ${pos['cost_basis']:>8.2f}  =  ${pos['shares']*pos['cost_basis']:>10,.2f}  "
            f"({pct:.1f}%){date_str}{notes_str}"
        )

    lines.append(f"\n  Total cost basis: ${total_cost:,.2f}  across {len(positions)} position(s)")
    return "\n".join(lines)


def get_portfolio_summary(
    account: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Return cost-basis allocation overview across all holdings.

    Args:
        account: Optional account filter.
        conn: Optional DB connection (injected by tests).

    Returns:
        Summary with total cost basis and per-position allocation %.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    positions = get_positions(_conn, account=account)
    if not positions:
        return "No positions found."

    total_cost = sum(p["shares"] * p["cost_basis"] for p in positions)
    if total_cost == 0:
        return "All positions have zero cost basis."

    # Sort by allocation descending
    positions_sorted = sorted(positions, key=lambda p: p["shares"] * p["cost_basis"], reverse=True)

    lines = [
        f"=== Portfolio Summary ({'all accounts' if not account else account}) ===\n",
        f"  Total cost basis: ${total_cost:,.2f}",
        f"  Positions:        {len(positions)}\n",
        "  Allocation (cost basis):",
    ]

    bar_width = 20
    for pos in positions_sorted:
        pos_cost = pos["shares"] * pos["cost_basis"]
        pct = pos_cost / total_cost * 100
        bar_len = round(pct / 100 * bar_width)
        bar = "█" * bar_len + "░" * (bar_width - bar_len)
        lines.append(
            f"  {pos['ticker']:<6}  {bar}  {pct:>5.1f}%  ${pos_cost:>10,.2f}  ({pos['account']})"
        )

    lines.append(
        "\n  Note: live prices not shown. Call `get_stock_latest_quote` (alpaca-mcp)"
        " for current market value."
    )
    return "\n".join(lines)


def get_position_history(
    ticker: str | None = None,
    account: str | None = None,
    days: int = 30,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Return the position transaction log.

    Args:
        ticker: Filter by ticker (optional).
        account: Filter by account (optional).
        days: How many days back to look (default 30).
        conn: Optional DB connection (injected by tests).

    Returns:
        Formatted transaction history.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    rows = get_position_history_rows(_conn, ticker=ticker, account=account, days=days)
    if not rows:
        parts = []
        if ticker:
            parts.append(ticker.upper())
        if account:
            parts.append(account)
        scope = " / ".join(parts) if parts else "any position"
        return f"No transaction history for {scope} in the past {days} days."

    lines = [f"=== Position History (past {days} days) ===\n"]
    for row in rows:
        notes_str = f"  [{row['notes']}]" if row["notes"] else ""
        lines.append(
            f"  {row['timestamp'][:10]}  {row['action'].upper():<12}  "
            f"{row['ticker']:<6}  {row['shares']:.4f} sh @ ${row['price']:.2f}"
            f"  ({row['account']}){notes_str}"
        )
    return "\n".join(lines)


def remove_position(
    ticker: str,
    account: str = "schwab",
    conn: sqlite3.Connection | None = None,
) -> str:
    """Delete a position entirely (for data corrections, not normal sells).

    Use ``sell_position`` for real sales. This is for removing erroneous entries.

    Args:
        ticker: Stock ticker symbol.
        account: Brokerage account. Defaults to "schwab".
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation or "not found" message.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    found = delete_position(_conn, ticker, account)
    if not found:
        return f"{ticker.upper()} not found in account '{account}'."
    return f"Removed position: {ticker.upper()} ({account}). Logged to history as 'remove'."
