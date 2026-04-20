"""Tests for body composition tools — all use in-memory SQLite + mocked Renpho API."""

from __future__ import annotations

import sqlite3
from unittest.mock import MagicMock, patch

import pytest

from health_mcp.db import init_db, insert_body_measurement
from health_mcp.seeds import seed_body_baseline
from health_mcp.tools.body_comp import (
    get_body_comp_trend,
    get_latest_weight,
    get_weight_history,
    sync_renpho,
)


@pytest.fixture(autouse=True)
def tmp_notified(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect renpho_last_notified.txt to a temp file for test isolation."""
    monkeypatch.setenv("RENPHO_NOTIFIED_PATH", str(tmp_path / "renpho_last_notified.txt"))


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _insert(conn, timestamp, weight_lbs, body_fat_pct=None, skeletal_muscle_pct=None,
            muscle_mass_lbs=None, renpho_ts=None, source="renpho"):
    insert_body_measurement(
        conn,
        timestamp=timestamp,
        renpho_ts=renpho_ts,
        weight_lbs=weight_lbs,
        body_fat_pct=body_fat_pct,
        muscle_mass_lbs=muscle_mass_lbs,
        skeletal_muscle_pct=skeletal_muscle_pct,
        source=source,
    )


# ---------------------------------------------------------------------------
# get_latest_weight
# ---------------------------------------------------------------------------

class TestGetLatestWeight:
    def test_empty(self, conn: sqlite3.Connection) -> None:
        result = get_latest_weight(conn=conn)
        assert "No body measurements" in result
        assert "sync_renpho" in result

    def test_shows_latest(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-18 08:00:00", 298.5, body_fat_pct=42.2, skeletal_muscle_pct=37.3)
        _insert(conn, "2026-04-19 08:00:00", 297.0, body_fat_pct=42.0, skeletal_muscle_pct=37.5)
        result = get_latest_weight(conn=conn)
        assert "297.0 lbs" in result
        assert "42.0" in result
        assert "2026-04-19" in result

    def test_shows_all_fields(self, conn: sqlite3.Connection) -> None:
        insert_body_measurement(
            conn,
            timestamp="2026-04-19 08:00:00",
            weight_lbs=297.0,
            body_fat_pct=42.0,
            skeletal_muscle_pct=37.5,
            muscle_mass_lbs=111.4,
            visceral_fat=22.0,
            body_water_pct=41.7,
            bone_mass_lbs=8.6,
            bmr=2060.0,
            metabolic_age=35.0,
        )
        result = get_latest_weight(conn=conn)
        assert "297.0 lbs" in result
        assert "42.0%" in result
        assert "37.5%" in result
        assert "22" in result
        assert "2060" in result
        assert "35" in result

    def test_missing_optional_fields_omitted(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-19 08:00:00", 297.0)
        result = get_latest_weight(conn=conn)
        assert "297.0 lbs" in result
        assert "None" not in result


# ---------------------------------------------------------------------------
# get_weight_history
# ---------------------------------------------------------------------------

class TestGetWeightHistory:
    def test_empty(self, conn: sqlite3.Connection) -> None:
        result = get_weight_history(conn=conn)
        assert "No body measurements" in result

    def test_shows_entries(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-18 08:00:00", 298.5, body_fat_pct=42.2)
        _insert(conn, "2026-04-19 08:00:00", 297.0, body_fat_pct=42.0)
        result = get_weight_history(days=30, conn=conn)
        assert "298.5 lbs" in result
        assert "297.0 lbs" in result

    def test_shows_fat_and_muscle(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-19 08:00:00", 297.0, body_fat_pct=42.0, skeletal_muscle_pct=37.5)
        result = get_weight_history(conn=conn)
        assert "fat 42.0%" in result
        assert "muscle 37.5%" in result


# ---------------------------------------------------------------------------
# sync_renpho (mocked API)
# ---------------------------------------------------------------------------

class TestSyncRenpho:
    def _make_raw(self, ts: int, local_ts: str, weight_kg: float, bodyfat: float, muscle: float) -> dict:
        return {
            "timeStamp": ts,
            "localCreatedAt": local_ts,
            "weight": weight_kg,
            "bodyfat": bodyfat,
            "muscle": muscle,
            "bone": 3.9,
            "visfat": 22.0,
            "water": 41.7,
            "bmr": 2060,
            "bodyage": 35,
            "subfat": 35.5,
            "protein": 13.2,
            "sinew": 74.4,
        }

    def test_inserts_new_measurements(self, conn: sqlite3.Connection) -> None:
        raw = [self._make_raw(1776000000, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                result = sync_renpho(days=30, conn=conn)
        assert "New measurements inserted: 1" in result
        assert "Already in DB (skipped):   0" in result

    def test_deduplicates_by_renpho_ts(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-19 10:00:00", 298.5, renpho_ts=1776000000)
        raw = [self._make_raw(1776000000, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                result = sync_renpho(days=30, conn=conn)
        assert "New measurements inserted: 0" in result
        assert "Already in DB (skipped):   1" in result

    def test_kg_to_lbs_conversion(self, conn: sqlite3.Connection) -> None:
        # 135.4 kg * 2.20462 = 298.5 lbs
        raw = [self._make_raw(1776000001, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                sync_renpho(days=30, conn=conn)
        result = get_latest_weight(conn=conn)
        assert "298.5" in result or "298.4" in result  # float rounding tolerance

    def test_missing_credentials_returns_error(self, conn: sqlite3.Connection) -> None:
        import os
        env = {k: v for k, v in os.environ.items() if k not in ("RENPHO_EMAIL", "RENPHO_PASSWORD")}
        with patch.dict("os.environ", env, clear=True):
            result = sync_renpho(days=30, conn=conn)
        assert "Configuration error" in result or "RENPHO_EMAIL" in result

    def test_api_error_returns_message(self, conn: sqlite3.Connection) -> None:
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            MockClient.return_value.login.side_effect = Exception("network timeout")
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                result = sync_renpho(days=30, conn=conn)
        assert "Renpho API error" in result

    def test_notification_sent_on_new_measurement(self, conn: sqlite3.Connection) -> None:
        raw = [self._make_raw(1776000010, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                    sync_renpho(days=30, conn=conn)
        mock_notify.assert_called_once()
        msg = mock_notify.call_args[0][0]
        assert "Weigh-in" in msg
        assert "298." in msg  # weight in lbs
        assert "BF:" in msg

    def test_notification_not_sent_when_all_skipped(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-19 10:00:00", 298.5, renpho_ts=1776000011)
        raw = [self._make_raw(1776000011, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                    sync_renpho(days=30, conn=conn)
        mock_notify.assert_not_called()

    def test_notification_includes_delta_when_prev_exists(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-18 08:00:00", 300.0, renpho_ts=1775900000)
        raw = [self._make_raw(1776000012, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                    sync_renpho(days=30, conn=conn)
        msg = mock_notify.call_args[0][0]
        assert "lbs since last weigh-in" in msg

    def test_second_sync_sends_no_notification(self, conn: sqlite3.Connection) -> None:
        """Calling sync twice in a row must notify exactly once (DB-level dedup)."""
        raw = [self._make_raw(1776000020, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                    sync_renpho(days=30, conn=conn)   # first call
                    assert mock_notify.call_count == 1
                    mock_notify.reset_mock()
                    sync_renpho(days=30, conn=conn)   # second call — all measurements already in DB
                    mock_notify.assert_not_called()

    def test_zero_renpho_ts_deduplicates(self, conn: sqlite3.Connection) -> None:
        """renpho_ts=0 must still trigger the dedup check, not bypass it via `if ts`."""
        _insert(conn, "2026-04-19 10:00:00", 298.5, renpho_ts=0)
        # Mock fetch_measurements directly to inject renpho_ts=0 (bypasses date filter)
        m = {
            "timestamp": "2026-04-19 10:00:00", "renpho_ts": 0,
            "weight_lbs": 298.5, "body_fat_pct": 42.2, "muscle_mass_lbs": 111.3,
        }
        with patch("health_mcp.data.renpho.fetch_measurements", return_value=[m]):
            with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                result = sync_renpho(days=30, conn=conn)
        mock_notify.assert_not_called()
        assert "Already in DB (skipped):   1" in result

    def test_multiple_measurements_single_notification(self, conn: sqlite3.Connection) -> None:
        """When Renpho returns multiple new measurements, exactly one notification fires."""
        raw = [
            self._make_raw(1776000030, "2026-04-19 10:00:00", 135.4, 42.2, 37.3),
            self._make_raw(1776000031, "2026-04-18 10:00:00", 135.6, 42.4, 37.1),
            self._make_raw(1776000032, "2026-04-17 10:00:00", 135.8, 42.6, 36.9),
        ]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                    sync_renpho(days=30, conn=conn)
        assert mock_notify.call_count == 1  # exactly one notification regardless of row count
        msg = mock_notify.call_args[0][0]
        assert "Weigh-in" in msg  # message is for the most recent measurement

    def test_file_based_dedup_suppresses_same_measurement(self, conn: sqlite3.Connection) -> None:
        """File-based guard: same renpho_ts never notifies twice even across restarts."""
        m = {
            "timestamp": "2026-04-19 10:00:00", "renpho_ts": 1776000050,
            "weight_lbs": 298.5, "body_fat_pct": 42.2, "muscle_mass_lbs": 111.3,
            "visceral_fat": 22.0,
        }
        with patch("health_mcp.data.renpho.fetch_measurements", return_value=[m]):
            with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                sync_renpho(days=30, conn=conn)   # first call — inserts, notifies, writes file
            assert mock_notify.call_count == 1
            mock_notify.reset_mock()
            # Simulate the measurement being re-fetched (e.g. after server restart)
            # by removing it from the DB so inserted > 0 again
            conn.execute("DELETE FROM body_measurements WHERE renpho_ts = 1776000050")
            conn.commit()
            with patch("health_mcp.tools.body_comp.notify_send") as mock_notify2:
                sync_renpho(days=30, conn=conn)   # re-inserts but file guard suppresses
            mock_notify2.assert_not_called()  # file says we already notified for this ts

    def test_none_renpho_ts_skipped_entirely(self, conn: sqlite3.Connection) -> None:
        """Measurements with renpho_ts=None are skipped — no insert, no notification."""
        m = {"timestamp": "2026-04-19 10:00:00", "renpho_ts": None, "weight_lbs": 298.5}
        with patch("health_mcp.data.renpho.fetch_measurements", return_value=[m]):
            with patch("health_mcp.tools.body_comp.notify_send") as mock_notify:
                result = sync_renpho(days=30, conn=conn)
        mock_notify.assert_not_called()
        assert "Already in DB (skipped):   1" in result
        assert conn.execute("SELECT COUNT(*) FROM body_measurements").fetchone()[0] == 0

    def test_five_syncs_in_a_row_notify_exactly_once(self, conn: sqlite3.Connection) -> None:
        """Calling sync_renpho_tool 5 times produces exactly 1 notification total."""
        raw = [self._make_raw(1776000060, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                notify_calls = []
                with patch("health_mcp.tools.body_comp.notify_send", side_effect=lambda msg: notify_calls.append(msg)):
                    for _ in range(5):
                        sync_renpho(days=30, conn=conn)
        assert len(notify_calls) == 1, f"Expected 1 notification, got {len(notify_calls)}"

    def test_muscle_mass_lbs_calculated(self, conn: sqlite3.Connection) -> None:
        # 37.3% of 298.5 lbs = 111.3 lbs
        raw = [self._make_raw(1776000002, "2026-04-19 10:00:00", 135.4, 42.2, 37.3)]
        with patch("health_mcp.data.renpho.RenphoClient") as MockClient:
            instance = MockClient.return_value
            instance.get_all_measurements.return_value = raw
            with patch.dict("os.environ", {"RENPHO_EMAIL": "a@b.com", "RENPHO_PASSWORD": "pw"}):
                sync_renpho(days=30, conn=conn)
        result = get_latest_weight(conn=conn)
        assert "111." in result


# ---------------------------------------------------------------------------
# get_body_comp_trend
# ---------------------------------------------------------------------------

class TestGetBodyCompTrend:
    def test_single_measurement_no_trend(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-04-19 08:00:00", 297.0)
        result = get_body_comp_trend(days=90, conn=conn)
        assert "Need at least 2" in result

    def test_shows_weight_change(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-01-01 08:00:00", 310.0, body_fat_pct=44.0)
        _insert(conn, "2026-04-19 08:00:00", 297.0, body_fat_pct=42.0)
        result = get_body_comp_trend(days=365, conn=conn)
        assert "Weight (lbs)" in result
        assert "-13" in result  # 297 - 310 = -13

    def test_up_indicator_for_weight_gain(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-01-01 08:00:00", 290.0)
        _insert(conn, "2026-04-19 08:00:00", 300.0)
        result = get_body_comp_trend(days=365, conn=conn)
        assert "[dn]" in result  # weight up is bad

    def test_up_indicator_for_muscle_gain(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-01-01 08:00:00", 290.0, skeletal_muscle_pct=35.0, muscle_mass_lbs=101.5)
        _insert(conn, "2026-04-19 08:00:00", 290.0, skeletal_muscle_pct=38.0, muscle_mass_lbs=110.2)
        result = get_body_comp_trend(days=365, conn=conn)
        assert "[up]" in result  # muscle up is good

    def test_flat_indicator(self, conn: sqlite3.Connection) -> None:
        _insert(conn, "2026-01-01 08:00:00", 297.0)
        _insert(conn, "2026-04-19 08:00:00", 297.1)
        result = get_body_comp_trend(days=365, conn=conn)
        assert "[--]" in result


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------

class TestBodyBaseSeed:
    def test_seed_inserts_row(self, conn: sqlite3.Connection) -> None:
        inserted = seed_body_baseline(conn)
        assert inserted is True

    def test_seed_idempotent(self, conn: sqlite3.Connection) -> None:
        seed_body_baseline(conn)
        result = seed_body_baseline(conn)
        assert result is False

    def test_seed_values(self, conn: sqlite3.Connection) -> None:
        seed_body_baseline(conn)
        result = get_latest_weight(conn=conn)
        assert "299.4 lbs" in result
        assert "42.4%" in result
        assert "37.2%" in result
        assert "2026-04-11" in result
