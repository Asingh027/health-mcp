"""Renpho smart scale API client wrapper.

Fetches body composition measurements from the Renpho cloud API.
Credentials are read from RENPHO_EMAIL and RENPHO_PASSWORD env vars.

Units returned by Renpho API are metric (kg). All values are converted to
imperial (lbs) before being returned from this module.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from renpho import RenphoClient


_KG_TO_LBS = 2.20462


def _get_credentials() -> tuple[str, str]:
    email = os.environ.get("RENPHO_EMAIL", "").strip()
    password = os.environ.get("RENPHO_PASSWORD", "").strip()
    if not email or not password:
        raise ValueError(
            "RENPHO_EMAIL and RENPHO_PASSWORD environment variables must be set. "
            "Add them to your Claude Desktop MCP config env block."
        )
    return email, password


def _ts_to_datetime(ts: int) -> datetime:
    """Convert a Renpho Unix timestamp (seconds) to a UTC datetime."""
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _convert_measurement(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw Renpho measurement dict to our internal schema.

    All weights converted kg → lbs. Percentages kept as-is.
    Returns None values for missing fields rather than raising.
    """
    weight_kg = raw.get("weight")
    weight_lbs = weight_kg * _KG_TO_LBS if weight_kg is not None else None

    muscle_pct = raw.get("muscle")
    muscle_mass_lbs = (muscle_pct / 100.0 * weight_lbs) if (muscle_pct is not None and weight_lbs is not None) else None

    bone_kg = raw.get("bone")
    bone_mass_lbs = bone_kg * _KG_TO_LBS if bone_kg is not None else None

    ts = raw.get("timeStamp")
    local_ts = raw.get("localCreatedAt", "")

    return {
        "timestamp": local_ts or (datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else ""),
        "renpho_ts": ts,
        "weight_lbs": round(weight_lbs, 2) if weight_lbs is not None else None,
        "body_fat_pct": raw.get("bodyfat"),
        "muscle_mass_lbs": round(muscle_mass_lbs, 2) if muscle_mass_lbs is not None else None,
        "visceral_fat": raw.get("visfat"),
        "body_water_pct": raw.get("water"),
        "bone_mass_lbs": round(bone_mass_lbs, 2) if bone_mass_lbs is not None else None,
        "bmr": raw.get("bmr"),
        "metabolic_age": raw.get("bodyage"),
        "subcutaneous_fat_pct": raw.get("subfat"),
        "skeletal_muscle_pct": muscle_pct,
        "protein_pct": raw.get("protein"),
        "source": "renpho",
    }


def fetch_measurements(days: int = 30) -> list[dict[str, Any]]:
    """Fetch recent measurements from the Renpho API.

    Args:
        days: Only return measurements from the past N days.

    Returns:
        List of converted measurement dicts (newest first).

    Raises:
        ValueError: If credentials are not set.
        renpho.RenphoAPIError: If authentication or API call fails.
    """
    email, password = _get_credentials()
    client = RenphoClient(email, password)
    client.login()

    raw_measurements = client.get_all_measurements()

    cutoff_ts = int((datetime.now(tz=timezone.utc) - timedelta(days=days)).timestamp())

    results = []
    for raw in raw_measurements:
        ts = raw.get("timeStamp", 0) or 0
        if ts < cutoff_ts:
            continue
        results.append(_convert_measurement(raw))

    return results
