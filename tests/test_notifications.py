"""Tests for push notification tools — daily macros, grocery list, weekly body comp."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from health_mcp.db import init_db, insert_body_measurement, insert_meal, insert_food
from health_mcp.tools.notifications import (
    send_daily_macro_summary,
    send_grocery_list_telegram,
    send_weekly_body_comp,
)


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _add_meal(conn: sqlite3.Connection, kcal: float, protein: float, timestamp: str | None = None) -> None:
    ts = timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    insert_meal(conn, food_name="Test Food", kcal=kcal, protein=protein, timestamp=ts)


def _add_body(conn: sqlite3.Connection, timestamp: str, weight: float, bf: float = 42.0,
              muscle: float = 111.0, vf: float = 22.0) -> None:
    insert_body_measurement(
        conn,
        timestamp=timestamp,
        weight_lbs=weight,
        body_fat_pct=bf,
        muscle_mass_lbs=muscle,
        visceral_fat=vf,
        source="renpho",
    )


# ---------------------------------------------------------------------------
# send_daily_macro_summary
# ---------------------------------------------------------------------------

class TestSendDailyMacroSummary:
    def test_empty_day_sends_zeros(self, conn: sqlite3.Connection) -> None:
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            result = send_daily_macro_summary(conn=conn)
        mock_notify.assert_called_once()
        assert "0" in result
        assert "Meals logged: 0" in result

    def test_shows_kcal_and_protein(self, conn: sqlite3.Connection) -> None:
        _add_meal(conn, 800, 50)
        _add_meal(conn, 700, 60)
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            result = send_daily_macro_summary(conn=conn)
        assert "1,500" in result
        assert "110g" in result
        mock_notify.assert_called_once()

    def test_over_calories_shows_warning(self, conn: sqlite3.Connection) -> None:
        _add_meal(conn, 3000, 100)
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_daily_macro_summary(conn=conn)
        assert "OVER" in result

    def test_under_protein_shows_warning(self, conn: sqlite3.Connection) -> None:
        _add_meal(conn, 500, 10)
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_daily_macro_summary(conn=conn)
        assert "SHORT" in result

    def test_on_target_shows_checkmarks(self, conn: sqlite3.Connection) -> None:
        # Default targets: 2200 kcal, 220g protein — hit both
        _add_meal(conn, 2000, 230)
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_daily_macro_summary(conn=conn)
        assert "✅" in result

    def test_returns_message_text(self, conn: sqlite3.Connection) -> None:
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_daily_macro_summary(conn=conn)
        assert "Daily Macros" in result
        assert isinstance(result, str)

    def test_notify_called_once(self, conn: sqlite3.Connection) -> None:
        _add_meal(conn, 1000, 80)
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            send_daily_macro_summary(conn=conn)
        mock_notify.assert_called_once()


# ---------------------------------------------------------------------------
# send_grocery_list_telegram
# ---------------------------------------------------------------------------

class TestSendGroceryListTelegram:
    def _add_item(self, conn: sqlite3.Connection, item: str, cat: str = "other",
                  qty: str | None = None, notes: str | None = None) -> None:
        conn.execute(
            "INSERT INTO grocery_items (item, category, quantity, notes) VALUES (?, ?, ?, ?)",
            (item, cat, qty, notes),
        )
        conn.commit()

    def test_empty_list(self, conn: sqlite3.Connection) -> None:
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            result = send_grocery_list_telegram(conn=conn)
        assert "Empty" in result
        mock_notify.assert_called_once()

    def test_items_grouped_by_category(self, conn: sqlite3.Connection) -> None:
        self._add_item(conn, "Chicken breast", "protein", "2 lbs")
        self._add_item(conn, "Spinach", "produce")
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            result = send_grocery_list_telegram(conn=conn)
        assert "PROTEIN" in result
        assert "Chicken breast" in result
        assert "2 lbs" in result
        assert "PRODUCE" in result
        assert "Spinach" in result
        mock_notify.assert_called_once()

    def test_checked_items_excluded(self, conn: sqlite3.Connection) -> None:
        self._add_item(conn, "Milk", "dairy")
        conn.execute("UPDATE grocery_items SET checked = 1 WHERE item = 'Milk'")
        conn.commit()
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_grocery_list_telegram(conn=conn)
        assert "Milk" not in result

    def test_notes_included(self, conn: sqlite3.Connection) -> None:
        self._add_item(conn, "Greek yogurt", "dairy", notes="2% Fage only")
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_grocery_list_telegram(conn=conn)
        assert "2% Fage only" in result

    def test_category_order(self, conn: sqlite3.Connection) -> None:
        self._add_item(conn, "Item A", "supplements")
        self._add_item(conn, "Item B", "produce")
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_grocery_list_telegram(conn=conn)
        # produce must appear before supplements
        assert result.index("PRODUCE") < result.index("SUPPLEMENTS")

    def test_notify_called_once(self, conn: sqlite3.Connection) -> None:
        self._add_item(conn, "Eggs", "protein")
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            send_grocery_list_telegram(conn=conn)
        mock_notify.assert_called_once()


# ---------------------------------------------------------------------------
# send_weekly_body_comp
# ---------------------------------------------------------------------------

class TestSendWeeklyBodyComp:
    def test_no_data_returns_message(self, conn: sqlite3.Connection) -> None:
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_weekly_body_comp(conn=conn)
        assert "No body comp data" in result

    def test_single_week_no_comparison(self, conn: sqlite3.Connection) -> None:
        today = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _add_body(conn, today, 298.5)
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            result = send_weekly_body_comp(conn=conn)
        assert "298.5" in result
        assert "No prior-week data" in result
        mock_notify.assert_called_once()

    def test_two_weeks_shows_delta(self, conn: sqlite3.Connection) -> None:
        today = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        last_week = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")
        _add_body(conn, last_week, 300.0, bf=43.0, muscle=110.0)
        _add_body(conn, today, 297.5, bf=42.0, muscle=111.5)
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            result = send_weekly_body_comp(conn=conn)
        assert "297.5" in result
        assert "-2.5" in result  # weight delta
        mock_notify.assert_called_once()

    def test_notify_not_called_when_no_data(self, conn: sqlite3.Connection) -> None:
        with patch("health_mcp.tools.notifications.notify_send") as mock_notify:
            send_weekly_body_comp(conn=conn)
        mock_notify.assert_not_called()

    def test_returns_string(self, conn: sqlite3.Connection) -> None:
        today = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _add_body(conn, today, 298.0)
        with patch("health_mcp.tools.notifications.notify_send"):
            result = send_weekly_body_comp(conn=conn)
        assert isinstance(result, str)
        assert "Weekly Body Comp" in result
