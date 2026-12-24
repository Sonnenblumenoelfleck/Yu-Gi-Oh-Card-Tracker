"""Collection valuation based on exact-printing market prices.

With the price book (``market_values.PriceBook``, filled by the update scheduler) every value comes from it, so that
screens, totals, the advisor and the generator show the same number. Each value says how sure it is (verified,
manual, inferred, estimated); the pricing mode decides which of them a total contains:

* ``strict``: verified and recorded by hand.
* ``balanced`` (default): also inferred (version concluded from prices or as the one left).
* ``estimated``: also estimated (lowest of several possible versions, a converted dollar price).

The other values are reported next to the total, never hidden in it, and unknown is never 0.
Without a price book (automatic updates off, first start) the older rules below apply.

Value is only ever computed from prices that belong to the exact printing
(card + set number + rarity):

1. A Cardmarket product pinned on the database printing
   (``ApiCardSet.cardmarket_product_id``) or a manual mapping override.
2. The automatically verified Cardmarket product mapping.
3. A legacy price imported for exactly this ``variant_id`` (Cardmarket HTML
   import / price-guide CSV import of earlier OpenYuGi versions).

Anything else is reported as *unknown*, *ambiguous* or *stale* and is never
silently counted as €0.00 or a fake default. Cardmarket's public price guide
is per product: it does not distinguish language, condition or edition, so the
values are reference market prices, not appraisals of individual copies.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.models import ApiCard, Collection
from src.services.cardmarket.service import (
    STATUS_AMBIGUOUS,
    STATUS_KNOWN,
    STATUS_NO_PRICE,
    STATUS_STALE,
    STATUS_UNMAPPED,
    CardmarketPricing,
    PriceQuote,
)

logger = logging.getLogger(__name__)

PRICING_MODES = ("strict", "balanced", "estimated")
DEFAULT_PRICING_MODE = "balanced"
COUNTED = {"strict": ("verified", "manual"), "balanced": ("verified", "manual", "inferred"),
           "estimated": ("verified", "manual", "inferred", "estimated")}


def pricing_mode(config_get: Callable[..., Any]) -> str:
    mode = config_get("pricing_mode", DEFAULT_PRICING_MODE)
    return mode if mode in PRICING_MODES else DEFAULT_PRICING_MODE


@dataclass
class CollectionValuation:
    total_value: float = 0.0  # known + stale reference value
    known_value: float = 0.0
    stale_value: float = 0.0
    total_qty: int = 0
    priced_qty: int = 0
    stale_qty: int = 0
    ambiguous_qty: int = 0
    unmapped_qty: int = 0
    no_price_qty: int = 0
    total_variants: int = 0
    priced_variants: int = 0
    metric: str = "trend"
    as_of: Optional[str] = None
    sources: Dict[str, int] = field(default_factory=dict)
    # Optional user-configured estimate for cards WITHOUT a market price. It is
    # never part of total_value/known_value and never changes coverage.
    fallback_enabled: bool = False
    fallback_price: Optional[float] = None
    fallback_value: float = 0.0
    fallback_qty: int = 0
    # Price book: copies, printings and value by certainty; the mode says which of them total_value contains.
    mode: str = DEFAULT_PRICING_MODE
    by_certainty: Dict[str, Dict[str, float]] = field(default_factory=dict)
    source: str = "price_book"

    @property
    def unpriced_qty(self) -> int:
        return self.total_qty - self.priced_qty

    @property
    def combined_value(self) -> float:
        """Known (incl. stale) market value plus the fallback estimate, if enabled."""
        return round(self.total_value + (self.fallback_value if self.fallback_enabled else 0.0), 2)

    @property
    def coverage_pct(self) -> float:
        return (self.priced_qty / self.total_qty * 100.0) if self.total_qty else 0.0

    def to_dict(self) -> Dict[str, Any]:
        data = dict(self.__dict__)
        data.update(
            unpriced_qty=self.unpriced_qty,
            coverage_pct=round(self.coverage_pct, 2),
            combined_value=self.combined_value,
        )
        return data


DEFAULT_FALLBACK_PRICE = 0.02


def parse_fallback_price(value: Any) -> float:
    """Validate a fallback price in EUR: finite and >= 0, else ValueError."""
    import math

    if isinstance(value, bool):
        raise ValueError("Fallback price must be a number")
    try:
        number = float(str(value).replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise ValueError("Fallback price must be a number") from None
    if not math.isfinite(number) or number < 0:
        raise ValueError("Fallback price must be a finite amount of at least €0.00")
    return round(number, 4)


def fallback_settings(config_get: Callable[..., Any]) -> tuple:
    """Return (enabled, price) from configuration; invalid stored values disable the fallback."""
    enabled = bool(config_get("use_unpriced_card_fallback", False))
    if not enabled:
        return False, None
    try:
        return True, parse_fallback_price(config_get("unpriced_card_fallback_price", DEFAULT_FALLBACK_PRICE))
    except ValueError:
        logger.warning("Invalid unpriced_card_fallback_price in config.json; fallback valuation disabled")
        return False, None


class ValuationService:
    def __init__(
        self,
        cardmarket: CardmarketPricing,
        legacy_pricing_getter: Callable[[], Any],
        card_lookup: Callable[[int], Optional[ApiCard]],
        legacy_stale_days: float = 14.0,
        config_getter: Optional[Callable[..., Any]] = None,
        book_getter: Optional[Callable[[], Any]] = None,
    ):
        self._book_getter = book_getter
        self._cheapest: Optional[Tuple[Any, Dict[int, Tuple[float, str]]]] = None
        self.cardmarket = cardmarket
        self._legacy = legacy_pricing_getter
        self._card_lookup = card_lookup
        self.legacy_stale_days = legacy_stale_days
        self._config = config_getter or (lambda key, default=None: default)

    def fallback(self) -> tuple:
        """(enabled, price per card) of the optional unpriced-card fallback."""
        return fallback_settings(self._config)

    def mode(self) -> str:
        return pricing_mode(self._config)

    def book(self) -> Optional[Any]:
        """The price book if it can give values, else None (then the older rules apply)."""
        if self._book_getter is None:
            return None
        try:
            book = self._book_getter()
            return book if book is not None and book.ready() else None
        except Exception:
            logger.debug("Price book not available", exc_info=True)
            return None

    def list_price(self, card_id: int, set_code: str, rarity: str) -> Tuple[bool, Optional[float], Optional[str]]:
        """For lists of many cards, without reading files per card: (answered, euro or None, certainty).
        ``answered`` False: no price book values yet, the caller may use the older rules. A value the pricing mode
        does not count is None, like an unknown one."""
        book = self.book()
        if book is None:
            return False, None, None
        found = book.list_value(card_id, set_code, rarity)
        if found is None:
            return book.current() is not None, None, "unknown"
        euro, kind = found
        return True, (euro if kind in COUNTED[self.mode()] else None), kind

    def price_signature(self) -> Any:
        """Changes when the prices behind quotes change: the price book's values file, else the older guide."""
        book = self.book()
        document = book.current() if book is not None else None
        if document is not None:
            return document.get("version")
        return getattr(self.cardmarket, "price_created_at", None) if self.cardmarket is not None else None

    def cheapest_by_card(self) -> Optional[Dict[int, Tuple[float, str]]]:
        """Card id -> (lowest EUR value of its printings that the mode counts, price date), for budgets.
        None without price book values. A card that is missing has no known price: never 0."""
        book = self.book()
        index = book.current_index() if book is not None else None
        if index is None:
            return None
        counted = COUNTED[self.mode()]
        key = (id(index), self.mode())
        if self._cheapest is not None and self._cheapest[0] == key:
            return self._cheapest[1]
        found: Dict[int, Tuple[float, str]] = {}
        for (card_id, _, _), (euro, kind) in index["exact"].items():
            if euro is not None and kind in counted and (card_id not in found or euro < found[card_id][0]):
                found[card_id] = (euro, index.get("price_date") or "")
        self._cheapest = (key, found)
        return self._with_own_prices(found, index, counted)

    def _with_own_prices(self, found: Dict[int, Tuple[float, str]], index: Dict[str, Any], counted: Any) -> Dict[int, Tuple[float, str]]:
        """Multi-user (fork): the current account's own prices instead of the market's value of exactly those printings;
        the cheapest of each such card again. Without own prices the shared answer, unchanged."""
        try:
            from src.services.personal_prices import personal_prices

            own = personal_prices.prices()
        except Exception:
            return found
        mine: Dict[int, Dict[str, Tuple[float, str]]] = {}
        for key, entry in own.items():
            parts = key.split("/", 2)
            if len(parts) == 3 and parts[0] == "card" and parts[1].isdigit():
                mine.setdefault(int(parts[1]), {})[parts[2]] = (float(entry["price"]), str(entry.get("at", ""))[:10])
        if not mine:
            return found
        out = dict(found)
        for card_id, printings in mine.items():
            card = self._card_lookup(card_id) if self._card_lookup else None
            named = {(p.set_code, p.set_rarity): p.variant_id for p in (getattr(card, "card_sets", None) or [])}
            candidates = [own_price for own_price in printings.values()]
            for (cid, set_code, rarity), (euro, kind) in index["exact"].items():
                if cid == card_id and euro is not None and kind in counted and named.get((set_code, rarity)) not in printings:
                    candidates.append((euro, index.get("price_date") or ""))
            out[card_id] = min(candidates)
        return out

    @staticmethod
    def _ref(card_id: int, set_code: str, rarity: str, variant_id: Optional[str], image_id: Optional[int] = None):
        from src.services.market_values import CardRef

        return CardRef(int(card_id), set_code or "", rarity or "", image_id, variant_id or "")

    @staticmethod
    def quote_from_value(value: Any) -> PriceQuote:
        """A price book value as a quote. Unknown stays unknown: no price, never 0."""
        from src.services.market_values import certainty

        price = value.price
        kind = certainty(value)
        products = tuple(int(i) for i in (value.products if hasattr(value, "products") else ()))
        common = dict(certainty=kind, method=value.link, marks=tuple(value.marks), products=products,
                      low=price.low, high=price.high, state=price.state, offer=price.lowest_offer,
                      as_of=value.price_date, source="price_book")
        if price.value is None:
            status = STATUS_AMBIGUOUS if value.link == "unconfirmed" else STATUS_NO_PRICE if value.link else STATUS_UNMAPPED
            return PriceQuote(status, None, None, None, **common)
        return PriceQuote(STATUS_KNOWN, round(float(price.value), 4), price.basis if hasattr(price, "basis") else None,
                          None, **common)

    # ----------------------------------------------------------- quotes
    def _pinned_product(self, card: Optional[ApiCard], variant_id: Optional[str], set_code: str, rarity: str) -> Optional[int]:
        if card is None:
            return None
        for cs in card.card_sets:
            if not cs.cardmarket_product_id:
                continue
            if (variant_id and cs.variant_id == variant_id) or (
                cs.set_code.upper() == (set_code or "").upper() and cs.set_rarity == rarity
            ):
                return int(cs.cardmarket_product_id)
        return None

    def _legacy_quote(self, card_id: int, variant_id: Optional[str]) -> Optional[PriceQuote]:
        if not variant_id:
            return None
        pricing = self._legacy()
        if pricing is None:
            return None
        if hasattr(pricing, "reload_if_changed"):
            pricing.reload_if_changed()
        daily = getattr(pricing, "daily_pricing", {}) or {}
        series = ((daily.get(str(card_id)) or {}).get(str(variant_id)) or {}).get("cardmarket") or {}
        if not series:
            return None
        latest = max(series)
        try:
            price = float(series[latest])
        except (TypeError, ValueError):
            return None
        if price <= 0:
            return None
        try:
            age = (datetime.now() - datetime.strptime(latest[:10], "%Y-%m-%d")).days
        except ValueError:
            age = None
        status = STATUS_STALE if age is None or age > self.legacy_stale_days else STATUS_KNOWN
        return PriceQuote(status, round(price, 4), "imported", None, latest, "imported")

    def quote_variant(
        self,
        card_id: int,
        set_code: str,
        rarity: str,
        variant_id: Optional[str] = None,
        card: Optional[ApiCard] = None,
        image_id: Optional[int] = None,
    ) -> PriceQuote:
        book = self.book()
        if book is not None:
            ref = self._ref(card_id, set_code, rarity, variant_id, image_id)
            return self.quote_from_value(book.values([ref])[0])
        if card is None:
            card = self._card_lookup(card_id)
        pinned = self._pinned_product(card, variant_id, set_code, rarity)
        quote = self.cardmarket.quote(card_id, set_code, rarity, card=card, pinned_product=pinned)
        if quote.has_price:
            return quote
        legacy = self._legacy_quote(card_id, variant_id)
        if legacy is not None:
            return legacy
        return quote

    # ------------------------------------------------------- collections
    def value_collection(self, collection: Optional[Collection], entry_filter=None) -> CollectionValuation:
        """Value a collection. ``entry_filter(variant, entry) -> bool`` limits entries."""
        result = CollectionValuation(metric=self.cardmarket.metric() if self.cardmarket is not None else "trend")
        result.fallback_enabled, result.fallback_price = self.fallback()
        result.mode = self.mode()
        if collection is None:
            return result
        book = self.book()
        if book is not None:
            return self._value_with_book(book, collection, entry_filter, result)
        result.source = "cardmarket_mapping"
        self.cardmarket.ensure_loaded()
        result.as_of = self.cardmarket.price_created_at
        for c_card in collection.cards:
            card = self._card_lookup(c_card.card_id)
            for variant in c_card.variants:
                qty = 0
                for entry in variant.entries:
                    if entry.quantity > 0 and (entry_filter is None or entry_filter(variant, entry)):
                        qty += entry.quantity
                if qty <= 0:
                    continue
                result.total_variants += 1
                result.total_qty += qty
                quote = self.quote_variant(c_card.card_id, variant.set_code, variant.rarity, variant.variant_id, card)
                if quote.has_price:
                    value = quote.price * qty
                    result.total_value += value
                    result.priced_qty += qty
                    result.priced_variants += 1
                    result.sources[quote.source or "unknown"] = result.sources.get(quote.source or "unknown", 0) + qty
                    if quote.status == STATUS_STALE:
                        result.stale_value += value
                        result.stale_qty += qty
                    else:
                        result.known_value += value
                else:
                    # Unpriced: stays classified as such; only the optional estimate is added.
                    if quote.status == STATUS_AMBIGUOUS:
                        result.ambiguous_qty += qty
                    elif quote.status == STATUS_NO_PRICE:
                        result.no_price_qty += qty
                    else:
                        result.unmapped_qty += qty
                    if result.fallback_enabled:
                        result.fallback_qty += qty
                        result.fallback_value += result.fallback_price * qty
        result.total_value = round(result.total_value, 2)
        result.known_value = round(result.known_value, 2)
        result.stale_value = round(result.stale_value, 2)
        result.fallback_value = round(result.fallback_value, 2)
        return result


    def _value_with_book(self, book: Any, collection: Collection, entry_filter, result: CollectionValuation) -> CollectionValuation:
        rows = []
        for c_card in collection.cards:
            for variant in c_card.variants:
                qty = sum(e.quantity for e in variant.entries
                          if e.quantity > 0 and (entry_filter is None or entry_filter(variant, e)))
                if qty > 0:
                    rows.append((self._ref(c_card.card_id, variant.set_code, variant.rarity, variant.variant_id,
                                           variant.image_id), qty))
        counted = COUNTED[result.mode]
        groups: Dict[str, Dict[str, float]] = {k: {"qty": 0, "variants": 0, "value": 0.0} for k in
                                               ("verified", "manual", "inferred", "estimated", "unknown")}
        dates = []
        for (ref, qty), value in zip(rows, book.values([r for r, _ in rows]) if rows else []):
            quote = self.quote_from_value(value)
            kind = quote.certainty or "unknown"
            group = groups[kind]
            group["qty"] += qty
            group["variants"] += 1
            result.total_qty += qty
            result.total_variants += 1
            if quote.price is not None:
                group["value"] += quote.price * qty
                if quote.as_of:
                    dates.append(quote.as_of)
            if quote.price is not None and kind in counted:
                result.total_value += quote.price * qty
                result.priced_qty += qty
                result.priced_variants += 1
                result.sources[kind] = result.sources.get(kind, 0) + qty
                if kind in ("verified", "manual"):
                    result.known_value += quote.price * qty
            else:
                if quote.status == STATUS_AMBIGUOUS or kind == "estimated":
                    result.ambiguous_qty += qty
                elif quote.status == STATUS_NO_PRICE:
                    result.no_price_qty += qty
                else:
                    result.unmapped_qty += qty
                if result.fallback_enabled:
                    result.fallback_qty += qty
                    result.fallback_value += result.fallback_price * qty
        for group in groups.values():
            group["value"] = round(group["value"], 2)
        result.by_certainty = groups
        result.as_of = max(dates) if dates else None
        result.metric = "price book"
        result.total_value = round(result.total_value, 2)
        result.known_value = round(result.known_value, 2)
        result.fallback_value = round(result.fallback_value, 2)
        return result


