"""Lose It! CSV import tool.

Parses a Lose It Premium weekly CSV export and bulk-imports the food log into
the local health-mcp database.

Export format
-------------
Lose It exports a CSV with the following columns (verified against actual
exports, see ``docs/loseit_import.md`` for full details):

    Date, Name, Type, Quantity, Unit, Calories, Fat (g), Protein (g),
    Carbohydrates (g), Saturated Fat (g), Sugars (g), Fiber (g),
    Cholesterol (mg), Sodium (mg)

The ``Type`` column distinguishes Food entries from Exercise entries.
Only rows where ``Type`` is "Food" are imported.

Manual export steps
-------------------
See ``docs/loseit_import.md`` for step-by-step Lose It export instructions.
"""

from __future__ import annotations

import csv
import logging
import sqlite3
from pathlib import Path

from health_mcp.db import (
    get_connection,
    get_food_by_name,
    init_db,
    insert_food,
    insert_meal,
)

logger = logging.getLogger(__name__)

# Column names as they appear in the Lose It CSV export.
# The parser normalises header names (strips whitespace, lowercases) before
# matching, so minor formatting differences are handled automatically.
_COL_DATE = "date"
_COL_NAME = "name"
_COL_TYPE = "type"
_COL_QUANTITY = "quantity"
_COL_UNIT = "unit"
_COL_CALORIES = "calories"
_COL_FAT = "fat (g)"
_COL_PROTEIN = "protein (g)"
_COL_CARBS = "carbohydrates (g)"


def _normalise_headers(raw_headers: list[str]) -> dict[str, str]:
    """Return a mapping from normalised → original header for a CSV row."""
    return {h.strip().lower(): h for h in raw_headers}


def _safe_float(value: str) -> float | None:
    """Parse a CSV string as float; return ``None`` if blank or non-numeric."""
    v = value.strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def import_loseit_csv(
    file_path: str,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Import a Lose It Premium weekly CSV export into the health database.

    Behaviour:
    - Only imports rows where the ``Type`` column equals "Food" (skips
      Exercise rows and totals).
    - For each food name encountered, looks up the foods table. If not found,
      a new entry is created using the first occurrence's macro data as the
      canonical per-serving values.
    - Each row becomes one meal log entry with the date from the CSV.
    - Duplicate imports are *not* de-duplicated at this stage; run the same
      import twice and you get double entries. Wipe and re-import if needed.

    Args:
        file_path: Absolute path to the exported CSV file.
        conn: Optional DB connection (injected by tests).

    Returns:
        A summary string: how many foods and meals were imported, plus any
        warnings.
    """
    _conn = conn or get_connection()
    if conn is None:
        init_db(_conn)

    path = Path(file_path)
    if not path.exists():
        return f"File not found: {file_path}"
    if path.suffix.lower() != ".csv":
        return f"Expected a .csv file, got: {path.suffix}"

    foods_added = 0
    meals_added = 0
    skipped = 0
    warnings: list[str] = []

    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None:
                return "CSV file appears to be empty or has no headers."

            # Build a normalised → original mapping for flexible column access
            norm = _normalise_headers(list(reader.fieldnames))

            # Verify required columns are present
            required = {_COL_DATE, _COL_NAME, _COL_TYPE, _COL_CALORIES}
            missing = required - set(norm.keys())
            if missing:
                return (
                    f"CSV is missing required columns: {missing}\n"
                    "Make sure you exported from Lose It's web app (loseit.com → "
                    "Reports → Weekly → Export to Spreadsheet)."
                )

            for row_num, row in enumerate(reader, start=2):
                row_type = row.get(norm.get(_COL_TYPE, ""), "").strip().lower()
                if row_type != "food":
                    skipped += 1
                    continue

                name = row.get(norm.get(_COL_NAME, ""), "").strip()
                date = row.get(norm.get(_COL_DATE, ""), "").strip()
                calories = _safe_float(row.get(norm.get(_COL_CALORIES, ""), ""))
                protein = _safe_float(row.get(norm.get(_COL_PROTEIN, ""), ""))
                fat = _safe_float(row.get(norm.get(_COL_FAT, ""), ""))
                carbs = _safe_float(row.get(norm.get(_COL_CARBS, ""), ""))
                quantity = _safe_float(row.get(norm.get(_COL_QUANTITY, ""), "")) or 1.0
                unit = row.get(norm.get(_COL_UNIT, ""), "serving").strip() or "serving"

                if not name or calories is None:
                    warnings.append(f"Row {row_num}: missing name or calories, skipped.")
                    skipped += 1
                    continue

                # Upsert food into foods table
                food_row = get_food_by_name(_conn, name)
                if food_row is None:
                    try:
                        # Per-serving macros: divide by quantity so the DB entry
                        # represents 1 serving regardless of how many were logged
                        insert_food(
                            _conn,
                            name=name,
                            kcal=round(calories / quantity, 2),
                            protein=round((protein or 0) / quantity, 2),
                            fat=round(fat / quantity, 2) if fat is not None else None,
                            carbs=round(carbs / quantity, 2) if carbs is not None else None,
                            serving_unit=unit,
                            source="loseit",
                        )
                        foods_added += 1
                        food_row = get_food_by_name(_conn, name)
                    except Exception as exc:
                        warnings.append(f"Row {row_num}: could not add food '{name}': {exc}")

                # Log the meal
                food_id = food_row["id"] if food_row else None
                timestamp = f"{date} 12:00:00"  # Lose It doesn't export time
                insert_meal(
                    _conn,
                    food_name=name,
                    food_id=food_id,
                    kcal=calories,
                    protein=protein or 0.0,
                    fat=fat,
                    carbs=carbs,
                    servings=quantity,
                    source="loseit",
                    timestamp=timestamp,
                )
                meals_added += 1

    except Exception as exc:
        return f"Failed to parse CSV: {exc}"

    summary_lines = [
        f"Lose It import complete:",
        f"  Foods added to DB: {foods_added}",
        f"  Meal entries imported: {meals_added}",
        f"  Rows skipped (exercise/totals/blanks): {skipped}",
    ]
    if warnings:
        summary_lines.append(f"  Warnings ({len(warnings)}):")
        for w in warnings[:10]:
            summary_lines.append(f"    {w}")
        if len(warnings) > 10:
            summary_lines.append(f"    … and {len(warnings) - 10} more.")

    return "\n".join(summary_lines)
