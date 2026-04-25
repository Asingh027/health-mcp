"""Telegram command listener for health-mcp.

Runs as a background daemon thread, long-polling getUpdates every 30 s.
Responds only to messages from the configured CHAT_ID.

Commands:
  /water [oz]  — log water (default 32 oz), reply with progress
  /status      — today's macros + water vs targets
  /grocery     — push grocery list to Telegram
"""

from __future__ import annotations

import logging
import os
import time
import threading
from datetime import datetime

logger = logging.getLogger("health_mcp.telegram_commands")

BOT_TOKEN: str = os.environ.get(
    "TELEGRAM_BOT_TOKEN", "REDACTED_TELEGRAM_BOT_TOKEN"
)
CHAT_ID: int = int(os.environ.get("TELEGRAM_CHAT_ID", "REDACTED_TELEGRAM_CHAT_ID"))

_WATER_TARGET_OZ: float = 192.0  # 1.5 gallons
_WATER_DEFAULT_OZ: float = 32.0
_POLL_TIMEOUT: int = 30       # Telegram long-poll timeout (seconds)
_REQUEST_TIMEOUT: int = 35    # requests socket timeout — must exceed _POLL_TIMEOUT


# ---------------------------------------------------------------------------
# Pure helpers (testable without HTTP or DB)
# ---------------------------------------------------------------------------

def _progress_bar(total_oz: float, target_oz: float, glasses: int = 6) -> str:
    """Return a 6-glass emoji progress bar for water intake."""
    oz_per_glass = target_oz / glasses if glasses else 1
    filled = min(glasses, int(total_oz / oz_per_glass))
    return "🟦" * filled + "⬜" * (glasses - filled)


def _water_reply(logged_oz: float, total_oz: float, target_oz: float) -> str:
    pct = min(100, int(total_oz / target_oz * 100)) if target_oz else 0
    bar = _progress_bar(total_oz, target_oz)
    return (
        f"💧 Logged {logged_oz:.0f} oz → today: {total_oz:.0f} / {target_oz:.0f} oz ({pct}%)\n{bar}"
    )


# ---------------------------------------------------------------------------
# Telegram API helpers
# ---------------------------------------------------------------------------

def _send_reply(chat_id: int, text: str) -> None:
    import requests  # lazy — server still starts if requests missing
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
    except Exception as exc:
        logger.warning("Failed to send Telegram reply: %s", exc)


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

def _cmd_water(chat_id: int, args: str) -> None:
    from health_mcp.db import (
        get_connection, get_current_targets, get_water_today, init_db, insert_water
    )
    try:
        amount_oz = float(args.strip()) if args.strip() else _WATER_DEFAULT_OZ
    except ValueError:
        amount_oz = _WATER_DEFAULT_OZ

    conn = get_connection()
    init_db(conn)
    insert_water(conn, amount_oz=amount_oz)
    total = get_water_today(conn)

    targets = get_current_targets(conn)
    target_oz = (
        targets["water_gallons_target"] * 128.0
        if targets and targets.get("water_gallons_target")
        else _WATER_TARGET_OZ
    )

    _send_reply(chat_id, _water_reply(amount_oz, total, target_oz))


def _cmd_status(chat_id: int) -> None:
    from health_mcp.db import (
        get_connection, get_current_targets, get_today_totals, get_water_today, init_db
    )
    conn = get_connection()
    init_db(conn)

    totals = get_today_totals(conn)
    targets = get_current_targets(conn) or {}
    water_oz = get_water_today(conn)

    kcal = totals.get("kcal", 0.0)
    protein = totals.get("protein", 0.0)
    kcal_target = targets.get("kcal_target") or 2200
    protein_target = targets.get("protein_target") or 220
    water_target_oz = (targets.get("water_gallons_target") or 1.5) * 128.0

    kcal_pct = int(kcal / kcal_target * 100) if kcal_target else 0
    protein_pct = int(protein / protein_target * 100) if protein_target else 0
    water_pct = min(100, int(water_oz / water_target_oz * 100)) if water_target_oz else 0

    kcal_icon = "✅" if kcal <= kcal_target else "⚠️"
    protein_icon = "✅" if protein >= protein_target else "⚠️"
    water_bar = _progress_bar(water_oz, water_target_oz)

    today = datetime.now().strftime("%Y-%m-%d")
    msg = (
        f"📊 <b>Status — {today}</b>\n\n"
        f"🍽️ Calories: {kcal:,.0f} / {kcal_target:,.0f} ({kcal_pct}%) {kcal_icon}\n"
        f"💪 Protein: {protein:.0f}g / {protein_target:.0f}g ({protein_pct}%) {protein_icon}\n"
        f"💧 Water: {water_oz:.0f} / {water_target_oz:.0f} oz ({water_pct}%)\n{water_bar}"
    )
    _send_reply(chat_id, msg)


def _cmd_grocery(chat_id: int) -> None:
    from health_mcp.tools.notifications import send_grocery_list_telegram
    try:
        send_grocery_list_telegram()
    except Exception as exc:
        logger.warning("Grocery telegram send failed: %s", exc)
        _send_reply(chat_id, "❌ Failed to send grocery list.")


_MOMENTUM_HEADERS = {
    "APCA-API-KEY-ID": "REDACTED_ALPACA_PAPER_KEY_1",
    "APCA-API-SECRET-KEY": "REDACTED_ALPACA_PAPER_SECRET_1",
}
_ALPACA_BASE = "https://paper-api.alpaca.markets/v2"

