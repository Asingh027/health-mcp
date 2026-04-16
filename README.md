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

### Docker mode (recommended — always-on)

```
┌─────────────────────────────────────────────────────┐
│                  Claude Desktop                      │
│  (conversation, reasoning, natural-language output)  │
└──────────────┬──────────────────────┬───────────────┘
               │  MCP over SSE/HTTP   │  MCP over SSE/HTTP
               ▼                      ▼
  ┌────────────────────┐  ┌────────────────────┐
  │  health-mcp:8001   │  │  hevy-mcp:8002     │
  │  (this repo)       │  │  (mcp-proxy wraps  │
  │  FastMCP + uvicorn │  │   hevy-mcp stdio)  │
  └────────┬───────────┘  └────────────────────┘
           │   Docker volume
  ┌────────▼───────────────────────────────────┐
  │   C:\Users\Avneet\Documents\Health Helper  │
  │   health.db  (SQLite, journal_mode=DELETE) │
  └────────────────────────────────────────────┘
```

Both containers have `restart: always` — they come back automatically when
Docker Desktop starts at Windows login.

### Local dev mode (stdio, for development only)

```
┌─────────────────────────────────────────────────────┐
│                  Claude Desktop                      │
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
```

## Install — Docker mode (recommended)

### Prerequisites

- [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/)
  with **Start Docker Desktop when you log in** enabled
  (Settings → General → "Start Docker Desktop when you log in")
- A Hevy API key (Settings → Developer in the Hevy app)

### Steps

```bash
git clone https://github.com/avneet/health-mcp
cd health-mcp
cp .env.example .env
# Edit .env and fill in your HEVY_API_KEY
```

Start both containers:

```bash
docker compose up -d
docker compose ps   # both should be "Up (healthy)" after ~40 s
```

### Register with Claude Desktop (Docker mode)

Replace the `mcpServers` block in `%APPDATA%\Claude\claude_desktop_config.json`
with the SSE URL format:

```json
{
  "mcpServers": {
    "health-mcp": {
      "url": "http://127.0.0.1:8001/sse"
    },
    "hevy-mcp": {
      "url": "http://127.0.0.1:8002/sse"
    },
    "alpaca-mcp": {
      "url": "http://127.0.0.1:8003/sse"
    }
  }
}
```

Restart Claude Desktop. The servers connect over HTTP instead of spawning
subprocesses.

### Daily operations

```bash
# Start / stop the stack
docker compose up -d
docker compose down

# Watch logs
docker compose logs -f health-mcp
docker compose logs -f hevy-mcp

# Rebuild after a code change to health-mcp
docker compose up -d --build health-mcp
```

---

## Migrate from stdio to Docker

If you previously had the stdio-based config, follow these steps **in order**:

1. **Stop Claude Desktop** — this releases the SQLite file lock on `health.db`.

2. **Delete the stale WAL files** from Windows. Open PowerShell and run:
   ```powershell
   Remove-Item "C:\Users\Avneet\Documents\Health Helper\health.db-wal",
               "C:\Users\Avneet\Documents\Health Helper\health.db-shm" `
               -ErrorAction SilentlyContinue
   ```
   > **Why:** SQLite in WAL mode leaves behind `.db-shm` and `.db-wal` files.
   > Docker Desktop on Windows can't `mmap()` them (WSL2/DrvFS limitation).
   > The container uses `journal_mode=DELETE` which avoids this entirely, but
   > the leftover WAL files must be cleared once before the first Docker run.

3. **Update `claude_desktop_config.json`** with the URL-based snippet above.

4. **Start the Docker stack:**
   ```bash
   docker compose up -d
   ```

5. **Start Claude Desktop.** It now connects to the running containers over
   HTTP instead of spawning subprocesses.

---

## Install — local dev mode (stdio)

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

### Register with Claude Desktop (stdio mode)

Add this to `%APPDATA%\Claude\claude_desktop_config.json`:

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

> **Note:** `uv run health-mcp` (no flag) starts in stdio mode.
> `uv run health-mcp --transport sse` starts an HTTP/SSE server on port 8001
> (useful for local testing outside Docker).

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
uv run pytest tests/ -v              # 46 tests, all in-memory SQLite (no Docker needed)
uv run health-mcp                    # stdio mode (default) — for local debugging
uv run health-mcp --transport sse    # SSE mode on 127.0.0.1:8001 — test without Docker
```

## License

MIT
