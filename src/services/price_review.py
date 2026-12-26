"""Owned printings whose price is not verified, for review: the most valuable first.

For every owned printing (all collections, or one) the price book says how sure its value is. Everything that is
not verified or recorded by hand is listed with the possible Cardmarket products, their values, and what another
site (CardTrader) claims where Cardmarket's list contradicts it. Decisions are stated links of the price book
(``PriceBook.record_link``): confirm a product, choose another, block a wrong one, or take a statement back. Each is
audited and can be undone; nothing here changes a collection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from src.core.audit import audit

KINDS = ("inferred", "estimated", "unknown")


@dataclass
class ReviewRow:
    card_id: int
    name: str
    set_code: str
    rarity: str
    variant_id: str
    image_id: Optional[int]
    copies: int
    certainty: str
    method: Optional[str]
    value: Optional[float]
    high: Optional[float]
    candidates: List[Tuple[int, Optional[float]]] = field(default_factory=list)
    conflict: Tuple[int, ...] = ()
    collections: List[str] = field(default_factory=list)

    @property
    def item(self) -> str:
        return f"card:{self.card_id}/{self.variant_id}"

    @property
    def priority(self) -> float:
        """What is at stake: the dearest possible value times the copies."""
        best = max([v for _, v in self.candidates if v is not None] + [self.high or 0.0, self.value or 0.0])
        return best * self.copies


def owned_printings(collections: Iterable[Tuple[str, Any]]) -> Dict[Tuple[int, str, str, str], Dict[str, Any]]:
    """(card, code, rarity, variant) -> copies, image and collection names."""
    found: Dict[Tuple[int, str, str, str], Dict[str, Any]] = {}
    for name, collection in collections:
        for card in collection.cards:
            for variant in card.variants:
                copies = variant.total_quantity
                if copies <= 0:
                    continue
                key = (card.card_id, variant.set_code, variant.rarity, variant.variant_id)
                row = found.setdefault(key, {"copies": 0, "image_id": variant.image_id, "collections": [],
                                             "name": card.name})
                row["copies"] += copies
                if name not in row["collections"]:
                    row["collections"].append(name)
    return found


def review_rows(book: Any, collections: Iterable[Tuple[str, Any]], kinds: Sequence[str] = KINDS,
                name_of: Callable[[int], Optional[str]] = lambda _id: None) -> List[ReviewRow]:
    """Owned printings whose value is of one of ``kinds``, the most valuable first."""
    from src.services.market_values import CardRef, certainty

    owned = owned_printings(collections)
    refs = [CardRef(card, code, rarity, row["image_id"], variant) for (card, code, rarity, variant), row in owned.items()]
    values = book.values(refs) if refs else []
    rows: List[ReviewRow] = []
    wanted = set(kinds)
    for ref, value in zip(refs, values):
        kind = certainty(value)
        if kind not in wanted:
            continue
        row = owned[ref.card_id, ref.set_code, ref.rarity, ref.variant_id]
        products = book.products(ref)
        ids = list(products.link.products) if products else []
        rows.append(ReviewRow(ref.card_id, name_of(ref.card_id) or row["name"], ref.set_code, ref.rarity, ref.variant_id,
                              ref.image_id, row["copies"], kind, value.link, value.price.value, value.price.high,
                              [(i, None) for i in ids], tuple(book.conflict(ref)), row["collections"]))
    every = sorted({i for r in rows for i, _ in r.candidates})
    prices = book.product_values(every, sealed=False) if every else {}
    for r in rows:
        r.candidates = [(i, prices[i].value if i in prices else None) for i, _ in r.candidates]
    rows.sort(key=lambda r: (-r.priority, r.name, r.set_code))
    return rows


def _key(row: Any) -> str:
    """The same key as ``PUT /api/v1/prices/links`` for this item (with its artwork), so the API can take it back."""
    from src.services.market_values import CardRef

    return CardRef(row.card_id, row.set_code, row.rarity, row.image_id).key


def confirm(book: Any, row: ReviewRow, product: int, note: str = "") -> None:
    """State the product of a printing (confirm the shown one or choose another)."""
    if product not in [i for i, _ in row.candidates] + list(row.conflict) and not book.known_product(product):
        raise LookupError("Cardmarket has no such product in the price file")
    book.record_link(_key(row), {"item": row.item, "cardmarket": int(product), "tcgplayer": None, "source": "owner",
                                 "url": None, "note": note or "Confirmed in the price review"},
                     f"Confirmed product {product} for {row.set_code} {row.rarity}")


def block(book: Any, row: ReviewRow, note: str = "") -> None:
    """The found product is wrong: no value until a product is stated."""
    book.record_link(_key(row), {"item": row.item, "cardmarket": None, "tcgplayer": None, "blocked": True,
                                 "source": "owner", "url": None, "note": note or "Marked wrong in the price review"},
                     f"Marked the product of {row.set_code} {row.rarity} as wrong")


def take_back(book: Any, row: ReviewRow) -> bool:
    return book.record_link(_key(row), None, f"Took back the statement for {row.set_code} {row.rarity}") is not None


def confirm_many(book: Any, rows: Sequence[ReviewRow]) -> int:
    """Confirm the single product each row already has. Rows with several possible products are skipped: one of
    them has to be chosen by a person. One history batch, undone entry by entry."""
    done = 0
    with audit.batch(f"Confirmed {len(rows)} products in the price review", source="ui"):
        for row in rows:
            if len(row.candidates) == 1:
                confirm(book, row, row.candidates[0][0])
                done += 1
    return done


def load(book: Any, persistence: Any, catalog: Any, kinds: Sequence[str], collection: str = "") -> Dict[str, Any]:
    """The review list for the API: all collections or one, the most valuable first. ``persistence`` and ``catalog``
    (``ygo_service``) as the API has them. Reads files: not on the event loop."""
    import logging

    names = persistence.list_collections()
    loaded = []
    for name in names:
        if collection and name != collection:
            continue
        try:
            loaded.append((name, persistence.load_collection(name)))
        except Exception as error:  # one unreadable collection must not hide the others
            logging.getLogger(__name__).warning("Price review skips %s: %s", name, error)

    def name_of(card_id: int) -> Optional[str]:
        card = catalog.get_card(card_id)
        return card.name if card else None

    return {"collections": names, "rows": review_rows(book, loaded, kinds, name_of)}


def row_for(book: Any, card_id: int, set_code: str, rarity: str, variant_id: str, image_id: Optional[int]) -> ReviewRow:
    """The row of one printing as the server sees it now: its possible products and CardTrader's claim come from the
    price book, never from the request."""
    from src.services.market_values import CardRef, certainty

    ref = CardRef(card_id, set_code, rarity, image_id, variant_id)
    value = book.values([ref])[0]
    products = book.products(ref)
    ids = list(products.link.products) if products else []
    return ReviewRow(card_id, "", set_code, rarity, variant_id, image_id, 1, certainty(value), value.link, value.price.value,
                     value.price.high, [(i, None) for i in ids], tuple(book.conflict(ref)))