_LIVE_HEADERS = {
    "APCA-API-KEY-ID": "REDACTED_ALPACA_LIVE_KEY",
    "APCA-API-SECRET-KEY": "REDACTED_ALPACA_LIVE_SECRET",
}
_ALPACA_LIVE_BASE = "https://api.alpaca.markets/v2"


def _cmd_closeall(chat_id: int) -> None:
    import requests as req
    try:
        resp = req.get(f"{_ALPACA_BASE}/positions", headers=_MOMENTUM_HEADERS, timeout=10)
        resp.raise_for_status()
        positions = resp.json()
    except Exception as exc:
        _send_reply(chat_id, f"❌ Failed to fetch positions: {exc}")
        return

    if not positions:
        _send_reply(chat_id, "📭 No open positions to close.")
        return

    lines = ["🚨 <b>CLOSE ALL POSITIONS?</b>\n"]
    for p in positions:
        pnl = float(p.get("unrealized_plpc", 0)) * 100
        lines.append(f"  {p['symbol']} {p['qty']} sh | P&amp;L: {pnl:+.1f}%")
    lines.append("\nSend /confirmclose to execute.")
    _send_reply(chat_id, "\n".join(lines))


def _cmd_confirmclose(chat_id: int) -> None:
    import requests as req
    try:
        r = req.delete(f"{_ALPACA_BASE}/positions", headers=_MOMENTUM_HEADERS, timeout=10)
        if r.ok:
            msg = "✅ <b>ALL POSITIONS CLOSED</b>\nMarket orders submitted for all holdings."
        else:
            msg = f"❌ <b>CLOSE FAILED</b>\n{r.status_code}: {r.text[:200]}"
    except Exception as exc:
        msg = f"❌ Exception during close: {exc}"
    _send_reply(chat_id, msg)


def _cmd_closealllive(chat_id: int) -> None:
    import requests as req
    try:
        resp = req.get(f"{_ALPACA_LIVE_BASE}/positions", headers=_LIVE_HEADERS, timeout=10)
        resp.raise_for_status()
        positions = resp.json()
    except Exception as exc:
        _send_reply(chat_id, f"❌ Failed to fetch live positions: {exc}")
        return

    if not positions:
        _send_reply(chat_id, "📭 No open live positions to close.")
        return

    lines = ["🚨 <b>CLOSE ALL LIVE POSITIONS?</b>\n"]
    for p in positions:
        pnl = float(p.get("unrealized_plpc", 0)) * 100
        lines.append(f"  {p['symbol']} {p['qty']} sh | P&amp;L: {pnl:+.1f}%")
    lines.append("\nSend /confirmliveclose to execute.")
    _send_reply(chat_id, "\n".join(lines))


def _cmd_confirmliveclose(chat_id: int) -> None:
    import requests as req
    try:
        r = req.delete(f"{_ALPACA_LIVE_BASE}/positions", headers=_LIVE_HEADERS, timeout=10)
        if r.ok:
            msg = "✅ <b>ALL LIVE POSITIONS CLOSED</b>\nMarket orders submitted for all holdings."
        else:
            msg = f"❌ <b>LIVE CLOSE FAILED</b>\n{r.status_code}: {r.text[:200]}"
    except Exception as exc:
        msg = f"❌ Exception during live close: {exc}"
    _send_reply(chat_id, msg)


# ---------------------------------------------------------------------------
# Update dispatcher
# ---------------------------------------------------------------------------

def _handle_update(update: dict) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return

    chat_id = msg.get("chat", {}).get("id")
    if chat_id != CHAT_ID:
        return  # ignore messages from other chats

    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        return

    parts = text.split(None, 1)
    cmd = parts[0].lower().split("@")[0]  # strip @botname if present
    args = parts[1] if len(parts) > 1 else ""

    if cmd == "/water":
        _cmd_water(chat_id, args)
    elif cmd == "/status":
        _cmd_status(chat_id)
    elif cmd == "/grocery":
        _cmd_grocery(chat_id)
    elif cmd == "/closeall":
        _cmd_closeall(chat_id)
    elif cmd == "/confirmclose":
        _cmd_confirmclose(chat_id)
    elif cmd == "/closealllive":
        _cmd_closealllive(chat_id)
    elif cmd == "/confirmliveclose":
        _cmd_confirmliveclose(chat_id)


# ---------------------------------------------------------------------------
# Polling loop + thread entry point
# ---------------------------------------------------------------------------

def _poll_loop() -> None:
    import requests  # lazy import

    offset = 0
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates"
    while True:
        try:
            resp = requests.get(
                url,
                params={"offset": offset, "timeout": _POLL_TIMEOUT},
                timeout=_REQUEST_TIMEOUT,
            )
            data = resp.json()
            if data.get("ok"):
                for update in data.get("result", []):
                    try:
                        _handle_update(update)
                    except Exception as exc:
                        logger.exception("Error handling update %s: %s", update.get("update_id"), exc)
                    offset = update["update_id"] + 1
        except Exception as exc:
            logger.warning("Telegram poll error: %s", exc)
            time.sleep(5)


def start_telegram_listener() -> None:
    """Start the Telegram command listener as a background daemon thread."""
    t = threading.Thread(target=_poll_loop, daemon=True, name="telegram-commands")
    t.start()
    logger.info("Telegram command listener started (chat_id=%s).", CHAT_ID)
