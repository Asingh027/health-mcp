"""Tests for the Telegram command listener."""

from __future__ import annotations

import sqlite3
from unittest.mock import MagicMock, patch

import pytest

from health_mcp.db import init_db, insert_water, get_water_today
from health_mcp.telegram_commands import (
    CHAT_ID,
    _handle_update,
    _progress_bar,
    _water_reply,
)


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


# ---------------------------------------------------------------------------
# Pure helper tests — no HTTP, no DB
# ---------------------------------------------------------------------------

class TestProgressBar:
    def test_empty(self) -> None:
        assert _progress_bar(0, 192) == "⬜⬜⬜⬜⬜⬜"

    def test_full(self) -> None:
        assert _progress_bar(192, 192) == "🟦🟦🟦🟦🟦🟦"

    def test_half(self) -> None:
        bar = _progress_bar(96, 192)
        assert bar == "🟦🟦🟦⬜⬜⬜"

    def test_one_glass(self) -> None:
        bar = _progress_bar(32, 192)
        assert bar == "🟦⬜⬜⬜⬜⬜"

    def test_over_target_does_not_overflow(self) -> None:
        bar = _progress_bar(256, 192)
        assert bar == "🟦🟦🟦🟦🟦🟦"


class TestWaterReply:
    def test_includes_logged_amount(self) -> None:
        msg = _water_reply(32, 64, 192)
        assert "32" in msg
        assert "64" in msg
        assert "192" in msg

    def test_includes_progress_bar(self) -> None:
        msg = _water_reply(32, 32, 192)
        assert "🟦" in msg
        assert "⬜" in msg

    def test_percentage(self) -> None:
        msg = _water_reply(32, 96, 192)
        assert "50%" in msg


# ---------------------------------------------------------------------------
# _handle_update — command dispatch (DB mocked via patch)
# ---------------------------------------------------------------------------

def _make_update(update_id: int, text: str, chat_id: int = CHAT_ID) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "chat": {"id": chat_id},
            "text": text,
        },
    }


class TestHandleUpdateIgnoresWrongChat:
    def test_ignores_other_chat(self) -> None:
        update = _make_update(1, "/water", chat_id=99999999)
        with patch("health_mcp.telegram_commands._cmd_water") as mock_water:
            _handle_update(update)
        mock_water.assert_not_called()


class TestHandleUpdateDispatch:
    def test_water_command_dispatched(self) -> None:
        update = _make_update(1, "/water")
        with patch("health_mcp.telegram_commands._cmd_water") as mock_water:
            _handle_update(update)
        mock_water.assert_called_once_with(CHAT_ID, "")

    def test_water_command_with_amount(self) -> None:
        update = _make_update(2, "/water 64")
        with patch("health_mcp.telegram_commands._cmd_water") as mock_water:
            _handle_update(update)
        mock_water.assert_called_once_with(CHAT_ID, "64")

    def test_status_command_dispatched(self) -> None:
        update = _make_update(3, "/status")
        with patch("health_mcp.telegram_commands._cmd_status") as mock_status:
            _handle_update(update)
        mock_status.assert_called_once_with(CHAT_ID)

    def test_grocery_command_dispatched(self) -> None:
        update = _make_update(4, "/grocery")
        with patch("health_mcp.telegram_commands._cmd_grocery") as mock_grocery:
            _handle_update(update)
        mock_grocery.assert_called_once_with(CHAT_ID)

    def test_non_command_ignored(self) -> None:
        update = _make_update(5, "hello world")
        with patch("health_mcp.telegram_commands._cmd_water") as mock_water:
            _handle_update(update)
        mock_water.assert_not_called()

    def test_botname_stripped_from_command(self) -> None:
        update = _make_update(6, "/water@healthbot 32")
        with patch("health_mcp.telegram_commands._cmd_water") as mock_water:
            _handle_update(update)
        mock_water.assert_called_once_with(CHAT_ID, "32")

    def test_unknown_command_ignored(self) -> None:
        update = _make_update(7, "/unknown")
        with (
            patch("health_mcp.telegram_commands._cmd_water") as mw,
            patch("health_mcp.telegram_commands._cmd_status") as ms,
            patch("health_mcp.telegram_commands._cmd_grocery") as mg,
        ):
            _handle_update(update)
        mw.assert_not_called()
        ms.assert_not_called()
        mg.assert_not_called()


# ---------------------------------------------------------------------------
# _cmd_water integration — mock DB + send_reply
# ---------------------------------------------------------------------------

class TestCmdWater:
    def test_logs_default_32oz_and_replies(self, conn: sqlite3.Connection) -> None:
        with (
            patch("health_mcp.db.get_connection", return_value=conn),
            patch("health_mcp.telegram_commands._send_reply") as mock_reply,
        ):
            from health_mcp.telegram_commands import _cmd_water
            _cmd_water(CHAT_ID, "")

        assert get_water_today(conn) == 32.0
        mock_reply.assert_called_once()
        reply_text = mock_reply.call_args[0][1]
        assert "32" in reply_text
        assert "💧" in reply_text

    def test_logs_custom_amount(self, conn: sqlite3.Connection) -> None:
        with (
            patch("health_mcp.db.get_connection", return_value=conn),
            patch("health_mcp.telegram_commands._send_reply"),
        ):
            from health_mcp.telegram_commands import _cmd_water
            _cmd_water(CHAT_ID, "64")

        assert get_water_today(conn) == 64.0

    def test_invalid_arg_falls_back_to_default(self, conn: sqlite3.Connection) -> None:
        with (
            patch("health_mcp.db.get_connection", return_value=conn),
            patch("health_mcp.telegram_commands._send_reply"),
        ):
            from health_mcp.telegram_commands import _cmd_water
            _cmd_water(CHAT_ID, "notanumber")

        assert get_water_today(conn) == 32.0


# ---------------------------------------------------------------------------
# _cmd_status integration
# ---------------------------------------------------------------------------

class TestCmdStatus:
    def test_status_reply_contains_macros_and_water(self, conn: sqlite3.Connection) -> None:
        insert_water(conn, amount_oz=64)
        conn.execute(
            "INSERT INTO meals (food_name, kcal, protein) VALUES ('Test', 1500, 110)"
        )
        conn.commit()

        with (
            patch("health_mcp.db.get_connection", return_value=conn),
            patch("health_mcp.telegram_commands._send_reply") as mock_reply,
        ):
            from health_mcp.telegram_commands import _cmd_status
            _cmd_status(CHAT_ID)

        mock_reply.assert_called_once()
        text = mock_reply.call_args[0][1]
        assert "1,500" in text or "1500" in text
        assert "110" in text
        assert "64" in text
        assert "Status" in text
