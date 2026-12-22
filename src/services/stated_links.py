"""Manual Cardmarket mappings of the older pricing (``data/prices/cardmarket_overrides.json``) as stated links of the
price book (``data/prices/recorded_links.json``), so that one place says which product a printing is.

Every mapping and block a person made before is carried over once, with its note and time, and in the history. A
link that is already stated for the printing is never replaced. The old file stays as it is, so nothing is lost.
New mappings from the mapping dialog go to both places (:func:`state`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

from src.core.audit import audit

logger = logging.getLogger(__name__)

SOURCE = "owner"


def _key(card_id: int, set_code: str, rarity: str) -> str:
    from src.services.market_values import CardRef

    return CardRef(int(card_id), set_code, rarity).key


def link_for(entry: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The stated link for one old override entry; None if it cannot be placed on a printing."""
    if not entry.get("card_id") or not entry.get("set_code") or not entry.get("rarity"):
        return None
    note = entry.get("note") or "Mapped by hand in an earlier version"
    item = f"card:{entry['card_id']}/{entry.get('variant_id') or ''}"
    if entry.get("product_id") is None:
        return {"item": item, "cardmarket": None, "tcgplayer": None, "blocked": True, "source": SOURCE, "url": None,
                "note": note, "stated_at": entry.get("verified_at")}
    return {"item": item, "cardmarket": int(entry["product_id"]), "tcgplayer": None, "source": SOURCE, "url": None,
            "note": note, "stated_at": entry.get("verified_at")}


def migrate(book: Any, overrides: Mapping[str, Mapping[str, Any]]) -> Dict[str, int]:
    """Carry old manual mappings over; returns how many were carried, kept (already stated) and left out."""
    counts = {"carried": 0, "kept": 0, "left_out": 0}
    if not overrides:
        return counts
    stated = book.recorded()
    with audit.batch(f"Carried over {len(overrides)} manual Cardmarket mappings", source="system"):
        for entry in overrides.values():
            link = link_for(entry)
            if link is None:
                counts["left_out"] += 1
                continue
            key = _key(entry["card_id"], entry["set_code"], entry["rarity"])
            if key in stated:
                counts["kept"] += 1
                continue
            book.record_link(key, link, f"Carried over the manual mapping of {entry['set_code']} {entry['rarity']}")
            counts["carried"] += 1
    return counts


def state(book: Any, card_id: int, set_code: str, rarity: str, product_id: Optional[int], *, block: bool = False,
          note: Optional[str] = None, variant_id: Optional[str] = None) -> None:
    """A mapping made in the dialog: stated in the price book too (None and not block: taken back)."""
    key = _key(card_id, set_code, rarity)
    if product_id is None and not block:
        book.record_link(key, None, f"Took back the manual mapping of {set_code} {rarity}")
        return
    link = link_for({"card_id": card_id, "set_code": set_code, "rarity": rarity, "product_id": product_id,
                     "note": note, "variant_id": variant_id})
    book.record_link(key, link, f"Mapped {set_code} {rarity} by hand")
