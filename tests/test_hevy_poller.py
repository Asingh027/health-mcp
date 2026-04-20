"""Tests for hevy_poller — pure functions + mocked I/O."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from health_mcp.hevy_poller import (
    _handle_new_workout,
    _poll_once,
    _read_last_seen,
    _read_ppl_state,
    _write_last_seen,
    _write_ppl_state,
    advance_rotation,
    determine_split,
    format_duration,
    format_top_exercises,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def tmp_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect state files to a temp directory for every test."""
    ppl = tmp_path / "ppl_state.md"
    seen = tmp_path / "hevy_last_seen.txt"
    monkeypatch.setenv("PPL_STATE_PATH", str(ppl))
    monkeypatch.setenv("HEVY_LAST_SEEN_PATH", str(seen))
    return tmp_path


def _write_default_ppl(tmp_path: Path, next_session: str = "Push", last: str = "2026-04-18 — Legs") -> None:
    (tmp_path / "ppl_state.md").write_text(
        f"# PPL Rotation State\n\nNext session: **{next_session}**\nLast completed: {last}\n\n"
        "Rotation: Push → Pull → Legs → Push → Pull → Legs → ...\n",
        encoding="utf-8",
    )


def _make_workout(
    id_: str = "abc",
    title: str = "Push Day",
    start: str = "2026-04-19T10:00:00+00:00",
    end: str = "2026-04-19T10:45:00+00:00",
    exercises: list | None = None,
) -> dict:
    return {
        "id": id_,
        "title": title,
        "start_time": start,
        "end_time": end,
        "exercises": exercises or [],
    }


def _make_exercise(title: str, kg: float, reps: int, n_sets: int = 4) -> dict:
    return {
        "title": title,
        "sets": [{"set_type": "normal", "weight_kg": kg, "reps": reps} for _ in range(n_sets)],
    }


# ---------------------------------------------------------------------------
# determine_split
# ---------------------------------------------------------------------------

class TestDetermineSplit:
    def test_push_from_title(self) -> None:
        assert determine_split("Push Day") == "Push"

    def test_pull_from_title(self) -> None:
        assert determine_split("Pull Session") == "Pull"

    def test_legs_from_title(self) -> None:
        assert determine_split("Legs — Thursday") == "Legs"

    def test_case_insensitive(self) -> None:
        assert determine_split("PUSH workout") == "Push"

    def test_ambiguous_uses_fallback(self) -> None:
        assert determine_split("Upper Body", fallback="Pull") == "Pull"

    def test_ambiguous_no_fallback(self) -> None:
        assert determine_split("Morning session") is None


# ---------------------------------------------------------------------------
# advance_rotation
# ---------------------------------------------------------------------------

class TestAdvanceRotation:
    def test_push_to_pull(self) -> None:
        assert advance_rotation("Push") == "Pull"

    def test_pull_to_legs(self) -> None:
        assert advance_rotation("Pull") == "Legs"

    def test_legs_to_push(self) -> None:
        assert advance_rotation("Legs") == "Push"

    def test_unknown_wraps_to_push(self) -> None:
        assert advance_rotation("Unknown") == "Push"


# ---------------------------------------------------------------------------
# format_duration
# ---------------------------------------------------------------------------

class TestFormatDuration:
    def test_basic(self) -> None:
        result = format_duration("2026-04-19T10:00:00+00:00", "2026-04-19T10:45:00+00:00")
        assert result == "45 min"

    def test_invalid_iso(self) -> None:
        assert format_duration("bad", "bad") == "?"


# ---------------------------------------------------------------------------
# format_top_exercises
# ---------------------------------------------------------------------------

class TestFormatTopExercises:
    def test_basic(self) -> None:
        exs = [_make_exercise("Chest Press", 36.0, 10, 4)]
        result = format_top_exercises(exs)
        assert "Chest Press" in result
        assert "×10" in result
        assert "lb" in result

    def test_kg_to_lbs_conversion(self) -> None:
        exs = [_make_exercise("Bench", 100.0, 5, 3)]
        result = format_top_exercises(exs)
        assert "220.5 lb" in result

    def test_limits_to_five(self) -> None:
        exs = [_make_exercise(f"Ex {i}", 50.0, 10, 3) for i in range(8)]
        lines = format_top_exercises(exs).strip().splitlines()
        assert len(lines) == 5

    def test_empty(self) -> None:
        assert format_top_exercises([]) == "(no exercise data)"

    def test_bodyweight_exercise(self) -> None:
        ex = {"title": "Pull-up", "sets": [{"set_type": "normal", "weight_kg": None, "reps": 8}]}
        result = format_top_exercises([ex])
        assert "Pull-up" in result
        assert "BW" in result


# ---------------------------------------------------------------------------
# PPL state file I/O
# ---------------------------------------------------------------------------

