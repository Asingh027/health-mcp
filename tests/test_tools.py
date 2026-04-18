"""Tests for health-mcp tool logic.

All tests use an in-memory SQLite database so they are fast, isolated, and
never touch the real ``Health Helper/health.db`` file.

Test coverage:
- Database schema creation (init_db)
- Food CRUD (insert_food, search_foods_fuzzy, get_food_by_name)
- Meal logging (insert_meal, get_today_totals, get_meals_for_range)
- Targets CRUD (insert_target, get_current_targets)
- Seeds (seed_foods, seed_targets)
- log_food tool (fuzzy match, no match, multi-match)
- log_known_food tool (exact match, not found)
- today_summary tool
- weekly_rollup tool
- recent_meals tool
- add_food_to_db tool
- search_foods tool
- update_targets / get_targets tools
- import_loseit_csv tool
"""

from __future__ import annotations

import csv
import sqlite3
import tempfile
from pathlib import Path

import pytest

from health_mcp.db import (
    get_current_targets,
    get_daily_totals_for_range,
    get_food_by_name,
    get_meals_for_range,
    get_today_totals,
    init_db,
    insert_food,
    insert_meal,
    insert_target,
    search_foods_fuzzy,
)
from health_mcp.seeds import seed_foods, seed_targets
from health_mcp.tools.foods_db import add_food_to_db, search_foods
from health_mcp.tools.log_food import log_food, log_known_food
from health_mcp.tools.loseit import import_loseit_csv
from health_mcp.tools.query import recent_meals, today_summary, weekly_rollup
from health_mcp.tools.targets import get_targets, update_targets


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def conn() -> sqlite3.Connection:
    """In-memory SQLite connection with the full schema applied."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    init_db(c)
    return c


@pytest.fixture()
def seeded_conn(conn: sqlite3.Connection) -> sqlite3.Connection:
    """In-memory connection pre-populated with baseline foods and targets."""
    seed_foods(conn)
    seed_targets(conn)
    return conn


# ---------------------------------------------------------------------------
# Database layer
# ---------------------------------------------------------------------------


class TestInitDb:
    def test_tables_created(self, conn: sqlite3.Connection) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {"foods", "meals", "targets"} <= tables


class TestFoods:
    def test_insert_and_retrieve(self, conn: sqlite3.Connection) -> None:
        food_id = insert_food(conn, name="Test Food", kcal=300, protein=25.0, fat=10.0, carbs=30.0)
        assert food_id > 0
        row = get_food_by_name(conn, "Test Food")
        assert row is not None
        assert row["kcal"] == 300
        assert row["protein"] == 25.0

    def test_case_insensitive_lookup(self, conn: sqlite3.Connection) -> None:
        insert_food(conn, name="Chicken Rice Bowl", kcal=500, protein=40.0)
        assert get_food_by_name(conn, "chicken rice bowl") is not None
        assert get_food_by_name(conn, "CHICKEN RICE BOWL") is not None

    def test_fuzzy_search(self, conn: sqlite3.Connection) -> None:
        insert_food(conn, name="Honey Chipotle Chicken Burrito", kcal=551, protein=82.7)
        insert_food(conn, name="Breakfast Burrito", kcal=402, protein=36.1)
        results = search_foods_fuzzy(conn, "burrito")
        assert len(results) == 2

    def test_fuzzy_search_no_match(self, conn: sqlite3.Connection) -> None:
        results = search_foods_fuzzy(conn, "xyz_no_match")
        assert results == []

    def test_duplicate_name_raises(self, conn: sqlite3.Connection) -> None:
        insert_food(conn, name="Duplicate Food", kcal=100, protein=10)
        with pytest.raises(Exception):
            insert_food(conn, name="Duplicate Food", kcal=200, protein=20)


class TestMeals:
    def test_insert_meal(self, conn: sqlite3.Connection) -> None:
        meal_id = insert_meal(conn, food_name="Rice Bowl", kcal=500, protein=40.0, servings=1.0)
        assert meal_id > 0

    def test_today_totals(self, conn: sqlite3.Connection) -> None:
        insert_meal(conn, food_name="Food A", kcal=300, protein=25.0, fat=10.0, carbs=20.0)
        insert_meal(conn, food_name="Food B", kcal=200, protein=15.0)
        totals = get_today_totals(conn)
        assert totals["kcal"] == pytest.approx(500.0)
        assert totals["protein"] == pytest.approx(40.0)
        assert totals["meal_count"] == 2

    def test_today_totals_empty(self, conn: sqlite3.Connection) -> None:
        totals = get_today_totals(conn)
        assert totals["kcal"] == 0
        assert totals["meal_count"] == 0

    def test_meals_range(self, conn: sqlite3.Connection) -> None:
        insert_meal(conn, food_name="Recent Food", kcal=400, protein=30.0)
        rows = get_meals_for_range(conn, days=1)
        assert len(rows) == 1
        assert rows[0]["food_name"] == "Recent Food"


class TestTargets:
    def test_insert_and_retrieve(self, conn: sqlite3.Connection) -> None:
        insert_target(conn, kcal_target=2200, protein_target=220, water_gallons_target=1.5)
        t = get_current_targets(conn)
        assert t is not None
        assert t["kcal_target"] == 2200
        assert t["protein_target"] == 220

    def test_versioned_update(self, conn: sqlite3.Connection) -> None:
        insert_target(conn, kcal_target=2000, protein_target=180, effective_from="2024-01-01")
        insert_target(conn, kcal_target=2200, protein_target=220, effective_from="2025-01-01")
        t = get_current_targets(conn)
        assert t["kcal_target"] == 2200  # most recent wins

    def test_no_targets_returns_none(self, conn: sqlite3.Connection) -> None:
        assert get_current_targets(conn) is None


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------


class TestSeeds:
    def test_seed_foods_populates(self, conn: sqlite3.Connection) -> None:
        n = seed_foods(conn)
        assert n == 9  # 9 baseline foods
        count = conn.execute("SELECT COUNT(*) FROM foods").fetchone()[0]
        assert count == 9

    def test_seed_foods_idempotent(self, conn: sqlite3.Connection) -> None:
        seed_foods(conn)
        n2 = seed_foods(conn)  # second run should skip
        assert n2 == 0

    def test_seed_targets_populates(self, conn: sqlite3.Connection) -> None:
        result = seed_targets(conn)
        assert result is True
        t = get_current_targets(conn)
        assert t is not None
        assert t["kcal_target"] == 2200
        assert t["protein_target"] == 220
        assert t["water_gallons_target"] == 1.5

    def test_seed_targets_idempotent(self, conn: sqlite3.Connection) -> None:
        seed_targets(conn)
        result2 = seed_targets(conn)
        assert result2 is False


# ---------------------------------------------------------------------------
# log_food tool
# ---------------------------------------------------------------------------


class TestLogFood:
    def test_fuzzy_match_single(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_food("honey chipotle", conn=seeded_conn)
        assert "Logged" in result
        assert "551" in result  # kcal
        assert "82.7" in result  # protein

    def test_fuzzy_match_multiple(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_food("burrito", conn=seeded_conn)
        assert "Multiple matches" in result

    def test_no_match(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_food("xyz_unknown_food_xyz", conn=seeded_conn)
        assert "No food matching" in result
        assert "add_food_to_db" in result

    def test_servings_scaling(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_food("honey chipotle", servings=2.0, conn=seeded_conn)
        assert "1102" in result  # 551 * 2

    def test_meal_persisted(self, seeded_conn: sqlite3.Connection) -> None:
        log_food("honey chipotle", conn=seeded_conn)
        totals = get_today_totals(seeded_conn)
        assert totals["meal_count"] == 1
        assert totals["kcal"] == pytest.approx(551.0)


class TestLogKnownFood:
    def test_exact_match(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_known_food("Fairlife Core Power", conn=seeded_conn)
        assert "Logged" in result
        assert "170" in result

    def test_case_insensitive(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_known_food("fairlife core power", conn=seeded_conn)
        assert "Logged" in result

    def test_not_found(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_known_food("Nonexistent Food Item", conn=seeded_conn)
        assert "not found" in result.lower()

    def test_servings_scaling(self, seeded_conn: sqlite3.Connection) -> None:
        result = log_known_food("Fairlife Core Power", servings=2.0, conn=seeded_conn)
        assert "340" in result  # 170 * 2


# ---------------------------------------------------------------------------
# Query tools
# ---------------------------------------------------------------------------


class TestTodaySummary:
    def test_with_meals_and_targets(self, seeded_conn: sqlite3.Connection) -> None:
        insert_meal(seeded_conn, food_name="Test", kcal=1100, protein=110)
        result = today_summary(conn=seeded_conn)
        assert "1100" in result
        assert "110" in result
        assert "2200" in result  # kcal target from seed

    def test_no_meals(self, seeded_conn: sqlite3.Connection) -> None:
        result = today_summary(conn=seeded_conn)
        assert "0" in result

    def test_no_targets(self, conn: sqlite3.Connection) -> None:
        insert_meal(conn, food_name="Test", kcal=500, protein=40)
        result = today_summary(conn=conn)
        assert "no target" in result.lower()


class TestWeeklyRollup:
    def test_empty(self, seeded_conn: sqlite3.Connection) -> None:
        result = weekly_rollup(conn=seeded_conn)
        assert "No meals" in result

    def test_with_data(self, seeded_conn: sqlite3.Connection) -> None:
        insert_meal(seeded_conn, food_name="Food A", kcal=2000, protein=220)
        result = weekly_rollup(conn=seeded_conn)
        assert "2000" in result
        assert "220" in result

    def test_custom_days(self, seeded_conn: sqlite3.Connection) -> None:
        result = weekly_rollup(days=14, conn=seeded_conn)
        assert "14-Day" in result


class TestRecentMeals:
    def test_empty(self, seeded_conn: sqlite3.Connection) -> None:
        result = recent_meals(conn=seeded_conn)
        assert "No meals" in result

    def test_with_data(self, seeded_conn: sqlite3.Connection) -> None:
        insert_meal(seeded_conn, food_name="Breakfast Burrito", kcal=402, protein=36.1)
        result = recent_meals(conn=seeded_conn)
        assert "Breakfast Burrito" in result
        assert "402" in result


# ---------------------------------------------------------------------------
# Foods DB tools
# ---------------------------------------------------------------------------


class TestAddFoodToDb:
    def test_adds_food(self, conn: sqlite3.Connection) -> None:
        result = add_food_to_db("New Food", kcal=300, protein=25, conn=conn)
        assert "Added food" in result
        assert "id" in result.lower()

    def test_duplicate_returns_error(self, conn: sqlite3.Connection) -> None:
        add_food_to_db("Dup Food", kcal=100, protein=10, conn=conn)
        result = add_food_to_db("Dup Food", kcal=200, protein=20, conn=conn)
        assert "Failed" in result


class TestSearchFoods:
    def test_found(self, seeded_conn: sqlite3.Connection) -> None:
        result = search_foods("burrito", conn=seeded_conn)
        assert "burrito" in result.lower()
        assert "Found" in result

    def test_not_found(self, seeded_conn: sqlite3.Connection) -> None:
        result = search_foods("xyznoexist", conn=seeded_conn)
        assert "No foods found" in result


# ---------------------------------------------------------------------------
# Targets tools
# ---------------------------------------------------------------------------


class TestTargetsTools:
    def test_update_and_get(self, conn: sqlite3.Connection) -> None:
        result = update_targets(kcal=2200, protein=220, water_gallons=1.5, conn=conn)
        assert "2200" in result
        assert "220" in result

        result2 = get_targets(conn=conn)
        assert "2200" in result2

    def test_partial_update_inherits(self, conn: sqlite3.Connection) -> None:
        update_targets(kcal=2200, protein=220, conn=conn)
        update_targets(protein=250, conn=conn)  # only update protein
        result = get_targets(conn=conn)
        assert "2200" in result  # kcal inherited
        assert "250" in result  # protein updated

    def test_no_targets(self, conn: sqlite3.Connection) -> None:
        result = get_targets(conn=conn)
        assert "No targets" in result


# ---------------------------------------------------------------------------
# Lose It import tool
# ---------------------------------------------------------------------------


class TestImportLoseitCsv:
    def _write_csv(self, path: Path, rows: list[dict]) -> None:
        fieldnames = ["Date", "Name", "Type", "Quantity", "Unit",
                      "Calories", "Fat (g)", "Protein (g)", "Carbohydrates (g)"]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: row.get(k, "") for k in fieldnames})

    def test_basic_import(self, conn: sqlite3.Connection) -> None:
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            tmp = Path(f.name)
        self._write_csv(tmp, [
            {"Date": "2024-01-15", "Name": "Grilled Chicken", "Type": "Food",
             "Quantity": "1", "Unit": "serving", "Calories": "200",
             "Protein (g)": "35", "Fat (g)": "5", "Carbohydrates (g)": "0"},
        ])
        result = import_loseit_csv(str(tmp), conn=conn)
        assert "1" in result  # 1 meal imported
        assert "Meal entries imported: 1" in result
        # Food should be in DB
        food = get_food_by_name(conn, "Grilled Chicken")
        assert food is not None

    def test_exercise_rows_skipped(self, conn: sqlite3.Connection) -> None:
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            tmp = Path(f.name)
        self._write_csv(tmp, [
            {"Date": "2024-01-15", "Name": "Running", "Type": "Exercise",
             "Calories": "300"},
            {"Date": "2024-01-15", "Name": "Rice", "Type": "Food",
             "Quantity": "1", "Calories": "200", "Protein (g)": "5"},
        ])
        result = import_loseit_csv(str(tmp), conn=conn)
        assert "Meal entries imported: 1" in result

    def test_file_not_found(self, conn: sqlite3.Connection) -> None:
        result = import_loseit_csv("/nonexistent/path/file.csv", conn=conn)
        assert "not found" in result.lower()

    def test_wrong_extension(self, conn: sqlite3.Connection) -> None:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            tmp = Path(f.name)
        result = import_loseit_csv(str(tmp), conn=conn)
        assert ".csv" in result

    def test_duplicate_food_no_double_insert(self, conn: sqlite3.Connection) -> None:
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            tmp = Path(f.name)
        self._write_csv(tmp, [
            {"Date": "2024-01-15", "Name": "Chicken", "Type": "Food",
             "Quantity": "1", "Calories": "200", "Protein (g)": "35"},
            {"Date": "2024-01-16", "Name": "Chicken", "Type": "Food",
             "Quantity": "1", "Calories": "200", "Protein (g)": "35"},
        ])
        result = import_loseit_csv(str(tmp), conn=conn)
        # Two meals but only 1 food entry
        assert "Meal entries imported: 2" in result
        count = conn.execute("SELECT COUNT(*) FROM foods WHERE name='Chicken'").fetchone()[0]
        assert count == 1


# ---------------------------------------------------------------------------
# Macro backfill seed
# ---------------------------------------------------------------------------


class TestMacroBackfill:
    def test_inserts_7_rows(self, conn: sqlite3.Connection) -> None:
        from health_mcp.seeds import seed_macro_backfill
        n = seed_macro_backfill(conn)
        assert n == 7

    def test_idempotent(self, conn: sqlite3.Connection) -> None:
        from health_mcp.seeds import seed_macro_backfill
        seed_macro_backfill(conn)
        n2 = seed_macro_backfill(conn)
        assert n2 == 0

    def test_source_is_backfill(self, conn: sqlite3.Connection) -> None:
        from health_mcp.seeds import seed_macro_backfill
        seed_macro_backfill(conn)
        rows = conn.execute("SELECT * FROM meals WHERE source = 'manual_backfill'").fetchall()
        assert len(rows) == 7

    def test_weekly_rollup_reflects_backfill(self, conn: sqlite3.Connection) -> None:
        from health_mcp.seeds import seed_macro_backfill, seed_targets
        seed_targets(conn)
        seed_macro_backfill(conn)
        result = weekly_rollup(days=10, conn=conn)
        # At least some rows should show up
        assert "2026-04-" in result
