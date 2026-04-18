"""Grocery list management tools.

The grocery list lives in the ``grocery_items`` table. Items are grouped by
category: produce, protein, dairy, pantry, supplements, other.

``add_grocery_item``        — add a single item
``add_grocery_items_bulk``  — bulk-add from a JSON list
``get_grocery_list``        — view current list grouped by category
``check_grocery_item``      — mark an item as bought
``remove_grocery_item``     — delete an item from the list
``clear_grocery_list``      — purge bought items (or the whole list)
"""

from __future__ import annotations

import json
import sqlite3

from health_mcp.db import (
    check_grocery_item as _check,
    clear_grocery_items,
    delete_grocery_item,
    find_grocery_item,
    get_connection,
    get_grocery_items,
    init_db,
    insert_grocery_item,
)

VALID_CATEGORIES = {"produce", "protein", "dairy", "pantry", "supplements", "other"}


def _normalise_category(cat: str) -> str:
    c = cat.strip().lower()
    return c if c in VALID_CATEGORIES else "other"


def add_grocery_item(
    item: str,
    category: str = "other",
    quantity: str | None = None,
    notes: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Add a single item to the grocery list.

    Args:
        item: Item name, e.g. "Greek yogurt".
        category: One of produce, protein, dairy, pantry, supplements, other.
        quantity: Free-text quantity, e.g. "2 bags", "1 lb". Optional.
        notes: Any extra notes. Optional.
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation with the assigned item id.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    cat = _normalise_category(category)
    item_id = insert_grocery_item(_conn, item=item, category=cat, quantity=quantity, notes=notes)

    qty_str = f"  Qty: {quantity}" if quantity else ""
    notes_str = f"  Notes: {notes}" if notes else ""
    return (
        f"Added to grocery list (id {item_id}):\n"
        f"  [{cat}] {item}{qty_str}{notes_str}"
    )


def add_grocery_items_bulk(
    items: list[dict] | str,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Bulk-add grocery items from a list of dicts.

    Each dict must have an ``item`` key. Optional keys: ``category``,
    ``quantity``, ``notes``.

    Args:
        items: A list of dicts, or a JSON string representing such a list.
               Example: [{"item": "oat flour", "category": "pantry", "quantity": "2 lb"}]
        conn: Optional DB connection (injected by tests).

    Returns:
        Summary of items added.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    if isinstance(items, str):
        try:
            items = json.loads(items)
        except json.JSONDecodeError as exc:
            return f"Invalid JSON: {exc}"

    if not isinstance(items, list):
        return "Expected a list of dicts, e.g. [{\"item\": \"oat flour\", \"category\": \"pantry\"}]"

    added = []
    errors = []
    for entry in items:
        if not isinstance(entry, dict) or "item" not in entry:
            errors.append(f"Skipped invalid entry: {entry}")
            continue
        cat = _normalise_category(entry.get("category", "other"))
        try:
            item_id = insert_grocery_item(
                _conn,
                item=entry["item"],
                category=cat,
                quantity=entry.get("quantity"),
                notes=entry.get("notes"),
            )
            added.append(f"  [{item_id}] [{cat}] {entry['item']}")
        except Exception as exc:
            errors.append(f"  Failed to add '{entry.get('item')}': {exc}")

    lines = [f"Bulk grocery add: {len(added)} item(s) added."]
    lines.extend(added)
    if errors:
        lines.append(f"\nWarnings ({len(errors)}):")
        lines.extend(errors)
    return "\n".join(lines)


def get_grocery_list(
    include_checked: bool = False,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Return the grocery list grouped by category.

    Args:
        include_checked: If True, show bought items too. Defaults to False
                         (only unchecked/needed items).
        conn: Optional DB connection (injected by tests).

    Returns:
        Human-readable grocery list string.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    rows = get_grocery_items(_conn, include_checked=include_checked)
    if not rows:
        if include_checked:
            return "Grocery list is empty."
        return "No items needed. Add some with `add_grocery_item` or check `get_grocery_list(include_checked=True)`."

    # Group by category
    by_cat: dict[str, list[dict]] = {}
    for row in rows:
        by_cat.setdefault(row["category"], []).append(row)

    cat_order = ["produce", "protein", "dairy", "pantry", "supplements", "other"]
    lines = [f"=== Grocery List ({'all items' if include_checked else 'needed only'}) ===\n"]

    for cat in cat_order:
        if cat not in by_cat:
            continue
        lines.append(f"  {cat.upper()}")
        for item in by_cat[cat]:
            check_mark = "[x]" if item["checked"] else "[ ]"
            qty_str = f"  ({item['quantity']})" if item["quantity"] else ""
            notes_str = f"  — {item['notes']}" if item["notes"] else ""
            lines.append(f"    {check_mark} [{item['id']}] {item['item']}{qty_str}{notes_str}")

    unchecked_count = sum(1 for r in rows if not r["checked"])
    checked_count = sum(1 for r in rows if r["checked"])
    lines.append(f"\n  {unchecked_count} needed, {checked_count} bought")
    return "\n".join(lines)


def check_grocery_item(
    item_id_or_name: str | int,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Mark a grocery item as bought.

    Args:
        item_id_or_name: Integer id (e.g. 3) or partial name (e.g. "yogurt").
                         If a name matches multiple items, the first unchecked
                         match is checked.
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation string or "not found" message.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    row = find_grocery_item(_conn, item_id_or_name)
    if row is None:
        return f"No grocery item found matching '{item_id_or_name}'."

    if row["checked"]:
        return f"'{row['item']}' is already marked as bought (id {row['id']})."

    _check(_conn, row["id"])
    return f"Marked as bought: [{row['id']}] {row['item']}"


def remove_grocery_item(
    item_id_or_name: str | int,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Delete a grocery item from the list.

    Args:
        item_id_or_name: Integer id or partial name match.
        conn: Optional DB connection (injected by tests).

    Returns:
        Confirmation or "not found" message.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    row = find_grocery_item(_conn, item_id_or_name)
    if row is None:
        return f"No grocery item found matching '{item_id_or_name}'."

    delete_grocery_item(_conn, row["id"])
    return f"Removed from grocery list: [{row['id']}] {row['item']}"


def clear_grocery_list(
    checked_only: bool = True,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Remove bought items (or the entire grocery list).

    Args:
        checked_only: If True (default), only remove items marked as bought.
                      If False, clear the entire list.
        conn: Optional DB connection (injected by tests).

    Returns:
        How many items were removed.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    count = clear_grocery_items(_conn, checked_only=checked_only)
    scope = "bought items" if checked_only else "all items"
    return f"Cleared {count} {scope} from the grocery list."
