"""Cardmarket pricing service: downloads, persisted mapping and price quotes."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from src.core.models import ApiCard
from src.services.cardmarket.catalog import (
    METRIC_LABELS,
    PRICE_GUIDE_URL,
    PRICE_METRICS,
    PRODUCTS_URL,
    load_price_guide,
    load_products,
    validate_price_guide_file,
    validate_products_file,
)
from src.services.cardmarket.mapping import CardmarketMapper, CardmarketMapping, card_identity, slot_key
from src.services.sources.downloader import DownloadError, SourceDownloader, atomic_write_json
from src.services.sources.state import SOURCE_CM_CATALOG, SOURCE_CM_PRICE_GUIDE, SourceStateStore

logger = logging.getLogger(__name__)

STATUS_KNOWN = "known"
STATUS_STALE = "stale"
STATUS_NO_PRICE = "no_price"
STATUS_AMBIGUOUS = "ambiguous"
STATUS_UNMAPPED = "unmapped"

FALLBACK_ORDER = ("trend", "avg7", "avg30", "avg", "avg1", "low")


@dataclass(frozen=True)
class PriceQuote:
    status: str
    price: Optional[float] = None
    metric: Optional[str] = None
    product_id: Optional[int] = None
    as_of: Optional[str] = None
    source: Optional[str] = None  # "cardmarket_price_guide" | "imported"

    @property
    def has_price(self) -> bool:
        return self.price is not None and self.status in (STATUS_KNOWN, STATUS_STALE)


def _parse_created(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class CardmarketPricing:
    """Owns the Cardmarket bulk files, the product mapping and price lookups."""

    def __init__(
        self,
        state: SourceStateStore,
        data_dir: str = "data",
        downloader: Optional[SourceDownloader] = None,
        config_getter: Optional[Callable[..., Any]] = None,
    ):
        self.state = state
        self.data_dir = data_dir
        self.downloader = downloader or SourceDownloader()
        self._config = config_getter or (lambda key, default=None: default)
        self._lock = threading.RLock()
        self.mapping: CardmarketMapping = CardmarketMapping()
        self.prices: Dict[int, Tuple[Optional[float], ...]] = {}
        self.price_created_at: Optional[str] = None
        self.generation = 0
        self._loaded_signature: Optional[Tuple] = None
        self._identity_by_id: Dict[int, str] = {}

    # ------------------------------------------------------------- paths
    @property
    def catalog_path(self) -> str:
        return os.path.join(self.data_dir, "sources", "cardmarket", "products_singles_3.json")

    @property
    def price_guide_path(self) -> str:
        return os.path.join(self.data_dir, "sources", "cardmarket", "price_guide_3.json")

    @property
    def mapping_path(self) -> str:
        return os.path.join(self.data_dir, "prices", "cardmarket_mapping.json")

    @property
    def overrides_path(self) -> str:
        return os.path.join(self.data_dir, "prices", "cardmarket_overrides.json")

    # ------------------------------------------------------------ config
    def metric(self) -> str:
        value = self._config("pricing_metric", "trend")
        return value if value in PRICE_METRICS else "trend"

    def allow_metric_fallback(self) -> bool:
        return bool(self._config("pricing_metric_fallback", False))

    def stale_after_days(self) -> float:
        try:
            return float(self._config("pricing_stale_days", 3))
        except (TypeError, ValueError):
            return 3.0

    def contested_policy(self) -> str:
        value = self._config("cardmarket_reprint_policy", "skip")
        return value if value in ("skip", "earliest") else "skip"

    # ---------------------------------------------------------- overrides
    def load_overrides(self) -> Dict[str, int]:
        try:
            with open(self.overrides_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        out: Dict[str, int] = {}
        for key, value in data.items():
            try:
                out[str(key)] = int(value)
            except (TypeError, ValueError):
                continue
        return out

    def set_override(self, card: ApiCard, set_code: str, rarity: str, product_id: Optional[int]) -> str:
        """Pin (or with ``None`` unpin) a Cardmarket product for one printing slot."""
        key = slot_key(card_identity(card), set_code, rarity)
        if not key:
            raise ValueError(f"'{set_code}' / '{rarity}' is not a confirmed printing")
        with self._lock:
            overrides = self.load_overrides()
            if product_id is None:
                overrides.pop(key, None)
            else:
                overrides[key] = int(product_id)
            atomic_write_json(self.overrides_path, overrides, indent=2)
            if product_id is None:
                if self.mapping.slots.get(key, {}).get("m") == "manual":
                    self.mapping.slots.pop(key, None)
            else:
                self.mapping.slots[key] = {"p": int(product_id), "e": None, "m": "manual"}
                self.mapping.ambiguous.pop(key, None)
            self.generation += 1
        return key

    # ------------------------------------------------------------ loading
    def _file_signature(self) -> Tuple:
        sig = []
        for path in (self.mapping_path, self.price_guide_path, self.overrides_path):
            try:
                st = os.stat(path)
                sig.append((path, st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((path, None, None))
        return tuple(sig)

    def ensure_loaded(self) -> None:
        """(Re)load mapping and prices from disk when the files changed."""
        sig = self._file_signature()
        if sig == self._loaded_signature:
            return
        with self._lock:
            if sig == self._loaded_signature:
                return
            if os.path.exists(self.mapping_path):
                try:
                    with open(self.mapping_path, "r", encoding="utf-8") as f:
                        self.mapping = CardmarketMapping.from_dict(json.load(f))
                except (OSError, ValueError) as exc:
                    logger.error("Cardmarket mapping unreadable: %s", exc)
            if os.path.exists(self.price_guide_path):
                try:
                    self.prices, self.price_created_at = load_price_guide(self.price_guide_path)
                except Exception as exc:
                    logger.error("Cardmarket price guide unreadable: %s", exc)
            for key, pid in self.load_overrides().items():
                self.mapping.slots[key] = {"p": pid, "e": None, "m": "manual"}
                self.mapping.ambiguous.pop(key, None)
            self._loaded_signature = sig
            self.generation += 1

    def set_card_reference(self, cards: Iterable[ApiCard]) -> None:
        """Register card id -> identity (incl. alt-art image IDs) for quotes."""
        index: Dict[int, str] = {}
        for card in cards:
            identity = card_identity(card)
            index.setdefault(card.id, identity)
            for img in card.card_images:
                index.setdefault(img.id, identity)
        with self._lock:
            self._identity_by_id.update(index)

    # ------------------------------------------------------------- update
    def download(self) -> Dict[str, Any]:
        """Download catalog and price guide (conditional, validated). Blocking."""
        results: Dict[str, Any] = {}
        for source, url, path, validator in (
            (SOURCE_CM_CATALOG, PRODUCTS_URL, self.catalog_path, validate_products_file),
            (SOURCE_CM_PRICE_GUIDE, PRICE_GUIDE_URL, self.price_guide_path, validate_price_guide_file),
        ):
            started = time.monotonic()
            self.state.mark_attempt(source)
            try:
                res = self.downloader.fetch(url, path, validator=validator)
            except DownloadError as exc:
                self.state.mark_result(source, False, errors=[str(exc)], duration=time.monotonic() - started)
                results[source] = {"ok": False, "error": str(exc), "changed": False, "available": False}
                continue
            warnings = [f"Download failed, using last-known-good copy: {res.error}"] if res.used_cached else []
            self.state.mark_result(
                source,
                not res.used_cached,
                changed=res.changed,
                warnings=warnings,
                errors=[res.error] if res.used_cached and res.error else [],
                stats={"file_size": res.meta.size, "downloaded_at": res.meta.downloaded_at, "not_modified": res.not_modified},
                duration=time.monotonic() - started,
                merge_stats=True,
            )
            results[source] = {
                "ok": not res.used_cached,
                "changed": res.changed,
                "available": True,
                "error": res.error,
                "sha256": res.meta.sha256,
            }
        return results

    def rebuild_mapping(self, en_cards: List[ApiCard], extra_cards: Iterable[ApiCard] = (), catalog_sha: Optional[str] = None) -> CardmarketMapping:
        """Rebuild and persist the product mapping from the English database. Blocking."""
        started = time.monotonic()
        products, created = load_products(self.catalog_path)
        overrides = self.load_overrides()
        pins = {}
        for card in [*en_cards, *extra_cards]:
            identity = card_identity(card)
            for cs in card.card_sets:
                if cs.cardmarket_product_id:
                    key = slot_key(identity, cs.set_code, cs.set_rarity)
                    if key:
                        pins[key] = int(cs.cardmarket_product_id)
        pins.update(overrides)  # explicit overrides win over pinned DB fields
        mapping = CardmarketMapper(contested_policy=self.contested_policy()).build(products, en_cards, pins)
        mapping.meta = {
            "built_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "catalog_created_at": created,
            "catalog_sha256": catalog_sha,
            "reference_cards": len(en_cards),
            "reprint_policy": self.contested_policy(),
            "duration_seconds": round(time.monotonic() - started, 2),
        }
        atomic_write_json(self.mapping_path, mapping.to_dict())
        with self._lock:
            self.mapping = mapping
            self._loaded_signature = None
        self.set_card_reference(en_cards)
        self.set_card_reference(extra_cards)
        self.ensure_loaded()
        return mapping

    # -------------------------------------------------------------- quotes
    def _age_days(self) -> Optional[float]:
        created = _parse_created(self.price_created_at)
        if created is None:
            return None
        return (datetime.now(timezone.utc) - created).total_seconds() / 86400

    def price_for_product(self, product_id: int, metric: Optional[str] = None) -> Tuple[Optional[float], Optional[str]]:
        entry = self.prices.get(int(product_id))
        if not entry:
            return None, None
        wanted = metric or self.metric()
        order = [wanted] + ([m for m in FALLBACK_ORDER if m != wanted] if self.allow_metric_fallback() else [])
        for m in order:
            value = entry[PRICE_METRICS.index(m)]
            if value is not None:
                return value, m
        return None, None

    def identity_for(self, card_id: int, card: Optional[ApiCard] = None) -> str:
        if card is not None and card.konami_id is not None:
            return card_identity(card)
        return (
            self._identity_by_id.get(card_id)
            or self.mapping.identities.get(str(card_id))
            or (card_identity(card) if card is not None else f"c{card_id}")
        )

    def quote(
        self,
        card_id: int,
        set_code: str,
        rarity: str,
        card: Optional[ApiCard] = None,
        pinned_product: Optional[int] = None,
        metric: Optional[str] = None,
    ) -> PriceQuote:
        self.ensure_loaded()
        if pinned_product:
            product, status = int(pinned_product), "mapped"
        else:
            product, status = self.mapping.lookup(slot_key(self.identity_for(card_id, card), set_code, rarity))
        if status == "ambiguous":
            return PriceQuote(STATUS_AMBIGUOUS)
        if product is None:
            return PriceQuote(STATUS_UNMAPPED)
        price, used = self.price_for_product(product, metric)
        if price is None:
            return PriceQuote(STATUS_NO_PRICE, product_id=product, as_of=self.price_created_at)
        age = self._age_days()
        status = STATUS_STALE if age is not None and age > self.stale_after_days() else STATUS_KNOWN
        return PriceQuote(status, price, used, product, self.price_created_at, "cardmarket_price_guide")

    def summary(self) -> Dict[str, Any]:
        self.ensure_loaded()
        stats = dict(self.mapping.stats)
        priced = sum(1 for slot in self.mapping.slots.values() if self.price_for_product(slot["p"])[0] is not None)
        stats.update(
            printing_slots_priced=priced,
            price_entries=len(self.prices),
            price_guide_created_at=self.price_created_at,
            price_guide_age_days=round(self._age_days(), 2) if self._age_days() is not None else None,
            metric=self.metric(),
            metric_label=METRIC_LABELS.get(self.metric(), self.metric()),
            mapping_built_at=self.mapping.meta.get("built_at"),
        )
        return stats
