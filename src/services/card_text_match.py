"""Shared card-identity text matching for the simple UI search boxes.

Used by Bulk Add, Browse Sets, the database editor and the scanner list so a
query finds a card by any of its identities, regardless of the configured
database language:

* localized name and English name (``name_en``), accent/punctuation-insensitive
  ("blauaugiger" finds "Blauäugiger w. Drache", "volcanic trooper" finds
  "Vulkanischer Soldat" in the German database)
* card password with or without leading zeros, alternate-artwork passwords,
  beta/fake passwords (``alt_ids``) and the Konami database ID

Set codes and set names are matched per printing by the callers, so a query
such as ``LD10-DE019`` selects exactly that printing.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from src.core.models import ApiCard
from src.services.search_service import fold_search_text


@lru_cache(maxsize=131072)
def _fold(text: str) -> str:
    return fold_search_text(text)


def _numeric_identity_match(card: ApiCard, number: int) -> bool:
    if card.id == number or card.konami_id == number or number in card.alt_ids:
        return True
    return any(img.id == number for img in card.card_images)


def card_identity_matches(card: ApiCard, query: str, query_folded: Optional[str] = None) -> bool:
    """True if ``query`` matches the card's names or identifiers (not its text)."""
    raw = (query or "").strip()
    if not raw:
        return True
    lowered = raw.lower()
    if lowered in card.name.lower() or (card.name_en and lowered in card.name_en.lower()):
        return True
    if raw.isdigit() and len(raw) <= 10 and _numeric_identity_match(card, int(raw)):
        return True
    folded = query_folded if query_folded is not None else _fold(raw)
    if folded:
        if folded in _fold(card.name):
            return True
        if card.name_en and folded in _fold(card.name_en):
            return True
    return False


def card_text_matches(card: ApiCard, query: str, include_description: bool = True) -> bool:
    """Identity match or (optionally) a description substring match."""
    if card_identity_matches(card, query):
        return True
    return include_description and bool(query) and query.strip().lower() in (card.desc or "").lower()
