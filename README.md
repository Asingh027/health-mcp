# health-mcp

Personal health and macro tracking MCP server for Claude Desktop. Log meals,
query daily macros against your targets, manage a known-foods database, and
import history from Lose It. Designed to run alongside the
[Hevy MCP server](https://www.hevy.com/) so you can ask Claude cross-domain
questions like "did I hit my protein target on my heaviest lifting days this
month?"

## Why MCP instead of a CLI or web UI?

The interface *is* Claude. You talk to it naturally, and it calls the right
tools — no commands to memorise, no dashboards to open. MCP lets two servers
(health + Hevy) share a single conversation context, so cross-domain queries
("what did I eat the day before my best bench press set?") just work without
any custom integration code.

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                  Claude Desktop                      │
│  (conversation, reasoning, natural-language output)  │
└───────────────────────┬─────────────────────────────┘
                        │  MCP stdio transport
          ┌─────────────┴───────────────┐
          │                             │
   ┌──────▼──────┐               ┌──────▼──────┐
   │ health-mcp  │               │  Hevy MCP   │
   │  (this repo)│               │ (official)  │
   └──────┬──────┘               └─────────────┘
          │
   ┌──────▼────────────────────────────────────────┐
   │          SQLite  (health.db)                  │
   │  foods │ meals │ targets                      │
   └───────────────────────────────────────────────┘
          │
   ┌──────▼──────────┐    ┌───────────────────────┐
   │  Lose It CSV    │    │  USDA FoodData Central │
   │  (import tool)  │    │  (Phase 1B — stub)     │
   └─────────────────┘    └───────────────────────┘
```

## Install

### Prerequisites

- [uv](https://docs.astral.sh/uv/) (`pip install uv` or use the installer)
- Python 3.11+
- Claude Desktop

### Steps

```bash
git clone https://github.com/avneet/health-mcp
cd health-mcp
uv sync
```

The database is created automatically at first launch:
`C:\Users\<you>\Documents\Health Helper\health.db`

To use a different path, set `HEALTH_DB_PATH` in a `.env` file:

```
HEALTH_DB_PATH=C:\path\to\your\health.db
```

### Register with Claude Desktop

Add this to `%APPDATA%\Claude\claude_desktop_config.json` (create if it
doesn't exist):

```json
{
  "mcpServers": {
    "health-mcp": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\Users\\Avneet\\Documents\\Projects\\health-mcp",
        "run",
        "health-mcp"
      ]
    }
  }
}
```

Restart Claude Desktop. The server will appear as a connected tool provider.

> **Note:** If `uv` is not on the PATH that Claude Desktop sees, replace
> `"command": "uv"` with the full path (find it with `where uv` in a terminal).

---

## Tools

| Tool | Description |
|------|-------------|
| `log_food_entry(description, servings, meal_type)` | Log food by free-text. Fuzzy-matches known foods; returns options if ambiguous. |
| `log_known_food_entry(food_name, servings, meal_type)` | Fast-path for staples — exact name match, fails loudly if not found. |
| `get_today_summary()` | Today's kcal/protein/fat/carbs vs targets with % and delta. |
| `get_weekly_rollup(days=7)` | Per-day breakdown, averages, and target hit rate for last N days. |
| `get_recent_meals(days=3)` | Meal log for the past N days formatted for reading. |
| `add_food(name, kcal, protein, fat, carbs, serving_unit, notes)` | Add a new food to the database. |
| `search_foods_db(query)` | Fuzzy search the known-foods database. |
| `set_targets(kcal, protein, fat, carbs, water_gallons)` | Update targets (versioned — history preserved). |
| `show_targets()` | Return current effective daily targets. |
| `import_loseit(file_path)` | Import a Lose It Premium weekly CSV export. |

## Resources (read-only context)

| URI | Contents |
|-----|----------|
| `health://targets/current` | Current targets as JSON |
| `health://today` | Today's macro totals as JSON |
| `health://staples` | Seeded baseline foods as JSON |

---

## Seeded Baseline Foods

The following foods are pre-loaded on first launch (Avneet's meal-prep
staples):

| Food | kcal | Protein |
|------|------|---------|
| Honey Chipotle Chicken Burrito (HCCB) | 551 | 82.7g |
| Breakfast Burrito | 402 | 36.1g |
| Butter Chicken Burrito | 456 | 53.3g |
| Korean BBQ Wraps | 690 | 51g |
| GreenLane Buffalo Caesar w/ Double Chicken | 500 | 39g |
| GreenLane Sweet Potato Bowl w/ Rosemary Chicken | 720 | 63g |
| Fresh Kitchen #6 Bowl | 720 | 64g |
| Zukku Salmon Avocado Roll | 160 | 8g |
| Fairlife Core Power | 170 | 26g |

Default targets: **2200 kcal / 220g protein / 1.5 gal water/day**

---

## Lose It Import Workflow

1. Go to [loseit.com](https://www.loseit.com) → Reports → Weekly
2. Navigate to the week you want
3. Click **"Export to Spreadsheet"** — a CSV downloads to your Downloads folder
4. In Claude Desktop:

```
import_loseit("C:\\Users\\Avneet\\Downloads\\Lose It! Week of Jan 15, 2024.csv")
```

See [`docs/loseit_import.md`](docs/loseit_import.md) for full details,
column reference, and alternatives if you don't have Lose It Premium.

---

## Companion: Hevy MCP

This server is designed to run **side-by-side** with the
[Hevy MCP server](https://www.hevy.com/). With both connected to Claude
Desktop, you can ask cross-domain questions:

- "What did I eat on my last max-effort squat day?"
- "Does my protein intake correlate with my strength progression this month?"
- "Show me calories and total volume for the past 2 weeks side by side."

Claude sees tools from both servers in the same conversation and calls them
together as needed — no custom integration code required.

---

## Phase Roadmap

| Phase | Feature | Status |
|-------|---------|--------|
| 1A | Core logging, SQLite, MCP server, Lose It import | ✅ Done |
| 1B | USDA FoodData Central lookup for unknown foods | Stub in `usda.py` |
| 2 | Lose It bidirectional sync, water tracking tool | Planned |
| 2 | Hevy cross-join query examples / prompt templates | Planned |

---

## Development

```bash
uv run pytest tests/ -v   # run tests (46 tests, all in-memory SQLite)
uv run health-mcp         # start the server manually (stdio, for debugging)
```

## License

MIT