STATUS_LABELS = {
    STATUS_KNOWN: "Market price",
    STATUS_STALE: "Stale price",
    STATUS_NO_PRICE: "No market data",
    STATUS_AMBIGUOUS: "Ambiguous Cardmarket product",
    STATUS_UNMAPPED: "Unknown price",
}


CERTAINTY_LABELS = {
    "verified": "verified", "manual": "recorded by hand", "inferred": "inferred",
    "estimated": "estimate", "unknown": "unknown",
}


def describe_quote(quote: PriceQuote) -> str:
    label = STATUS_LABELS.get(quote.status, quote.status)
    if quote.source == "price_book":
        if quote.price is None:
            if quote.offer:
                return f"No sales; lowest offer €{quote.offer:,.2f}"
            return label
        return f"€{quote.price:,.2f} ({CERTAINTY_LABELS.get(quote.certainty or '', quote.certainty)})"
    if quote.has_price:
        return f"€{quote.price:,.2f} ({label}{', ' + quote.metric if quote.metric else ''})"
    return label


__all__: List[str] = ["CollectionValuation", "ValuationHistory", "ValuationService", "describe_quote", "STATUS_LABELS"]


class ValuationHistory:
    """Daily valuation snapshots per collection (``data/prices/valuation_history.json``).

    Each snapshot stores the known value *together with* its coverage (priced vs.
    total quantity), metric and price-guide date, so an incomplete valuation is
    never presented as the complete market value of a collection.
    """

    def __init__(self, path: str = "data/prices/valuation_history.json", retention_days: int = 730):
        self.path = path
        self.retention_days = retention_days

    def load(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        import json
        import os

        if not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def record(self, collection_name: str, valuation: CollectionValuation, date: Optional[str] = None) -> None:
        from datetime import timedelta

        from src.services.multisource.downloader import atomic_write_json

        day = (date or datetime.now().strftime("%Y-%m-%d"))[:10]
        data = self.load()
        series = data.setdefault(collection_name, {})
        series[day] = {
            "total_value": valuation.total_value,
            "known_value": valuation.known_value,
            "stale_value": valuation.stale_value,
            "priced_qty": valuation.priced_qty,
            "total_qty": valuation.total_qty,
            "coverage_pct": round(valuation.coverage_pct, 2),
            "metric": valuation.metric,
            "price_date": (valuation.as_of or "")[:10] or None,
            # fallback estimate stored separately with the configuration used at the time
            "fallback_enabled": valuation.fallback_enabled,
            "fallback_price": valuation.fallback_price,
            "fallback_value": valuation.fallback_value if valuation.fallback_enabled else 0.0,
            "fallback_qty": valuation.fallback_qty if valuation.fallback_enabled else 0,
            "combined_value": valuation.combined_value,
            "recorded_at": datetime.now().replace(microsecond=0).isoformat(),
        }
        cutoff = (datetime.now() - timedelta(days=self.retention_days)).strftime("%Y-%m-%d")
        for name in list(data):
            data[name] = {d: v for d, v in data[name].items() if d >= cutoff}
        atomic_write_json(self.path, data, indent=1)

    def series(self, collection_name: str) -> List[Dict[str, Any]]:
        points = self.load().get(collection_name) or {}
        return [{"date": d, **v} for d, v in sorted(points.items())]
