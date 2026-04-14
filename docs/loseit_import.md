# Lose It! CSV Import — Research & Usage Guide

## Research Findings (April 2026)

### What Lose It Exports

Lose It Premium lets you export your food log as a CSV file from their web app.
The export is available **one week at a time** (you cannot export all-time data in a single click).

**Export contents:**
- Every food item logged that week, with date, quantity, and nutritional info
- Exercise entries (these are included but skipped by the importer — only Food rows are imported)
- No recipe breakdown — recipes you've created appear as a single line item using the recipe's name and total macros

**CSV columns (verified format):**

| Column | Type | Notes |
|--------|------|-------|
| `Date` | YYYY-MM-DD | Log date |
| `Name` | string | Food or exercise name |
| `Type` | "Food" / "Exercise" | Used to filter rows |
| `Quantity` | float | Number of servings |
| `Unit` | string | Serving unit (e.g. "serving", "cup", "g") |
| `Calories` | float | Total for the logged quantity |
| `Fat (g)` | float | Total fat for the logged quantity |
| `Protein (g)` | float | Total protein |
| `Carbohydrates (g)` | float | Total carbs |
| `Saturated Fat (g)` | float | |
| `Sugars (g)` | float | |
| `Fiber (g)` | float | |
| `Cholesterol (mg)` | float | |
| `Sodium (mg)` | float | |

**Important:** Calorie/macro values in the CSV are **totals for the quantity logged** (not per serving).
The importer divides by quantity to derive per-serving values for the foods table.

### Limitations

- **One week per file** — you must export each week separately and run the importer once per file.
- **No timestamp** — Lose It only exports the date, not the meal time. All imported meals get a synthetic timestamp of 12:00:00.
- **Custom recipes flatten** — if you log "My Chicken Wrap (homemade recipe)", the export shows it as one line with the recipe's total macros. The recipe's individual ingredients are not exported.
- **No API** — Lose It does not have a public API for data access. Web scraping is possible but fragile and violates their ToS.
- **Premium required** — the CSV export feature is behind Lose It Premium. Free tier users cannot export.

---

## Manual Export Steps (Step-by-Step)

> Follow these steps exactly. Takes ~2 minutes per week of data.

### On the Lose It web app (loseit.com)

1. Open a browser and go to **https://www.loseit.com**
2. Sign in to your account
3. Click **"Reports"** in the top navigation bar
4. In the left sidebar, under **"Summaries"**, click **"Weekly"**
5. The page shows the current week's summary. To navigate to a previous week, click the **left arrow** next to the date range at the top of the report
6. Once you're on the week you want, click the **"Export to Spreadsheet"** button in the top-right corner of the report
7. A CSV file will download to your browser's default Downloads folder (usually `C:\Users\<you>\Downloads\`)
8. The file is named something like `Lose It! Week of Jan 15, 2024.csv`

### Repeat for each week

Repeat steps 5–8 for every week you want to import. You can queue them all up in your Downloads folder and run the importer once per file.

### Optional: Enable weekly email with CSV attachment

1. Go to **Settings** (gear icon, top right)
2. Click **"Email Reports"**
3. Set the frequency to **"Weekly"**
4. Check the box for **"Include Spreadsheet Attachment"**
5. Lose It will email you a CSV every Monday for the previous week — no manual export needed going forward

---

## Running the Import

Once you have a CSV file, use the `import_loseit` tool in Claude Desktop:

```
import_loseit("C:\\Users\\Avneet\\Downloads\\Lose It! Week of Jan 15, 2024.csv")
```

Or via the MCP tool call if using the server directly:

```python
import_loseit_csv(r"C:\Users\Avneet\Downloads\Lose It! Week of Jan 15, 2024.csv")
```

The importer will:
- Add any new food names to the foods database (with per-serving macros)
- Create one meal log entry per food row
- Skip Exercise rows
- Report a summary: foods added, meals imported, warnings

**Warning:** Running the same file twice imports duplicate meals. If you accidentally double-import, you'll need to manually delete from the meals table:

```sql
-- Connect to the DB and delete loseit-sourced meals for a date range
DELETE FROM meals WHERE source = 'loseit' AND date(timestamp) = '2024-01-15';
```

---

## Alternatives If You Don't Have Lose It Premium

| Option | Effort | Notes |
|--------|--------|-------|
| `add_food_to_db` + `log_known_food_entry` | Low | Best for meal-prep staples you eat repeatedly |
| `log_food_entry` with free text | Low | Fuzzy-matches known foods, guides you to add unknowns |
| Manual CSV creation | Medium | Create a CSV matching the Lose It format and run the importer |
| MyFitnessPal export → remap columns | High | MFP's CSV format differs; would need a column-mapping step |
| Browser scraping of Lose It | Very High | Fragile, ToS violation, not recommended |

---

## Technical Notes for Developers

The importer lives in `src/health_mcp/tools/loseit.py`.

Column name matching is case-insensitive and strip-whitespace tolerant, so minor formatting differences in the CSV header row are handled automatically. The `_COL_*` constants at the top of the file define the expected column names — update them if Lose It changes their export format.
