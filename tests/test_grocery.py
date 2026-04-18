"""Tests for grocery list tools — all use in-memory SQLite."""

from __future__ import annotations

import sqlite3

import pytest

from health_mcp.db import init_db
from health_mcp.seeds import seed_grocery_items
from health_mcp.tools.grocery import (
    add_grocery_item,
    add_grocery_items_bulk,
    check_grocery_item,
    clear_grocery_list,
    get_grocery_list,
    remove_grocery_item,
)


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


@pytest.fixture()
def seeded_conn(conn: sqlite3.Connection) -> sqlite3.Connection:
    seed_grocery_items(conn)
    return conn


# ---------------------------------------------------------------------------
# add_grocery_item
# ---------------------------------------------------------------------------

class TestAddGroceryItem:
    def test_basic_add(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_item("Greek yogurt", category="dairy", conn=conn)
        assert "Added to grocery list" in result
        assert "dairy" in result
        assert "Greek yogurt" in result

    def test_with_quantity_and_notes(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_item("Oat flour", category="pantry", quantity="2 lb", notes="bulk section", conn=conn)
        assert "2 lb" in result
        assert "bulk section" in result

    def test_invalid_category_defaults_to_other(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_item("Mystery item", category="xyzinvalid", conn=conn)
        assert "other" in result

    def test_id_assigned(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_item("Item A", conn=conn)
        assert "id 1" in result.lower() or "id" in result.lower()


# ---------------------------------------------------------------------------
# add_grocery_items_bulk
# ---------------------------------------------------------------------------

class TestAddGroceryItemsBulk:
    def test_adds_multiple(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_items_bulk(
            [{"item": "Spinach", "category": "produce"},
             {"item": "Protein powder", "category": "protein", "quantity": "5 lb"}],
            conn=conn,
        )
        assert "2 item(s) added" in result

    def test_json_string_input(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_items_bulk(
            '[{"item": "Blueberries", "category": "produce"}]',
            conn=conn,
        )
        assert "1 item(s) added" in result

    def test_invalid_json(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_items_bulk("not valid json", conn=conn)
        assert "Invalid JSON" in result

    def test_entry_missing_item_key(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_items_bulk([{"category": "produce"}], conn=conn)
        assert "0 item(s) added" in result

    def test_not_a_list(self, conn: sqlite3.Connection) -> None:
        result = add_grocery_items_bulk({"item": "Yogurt"}, conn=conn)  # type: ignore[arg-type]
        assert "Expected a list" in result


# ---------------------------------------------------------------------------
# get_grocery_list
# ---------------------------------------------------------------------------

class TestGetGroceryList:
    def test_empty_list(self, conn: sqlite3.Connection) -> None:
        result = get_grocery_list(conn=conn)
        assert "No items needed" in result

    def test_shows_unchecked_by_default(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_grocery_list(conn=seeded_conn)
        assert "[ ]" in result  # unchecked items
        assert "needed" in result

    def test_grouped_by_category(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_grocery_list(conn=seeded_conn)
        # Seeds include produce, protein, dairy, pantry, supplements
        assert "PRODUCE" in result
        assert "PANTRY" in result

    def test_include_checked(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Eggs", category="dairy", conn=conn)
        check_grocery_item("Eggs", conn=conn)
        result_unchecked = get_grocery_list(include_checked=False, conn=conn)
        result_all = get_grocery_list(include_checked=True, conn=conn)
        assert "No items needed" in result_unchecked
        assert "Eggs" in result_all
        assert "[x]" in result_all


# ---------------------------------------------------------------------------
# check_grocery_item
# ---------------------------------------------------------------------------

class TestCheckGroceryItem:
    def test_check_by_id(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Milk", category="dairy", conn=conn)
        result = check_grocery_item("1", conn=conn)
        assert "Marked as bought" in result

    def test_check_by_name(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Blueberries", category="produce", conn=conn)
        result = check_grocery_item("blue", conn=conn)
        assert "Marked as bought" in result
        assert "Blueberries" in result

    def test_already_checked(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Spinach", conn=conn)
        check_grocery_item("1", conn=conn)
        result = check_grocery_item("1", conn=conn)
        assert "already marked" in result

    def test_not_found(self, conn: sqlite3.Connection) -> None:
        result = check_grocery_item("nonexistent_item_xyz", conn=conn)
        assert "No grocery item found" in result


# ---------------------------------------------------------------------------
# remove_grocery_item
# ---------------------------------------------------------------------------

class TestRemoveGroceryItem:
    def test_remove_by_name(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Oat milk", category="dairy", conn=conn)
        result = remove_grocery_item("oat", conn=conn)
        assert "Removed" in result
        assert "Oat milk" in result

    def test_remove_by_id(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Almonds", conn=conn)
        result = remove_grocery_item("1", conn=conn)
        assert "Removed" in result

    def test_not_found(self, conn: sqlite3.Connection) -> None:
        result = remove_grocery_item("xyz_missing", conn=conn)
        assert "No grocery item found" in result

    def test_item_gone_after_remove(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Cashews", conn=conn)
        remove_grocery_item("Cashews", conn=conn)
        result = get_grocery_list(include_checked=True, conn=conn)
        assert "Cashews" not in result


# ---------------------------------------------------------------------------
# clear_grocery_list
# ---------------------------------------------------------------------------

class TestClearGroceryList:
    def test_clear_checked_only(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Item A", conn=conn)
        add_grocery_item("Item B", conn=conn)
        check_grocery_item("Item A", conn=conn)
        result = clear_grocery_list(checked_only=True, conn=conn)
        assert "1 bought items" in result
        # Item B should still be there
        remaining = get_grocery_list(conn=conn)
        assert "Item B" in remaining

    def test_clear_all(self, conn: sqlite3.Connection) -> None:
        add_grocery_item("Item A", conn=conn)
        add_grocery_item("Item B", conn=conn)
        result = clear_grocery_list(checked_only=False, conn=conn)
        assert "2 all items" in result
        remaining = get_grocery_list(include_checked=True, conn=conn)
        assert "Grocery list is empty" in remaining

    def test_clear_empty_list(self, conn: sqlite3.Connection) -> None:
        result = clear_grocery_list(checked_only=True, conn=conn)
        assert "0 bought items" in result


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------

class TestGrocerySeeds:
    def test_seeds_load_8_items(self, conn: sqlite3.Connection) -> None:
        n = seed_grocery_items(conn)
        assert n == 8

    def test_seeds_idempotent(self, conn: sqlite3.Connection) -> None:
        seed_grocery_items(conn)
        n2 = seed_grocery_items(conn)
        assert n2 == 0

    def test_seed_categories_present(self, seeded_conn: sqlite3.Connection) -> None:
        result = get_grocery_list(conn=seeded_conn)
        assert "SUPPLEMENTS" in result
        assert "DAIRY" in result
        assert "PROTEIN" in result
