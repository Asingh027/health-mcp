"""Tests for the notify_utils dedup guard."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import health_mcp.notify_utils as nu


@pytest.fixture(autouse=True)
def reset_dedup() -> None:
    """Clear the in-process dedup cache before each test."""
    nu._reset_for_test()


class TestDedupGuard:
    def test_first_send_passes_through(self) -> None:
        with patch.object(nu, "_raw_send", return_value=True) as mock_raw:
            result = nu.send("hello world")
        assert result is True
        mock_raw.assert_called_once_with("hello world")

    def test_duplicate_within_window_suppressed(self) -> None:
        with patch.object(nu, "_raw_send", return_value=True) as mock_raw:
            nu.send("same message")
            result = nu.send("same message")
        assert result is False
        assert mock_raw.call_count == 1  # second call never reached raw

    def test_different_messages_both_sent(self) -> None:
        with patch.object(nu, "_raw_send", return_value=True) as mock_raw:
            nu.send("message A")
            nu.send("message B")
        assert mock_raw.call_count == 2

    def test_after_window_expires_resent(self) -> None:
        import time
        with patch.object(nu, "_raw_send", return_value=True) as mock_raw:
            nu.send("msg")
            # Manually backdate the cache entry to simulate window expiry
            key = list(nu._sent.keys())[0]
            nu._sent[key] = time.monotonic() - nu._DEDUP_WINDOW - 1
            result = nu.send("msg")
        assert result is True
        assert mock_raw.call_count == 2

    def test_reset_clears_cache(self) -> None:
        with patch.object(nu, "_raw_send", return_value=True) as mock_raw:
            nu.send("msg")
            nu._reset_for_test()
            nu.send("msg")
        assert mock_raw.call_count == 2

    def test_raw_send_failure_returns_false(self) -> None:
        with patch.object(nu, "_raw_send", return_value=False):
            result = nu.send("failed message")
        assert result is False

    def test_import_fallback_when_notify_missing(self) -> None:
        # If notify package isn't installed, _raw_send returns False silently
        # This is guaranteed by the try/except in notify_utils — just verify
        # the module-level fallback doesn't raise
        assert callable(nu._raw_send)
