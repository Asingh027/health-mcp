"""Tests for water tracking tools."""

from __future__ import annotations

import sqlite3

import pytest

from health_mcp.db import init_db, insert_water, get_water_today, get_water_history
from health_mcp.tools.water import log_water_tool, get_water_today_tool, get_water_history_tool


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


class TestInsertWaterHelpers:
    def test_insert_and_sum_today(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=32)
        insert_water(conn, amount_oz=16)
        assert get_water_today(conn) == 48.0

    def test_empty_returns_zero(self, conn: sqlite3.Connection) -> None:
        assert get_water_today(conn) == 0.0

    def test_history_groups_by_day(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=64, timestamp="2026-04-20 08:00:00")
        insert_water(conn, amount_oz=32, timestamp="2026-04-20 12:00:00")
        insert_water(conn, amount_oz=96, timestamp="2026-04-21 09:00:00")
        rows = get_water_history(conn, days=30)
        assert len(rows) == 2
        totals = {r["day"]: r["total_oz"] for r in rows}
        assert totals["2026-04-20"] == 96.0
        assert totals["2026-04-21"] == 96.0

    def test_history_empty(self, conn: sqlite3.Connection) -> None:
        assert get_water_history(conn) == []


class TestLogWaterTool:
    def test_default_32_oz(self, conn: sqlite3.Connection) -> None:
        result = log_water_tool(conn=conn)
        assert "32" in result
        assert "💧" in result

    def test_custom_amount(self, conn: sqlite3.Connection) -> None:
        result = log_water_tool(amount_oz=64, conn=conn)
        assert "64" in result

    def test_running_total_accumulates(self, conn: sqlite3.Connection) -> None:
        log_water_tool(amount_oz=32, conn=conn)
        result = log_water_tool(amount_oz=32, conn=conn)
        assert "64" in result

    def test_shows_target(self, conn: sqlite3.Connection) -> None:
        result = log_water_tool(conn=conn)
        assert "192" in result

    def test_returns_checkmark_when_target_hit(self, conn: sqlite3.Connection) -> None:
        log_water_tool(amount_oz=192, conn=conn)
        result = log_water_tool(amount_oz=0, conn=conn)
        assert "✅" in result

    def test_shows_remaining_when_short(self, conn: sqlite3.Connection) -> None:
        result = log_water_tool(amount_oz=32, conn=conn)
        assert "to go" in result


class TestGetWaterTodayTool:
    def test_empty_day(self, conn: sqlite3.Connection) -> None:
        result = get_water_today_tool(conn=conn)
        assert "0" in result
        assert "192" in result

    def test_shows_logged_amount(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=96)
        result = get_water_today_tool(conn=conn)
        assert "96" in result

    def test_target_hit_message(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=200)
        result = get_water_today_tool(conn=conn)
        assert "✅" in result

    def test_remaining_message(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=64)
        result = get_water_today_tool(conn=conn)
        assert "remaining" in result


class TestGetWaterHistoryTool:
    def test_no_data(self, conn: sqlite3.Connection) -> None:
        result = get_water_history_tool(conn=conn)
        assert "No water logged" in result

    def test_shows_days(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=128, timestamp="2026-04-20 08:00:00")
        result = get_water_history_tool(days=30, conn=conn)
        assert "2026-04-20" in result
        assert "128" in result

    def test_checkmark_for_target_day(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=192, timestamp="2026-04-20 08:00:00")
        result = get_water_history_tool(days=30, conn=conn)
        assert "✅" in result

    def test_days_param_in_header(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=64, timestamp="2026-04-20 08:00:00")
        result = get_water_history_tool(days=14, conn=conn)
        assert "14" in result
