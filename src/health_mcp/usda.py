"""USDA FoodData Central API client — Phase 1B stub.

This module will provide automatic macro lookup for unknown foods using the
USDA FoodData Central API (https://fdc.nal.usda.gov/).

Phase 1B implementation checklist
----------------------------------
1. Get a free API key at https://fdc.nal.usda.gov/api-guide.html
2. Store it in .env as ``USDA_API_KEY``
3. Implement ``search_usda(query)`` → list of FoodData Central results
4. Implement ``get_usda_food(fdc_id)`` → full nutrient breakdown
5. Wire into ``log_food`` as a fallback when no local DB match is found

Current status: **STUB — not yet implemented**
"""

from __future__ import annotations

# Phase 1B placeholder — remove this constant when implementing.
_PHASE = "1B"


def search_usda(query: str) -> list[dict]:
    """Search USDA FoodData Central for foods matching *query*.

    Args:
        query: Food name or description to search for.

    Returns:
        List of result dicts with keys: fdc_id, description, brand_owner,
        food_category.

    Raises:
        NotImplementedError: Always — this is a Phase 1B stub.
    """
    raise NotImplementedError(
        "USDA integration is scheduled for Phase 1B. "
        "For now, use `add_food_to_db` to manually add the food with known macros, "
        "or ask Claude to estimate macros from the food description."
    )


def get_usda_food(fdc_id: int) -> dict:
    """Fetch full nutrient data for a FoodData Central food ID.

    Args:
        fdc_id: The FoodData Central numeric ID.

    Returns:
        Dict with keys: fdc_id, description, nutrients (dict of name → value).

    Raises:
        NotImplementedError: Always — this is a Phase 1B stub.
    """
    raise NotImplementedError(
        "USDA integration is scheduled for Phase 1B. "
        f"Requested fdc_id={fdc_id}."
    )