class TestPplState:
    def test_read_missing_file_returns_none(self) -> None:
        next_s, last = _read_ppl_state()
        assert next_s is None
        assert last is None

    def test_write_then_read(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Pull", "2026-04-19 — Push")
        next_s, last = _read_ppl_state()
        assert next_s == "Pull"
        assert "Push" in last

    def test_write_ppl_state_advances(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        _write_ppl_state("Pull", "2026-04-19 — Push")
        next_s, last = _read_ppl_state()
        assert next_s == "Pull"
        assert "2026-04-19 — Push" in last

    def test_write_ppl_creates_file_if_missing(self) -> None:
        _write_ppl_state("Legs", "2026-04-19 — Pull")
        next_s, _ = _read_ppl_state()
        assert next_s == "Legs"


# ---------------------------------------------------------------------------
# Last-seen file I/O
# ---------------------------------------------------------------------------

class TestLastSeen:
    def test_missing_returns_none(self) -> None:
        assert _read_last_seen() is None

    def test_write_then_read(self) -> None:
        _write_last_seen("workout-xyz")
        assert _read_last_seen() == "workout-xyz"


# ---------------------------------------------------------------------------
# _handle_new_workout
# ---------------------------------------------------------------------------

class TestHandleNewWorkout:
    def test_sends_notification(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        workout = _make_workout(title="Push Day", exercises=[_make_exercise("Chest Press", 36.0, 10)])
        with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
            _handle_new_workout(workout)
        mock_notify.assert_called_once()
        msg = mock_notify.call_args[0][0]
        assert "Push" in msg
        assert "45 min" in msg
        assert "Next up" in msg
        assert "Pull" in msg

    def test_advances_ppl_state(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        with patch("health_mcp.hevy_poller.notify_send"):
            _handle_new_workout(_make_workout(title="Push Day"))
        next_s, _ = _read_ppl_state()
        assert next_s == "Pull"

    def test_legs_advances_to_push(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Legs")
        with patch("health_mcp.hevy_poller.notify_send"):
            _handle_new_workout(_make_workout(title="Leg Day"))
        next_s, _ = _read_ppl_state()
        assert next_s == "Push"

    def test_unknown_title_falls_back_to_scheduled(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Pull")
        with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
            _handle_new_workout(_make_workout(title="Morning Lift"))
        msg = mock_notify.call_args[0][0]
        # Completed Pull → next is Legs
        assert "Legs" in msg

    def test_includes_exercise_list(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        exercises = [_make_exercise("Chest Press", 36.0, 10, 4)]
        with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
            _handle_new_workout(_make_workout(exercises=exercises))
        assert "Chest Press" in mock_notify.call_args[0][0]


# ---------------------------------------------------------------------------
# _poll_once
# ---------------------------------------------------------------------------

class TestPollOnce:
    def _mock_hevy_response(self, workout: dict) -> MagicMock:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"workouts": [workout]}
        mock_resp.raise_for_status.return_value = None
        return mock_resp

    def test_first_poll_records_id_no_notification(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        state: dict = {"last_id": None}
        workout = _make_workout(id_="w1", title="Push Day")
        with patch("requests.get", return_value=self._mock_hevy_response(workout)):
            with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
                _poll_once(state)
        assert state["last_id"] == "w1"
        mock_notify.assert_not_called()

    def test_same_id_no_notification(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        state: dict = {"last_id": "w1"}
        workout = _make_workout(id_="w1", title="Push Day")
        with patch("requests.get", return_value=self._mock_hevy_response(workout)):
            with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
                _poll_once(state)
        mock_notify.assert_not_called()

    def test_new_id_sends_notification(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Pull")
        state: dict = {"last_id": "w1"}
        workout = _make_workout(id_="w2", title="Pull Day")
        with patch("requests.get", return_value=self._mock_hevy_response(workout)):
            with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
                _poll_once(state)
        assert state["last_id"] == "w2"
        mock_notify.assert_called_once()

    def test_api_error_does_not_crash(self) -> None:
        state: dict = {"last_id": "w1"}
        with patch("requests.get", side_effect=Exception("timeout")):
            _poll_once(state)  # must not raise
        assert state["last_id"] == "w1"  # unchanged

    def test_empty_workouts_does_nothing(self) -> None:
        state: dict = {"last_id": "w1"}
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"workouts": []}
        mock_resp.raise_for_status.return_value = None
        with patch("requests.get", return_value=mock_resp):
            with patch("health_mcp.hevy_poller.notify_send") as mock_notify:
                _poll_once(state)
        mock_notify.assert_not_called()

    def test_persists_last_seen_to_file(self, tmp_path: Path) -> None:
        _write_default_ppl(tmp_path, "Push")
        state: dict = {"last_id": "old"}
        workout = _make_workout(id_="new", title="Push Day")
        with patch("requests.get", return_value=self._mock_hevy_response(workout)):
            with patch("health_mcp.hevy_poller.notify_send"):
                _poll_once(state)
        assert _read_last_seen() == "new"
