"""Card prices for the Deck Advisor and the Deck Generator, from the price book's values of the day.

A card's price is the lowest EUR value of its printings (``data/prices/current.json.gz``, built by the update
scheduler's value job). A card without a known value is missing: never 0, so a budget cannot count it as free.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional, Tuple

_lock = threading.Lock()
_cache: Optional[Tuple[Any, Dict[int, Tuple[float, str]]]] = None


def _book() -> Any:
    from src.services import updates

    return updates.price_book


def signature() -> Optional[str]:
    """Changes with every new values file (to drop cached prices)."""
    document = _book().current()
    return document.get("version") if document else None


def cheapest_by_card() -> Optional[Dict[int, Tuple[float, str]]]:
    """Card id -> (lowest known EUR value of its printings, price date). None without a values file."""
    global _cache
    document = _book().current()
    if document is None:
        return None
    with _lock:
        if _cache is not None and _cache[0] == document.get("version"):
            return _cache[1]
        rows = document["printings"]
        day = document.get("price_date") or document.get("day") or ""
        found: Dict[int, Tuple[float, str]] = {}
        for card_id, cents in zip(rows["card_id"], rows["value"]):
            if cents is None:
                continue
            euro = cents / 100
            if card_id not in found or euro < found[card_id][0]:
                found[card_id] = (euro, day)
        _cache = (document.get("version"), found)
        return found


def price_lookup(card: Any) -> Tuple[Optional[float], str, Optional[str]]:
    """(price, metric, date) for the advisor; (None, "", None) when unknown."""
    cheapest = cheapest_by_card() or {}
    hit = cheapest.get(int(getattr(card, "id", 0) or 0))
    return (hit[0], "price book", hit[1]) if hit else (None, "", None)
