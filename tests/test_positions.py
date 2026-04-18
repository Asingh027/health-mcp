"""Tests for portfolio/position tracking tools — all use in-memory SQLite."""

from __future__ import annotations

import sqlite3

import pytest

from health_mcp.db import init_db
from health_mcp.seeds import seed_positions
from health_mcp.tools.positions import (
    add_position,
    get_portfolio_summary,
    get_position_history,
    get_positions_list,
    remove_position,
    sell_position,
    update_position,
)


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


@pytest.fixture()
def seeded_conn(conn: sqlite3.Connection) -> sqlite3.Connection:
    seed_positions(conn)
    return conn


# ---------------------------------------------------------------------------
# add_position
# ---------------------------------------------------------------------------

class TestAddPosition:
    def test_creates_new_position(self, conn: sqlite3.Connection) -> None:
        result = add_position("AAPL", shares=10, cost_basis=150.00, conn=conn)
        assert "Created new position" in result
        assert "AAPL" in result
        assert "10.0000" in result
        assert "150.00" in result

    def test_ticker_uppercased(self, conn: sqlite3.Connection) -> None:
        result = add_position("aapl", shares=5, cost_basis=100.00, conn=conn)
        assert "AAPL" in result

    def test_accumulate_existing(self, conn: sqlite3.Connection) -> None:
        add_position("MSFT", shares=10, cost_basis=200.00, conn=conn)
        result = add_position("MSFT", shares=10, cost_basis=220.00, conn=conn)
        assert "Added to existing position" in result
        # Weighted avg: (10*200 + 10*220) / 20 = 210
        assert "210.00" in result
        assert "20.0000" in result

    def test_weighted_avg_cost_basis(self, conn: sqlite3.Connection) -> None:
        add_position("TSLA", shares=4, cost_basis=200.00, conn=conn)  # cost = 800
        add_position("TSLA", shares=6, cost_basis=300.00, conn=conn)  # cost = 1800
        # Total cost = 2600, shares = 10, avg = 260
        result = get_positions_list(conn=conn)
        assert "260.00" in result

    def test_logs_to_history(self, conn: sqlite3.Connection) -> None:
        add_position("GOOG", shares=3, cost_basis=180.00, conn=conn)
        hist = get_position_history(ticker="GOOG", conn=conn)
        assert "BUY" in hist
        assert "GOOG" in hist

    def test_with_notes(self, conn: sqlite3.Connection) -> None:
        result = add_position("XOM", shares=7, cost_basis=147.50, notes="lot 1", conn=conn)
        assert "XOM" in result


# ---------------------------------------------------------------------------
# update_position
# ---------------------------------------------------------------------------

class TestUpdatePosition:
    def test_update_shares(self, conn: sqlite3.Connection) -> None:
        add_position("IBM", shares=10, cost_basis=277.00, conn=conn)
        result = update_position("IBM", shares=11, conn=conn)
        assert "11.0000" in result

    def test_update_cost_basis(self, conn: sqlite3.Connection) -> None:
        add_position("DDOG", shares=5, cost_basis=122.00, conn=conn)
        result = update_position("DDOG", cost_basis=130.00, conn=conn)
        assert "130.00" in result

    def test_not_found(self, conn: sqlite3.Connection) -> None:
        result = update_position("FAKE", shares=10, conn=conn)
        assert "not found" in result.lower()

    def test_logs_correction_to_history(self, conn: sqlite3.Connection) -> None:
        add_position("AMZN", shares=4, cost_basis=219.18, conn=conn)
        update_position("AMZN", shares=3, conn=conn)
        hist = get_position_history(ticker="AMZN", conn=conn)
        assert "CORRECTION" in hist


# ---------------------------------------------------------------------------
# sell_position
# ---------------------------------------------------------------------------

class TestSellPosition:
    def test_partial_sell(self, conn: sqlite3.Connection) -> None:
        add_position("NFLX", shares=20, cost_basis=93.00, conn=conn)
        result = sell_position("NFLX", shares=5, price=120.00, conn=conn)
        assert "Sold 5.0000 shares" in result
        assert "Shares remaining: 15.0000" in result

    def test_realized_gain(self, conn: sqlite3.Connection) -> None:
        add_position("COIN", shares=10, cost_basis=100.00, conn=conn)
        result = sell_position("COIN", shares=5, price=150.00, conn=conn)
        # Gain = (150 - 100) * 5 = 250
        assert "+$250.00" in result
        assert "GAIN" in result

    def test_realized_loss(self, conn: sqlite3.Connection) -> None:
        add_position("PLTR", shares=15, cost_basis=50.00, conn=conn)
        result = sell_position("PLTR", shares=10, price=40.00, conn=conn)
        # Loss = (40 - 50) * 10 = -100
        assert "-$100.00" in result
        assert "LOSS" in result

    def test_full_close(self, conn: sqlite3.Connection) -> None:
        add_position("NVDA", shares=10, cost_basis=178.00, conn=conn)
        result = sell_position("NVDA", shares=10, price=200.00, conn=conn)
        assert "Position closed" in result
        remaining = get_positions_list(conn=conn)
        assert "NVDA" not in remaining

    def test_not_found(self, conn: sqlite3.Connection) -> None:
        result = sell_position("FAKE", shares=5, price=100.00, conn=conn)
        assert "not found" in result.lower()

    def test_logs_sell_to_history(self, conn: sqlite3.Connection) -> None:
        add_position("AAPL", shares=10, cost_basis=150.00, conn=conn)
        sell_position("AAPL", shares=3, price=160.00, conn=conn)
        hist = get_position_history(ticker="AAPL", conn=conn)
        assert "SELL" in hist


