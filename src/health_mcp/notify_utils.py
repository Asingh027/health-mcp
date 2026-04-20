"""Shared notify wrapper with per-process dedup guard.

Wraps the external notify.send() with an in-process cache. If the same
message text is sent more than once within _DEDUP_WINDOW seconds (default:
5 minutes), the duplicate is dropped and False is returned.

Both body_comp and hevy_poller import send() from here so the guard is
shared across all notification paths in the same server process.
"""

from __future__ import annotations

import hashlib
import threading
import time

try:
    from notify import send as _raw_send
except ImportError:
    def _raw_send(text: str) -> bool:  # type: ignore[misc]
        return False

_DEDUP_WINDOW = 300  # seconds — suppress duplicate messages within 5 min
_lock = threading.Lock()
_sent: dict[str, float] = {}  # md5(text) → time.monotonic() when sent


def send(text: str) -> bool:
    """Send a Telegram message, suppressing exact duplicates within 5 minutes.

    Returns True if the message was sent, False if suppressed or failed.
    """
    key = hashlib.md5(text.encode()).hexdigest()
    now = time.monotonic()
    with _lock:
        last = _sent.get(key)
        if last is not None and (now - last) < _DEDUP_WINDOW:
            return False  # duplicate — suppress
        _sent[key] = now
        # Prune entries older than the window
        expired = [k for k, t in _sent.items() if t < now - _DEDUP_WINDOW]
        for k in expired:
            del _sent[k]
    return bool(_raw_send(text))


def _reset_for_test() -> None:
    """Clear the dedup cache — call from test teardown."""
    with _lock:
        _sent.clear()
