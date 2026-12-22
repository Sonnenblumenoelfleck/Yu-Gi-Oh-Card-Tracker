"""Collection valuation based on exact-printing market prices.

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
from typing import Any, Callable, Dict, List, Optional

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
    ):
        self.cardmarket = cardmarket
        self._legacy = legacy_pricing_getter
        self._card_lookup = card_lookup
        self.legacy_stale_days = legacy_stale_days
        self._config = config_getter or (lambda key, default=None: default)

    def fallback(self) -> tuple:
        """(enabled, price per card) of the optional unpriced-card fallback."""
        return fallback_settings(self._config)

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
    ) -> PriceQuote:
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
        result = CollectionValuation(metric=self.cardmarket.metric())
        result.fallback_enabled, result.fallback_price = self.fallback()
        if collection is None:
            return result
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


STATUS_LABELS = {
    STATUS_KNOWN: "Market price",
    STATUS_STALE: "Stale price",
    STATUS_NO_PRICE: "No market data",
    STATUS_AMBIGUOUS: "Ambiguous Cardmarket product",
    STATUS_UNMAPPED: "Unknown price",
}


def describe_quote(quote: PriceQuote) -> str:
    label = STATUS_LABELS.get(quote.status, quote.status)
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