# ---------------------------------------------------------------------------
# get_positions_list
# ---------------------------------------------------------------------------

class TestGetPositionsList:
    def test_empty(self, conn: sqlite3.Connection) -> None:
        result = get_positions_list(conn=conn)
        assert "No positions found" in result

    def test_shows_all(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_positions_list(conn=seeded_conn)
        assert "AMZN" in result
        assert "NVDA" in result
        assert "XOM" in result

    def test_filter_by_account(self, conn: sqlite3.Connection) -> None:
        add_position("AAPL", shares=10, cost_basis=150, account="schwab", conn=conn)
        add_position("MSFT", shares=5, cost_basis=300, account="alpaca", conn=conn)
        result = get_positions_list(account="alpaca", conn=conn)
        assert "MSFT" in result
        assert "AAPL" not in result

    def test_includes_allocation_pct(self, conn: sqlite3.Connection) -> None:
        add_position("AAPL", shares=10, cost_basis=100, conn=conn)
        add_position("MSFT", shares=10, cost_basis=100, conn=conn)
        result = get_positions_list(conn=conn)
        assert "50.0%" in result


# ---------------------------------------------------------------------------
# get_portfolio_summary
# ---------------------------------------------------------------------------

class TestGetPortfolioSummary:
    def test_empty(self, conn: sqlite3.Connection) -> None:
        result = get_portfolio_summary(conn=conn)
        assert "No positions found" in result

    def test_shows_totals(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_portfolio_summary(conn=seeded_conn)
        assert "Total cost basis" in result
        assert "Positions:" in result

    def test_allocation_bars(self, conn: sqlite3.Connection) -> None:
        add_position("AAPL", shares=10, cost_basis=100, conn=conn)
        result = get_portfolio_summary(conn=conn)
        assert "100.0%" in result


# ---------------------------------------------------------------------------
# get_position_history
# ---------------------------------------------------------------------------

class TestGetPositionHistory:
    def test_empty(self, conn: sqlite3.Connection) -> None:
        result = get_position_history(conn=conn)
        assert "No transaction history" in result

    def test_shows_buys(self, conn: sqlite3.Connection) -> None:
        add_position("GOOG", shares=2, cost_basis=170.00, conn=conn)
        result = get_position_history(conn=conn)
        assert "BUY" in result
        assert "GOOG" in result

    def test_filter_by_ticker(self, conn: sqlite3.Connection) -> None:
        add_position("AMZN", shares=4, cost_basis=219.18, conn=conn)
        add_position("TSLA", shares=2, cost_basis=250.00, conn=conn)
        result = get_position_history(ticker="AMZN", conn=conn)
        assert "AMZN" in result
        assert "TSLA" not in result


# ---------------------------------------------------------------------------
# remove_position
# ---------------------------------------------------------------------------

class TestRemovePosition:
    def test_removes_position(self, conn: sqlite3.Connection) -> None:
        add_position("IBM", shares=11, cost_basis=277.00, conn=conn)
        result = remove_position("IBM", conn=conn)
        assert "Removed position" in result
        remaining = get_positions_list(conn=conn)
        assert "IBM" not in remaining

    def test_not_found(self, conn: sqlite3.Connection) -> None:
        result = remove_position("FAKE", conn=conn)
        assert "not found" in result.lower()

    def test_logs_to_history(self, conn: sqlite3.Connection) -> None:
        add_position("DDOG", shares=5, cost_basis=122.00, conn=conn)
        remove_position("DDOG", conn=conn)
        hist = get_position_history(ticker="DDOG", conn=conn)
        assert "REMOVE" in hist


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------

class TestPositionSeeds:
    def test_seeds_load_8_positions(self, conn: sqlite3.Connection) -> None:
        n = seed_positions(conn)
        assert n == 8

    def test_seeds_idempotent(self, conn: sqlite3.Connection) -> None:
        seed_positions(conn)
        n2 = seed_positions(conn)
        assert n2 == 0

    def test_amzn_seeded_correctly(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_positions_list(conn=seeded_conn)
        assert "AMZN" in result
        assert "219.18" in result
        assert "4.0000" in result

    def test_xom_weighted_avg(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_positions_list(conn=seeded_conn)
        assert "XOM" in result
        assert "154.51" in result
