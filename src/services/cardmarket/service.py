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
from src.services.cardmarket.catalog import CatalogProduct, PriceTable
from src.services.cardmarket.mapping import (
    CardmarketMapper,
    CardmarketMapping,
    card_identity,
    normalize_override,
    normalize_product_name,
    slot_key,
)
from src.services.multisource.downloader import DownloadError, SourceDownloader, atomic_write_json
from src.services.multisource.state import SOURCE_CM_CATALOG, SOURCE_CM_PRICE_GUIDE, SourceStateStore

logger = logging.getLogger(__name__)

STATUS_KNOWN = "known"
STATUS_STALE = "stale"
STATUS_NO_PRICE = "no_price"
STATUS_AMBIGUOUS = "ambiguous"
STATUS_UNMAPPED = "unmapped"

FALLBACK_ORDER = ("trend", "avg7", "avg30", "avg", "avg1", "low")


def cardmarket_product_url(product_id: int) -> str:
    """Cardmarket resolves product pages by id (redirects to the product slug)."""
    return f"https://www.cardmarket.com/en/YuGiOh/Products?idProduct={int(product_id)}"


def cardmarket_search_url(name: str) -> str:
    from urllib.parse import quote_plus

    return f"https://www.cardmarket.com/en/YuGiOh/Products/Search?searchString={quote_plus(name or '')}"


@dataclass(frozen=True)
class PriceQuote:
    status: str
    price: Optional[float] = None
    metric: Optional[str] = None
    product_id: Optional[int] = None
    as_of: Optional[str] = None
    source: Optional[str] = None  # "cardmarket_price_guide" | "imported" | "price_book"
    # From the price book (one value for every screen): how sure, how the product was found, why less than sure.
    certainty: Optional[str] = None  # verified | manual | inferred | estimated | unknown
    method: Optional[str] = None
    marks: Tuple[str, ...] = ()
    products: Tuple[int, ...] = ()
    low: Optional[float] = None
    high: Optional[float] = None
    state: Optional[str] = None
    offer: Optional[float] = None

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
        self.on_override: Optional[Callable[..., None]] = None
        self.mapping: CardmarketMapping = CardmarketMapping()
        self.prices = PriceTable()
        self.price_created_at: Optional[str] = None
        self.generation = 0
        self._mapping_signature: Optional[Tuple] = None
        self._price_signature: Optional[Tuple] = None
        self._catalog_cache: Dict[int, CatalogProduct] = {}
        self._catalog_sig: Optional[Tuple] = None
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
    def load_overrides(self) -> Dict[str, Dict[str, Any]]:
        """Manual mappings: ``{slot_key: {product_id|None, card_id, set_code, rarity, ...}}``.

        ``product_id: None`` is a manual *block*: the slot stays unpriced even if
        the automatic mapping finds a product. Legacy ``{key: int}`` entries load too.
        """
        try:
            with open(self.overrides_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for key, value in data.items():
            entry = normalize_override(value)
            if entry is not None:
                out[str(key)] = entry
        return out

    def set_override(
        self,
        card: ApiCard,
        set_code: str,
        rarity: str,
        product_id: Optional[int],
        *,
        block: bool = False,
        note: Optional[str] = None,
        variant_id: Optional[str] = None,
    ) -> str:
        """Manually verify a product for a printing slot.

        ``product_id`` set: pin that product. ``block=True``: mark the automatic
        mapping as wrong (slot stays unpriced). Neither: remove the manual entry so
        the automatic mapping applies again.
        """
        key = slot_key(card_identity(card), set_code, rarity)
        if not key:
            raise ValueError(f"'{set_code}' / '{rarity}' is not a confirmed printing")
        with self._lock:
            overrides = self.load_overrides()
            if product_id is None and not block:
                overrides.pop(key, None)
            else:
                expansion = None
                if product_id is not None:
                    # Use the catalog only if it is already loaded (manual mapping dialog);
                    # never load ~90k products into the server just for this field.
                    product = self._catalog_cache.get(int(product_id)) if self._catalog_cache else None
                    expansion = product.id_expansion if product else None
                overrides[key] = {
                    "product_id": int(product_id) if product_id is not None else None,
                    "expansion_id": expansion,
                    "card_id": card.id,
                    "set_code": set_code,
                    "rarity": rarity,
                    "variant_id": variant_id,
                    "note": note,
                    "source": "user",
                    "verified_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                }
            self._backup_overrides()
            atomic_write_json(self.overrides_path, overrides, indent=2)
            self._mapping_signature = None  # force re-application on next load
        if self.on_override is not None:  # the price book states the same link (one place for all values)
            self.on_override(card.id, set_code, rarity, product_id, block=block, note=note, variant_id=variant_id)
        self.ensure_loaded()
        return key

    OVERRIDE_BACKUPS_TO_KEEP = 20

    def override_backup_dir(self) -> str:
        return os.path.join(self.data_dir, "backups", "cardmarket_overrides")

    def _backup_overrides(self) -> Optional[str]:
        """Keep a copy of the manual mappings before every change (newest 20)."""
        import shutil

        if not os.path.exists(self.overrides_path):
            return None
        directory = self.override_backup_dir()
        os.makedirs(directory, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = os.path.join(directory, f"cardmarket_overrides.{stamp}.json")
        shutil.copy2(self.overrides_path, target)
        backups = sorted(f for f in os.listdir(directory) if f.endswith(".json"))
        for old in backups[:-self.OVERRIDE_BACKUPS_TO_KEEP]:
            try:
                os.remove(os.path.join(directory, old))
            except OSError:
                pass
        return target

    def list_override_backups(self):
        directory = self.override_backup_dir()
        if not os.path.isdir(directory):
            return []
        return sorted((os.path.join(directory, f) for f in os.listdir(directory) if f.endswith(".json")), reverse=True)

    def restore_overrides(self, backup_path: Optional[str] = None) -> int:
        """Restore manual mappings from the newest (or given) backup; returns entry count."""
        backups = self.list_override_backups()
        path = backup_path or (backups[0] if backups else None)
        if not path or not os.path.exists(path):
            raise FileNotFoundError("No backup of manual Cardmarket mappings available")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Backup is not a mapping file")
        with self._lock:
            self._backup_overrides()
            atomic_write_json(self.overrides_path, data, indent=2)
            self._mapping_signature = None
        self.ensure_loaded()
        return len(data)

    # ------------------------------------------------------------ loading
    @staticmethod
    def _stat(path: str):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def ensure_loaded(self) -> None:
        """(Re)load mapping/overrides and prices from disk when the files changed."""
        map_sig = (self._stat(self.mapping_path), self._stat(self.overrides_path))
        price_sig = self._stat(self.price_guide_path)
        if map_sig == getattr(self, "_mapping_signature", None) and price_sig == getattr(self, "_price_signature", None):
            return
        with self._lock:
            changed = False
            if map_sig != getattr(self, "_mapping_signature", None):
                mapping = CardmarketMapping()
                if os.path.exists(self.mapping_path):
                    try:
                        with open(self.mapping_path, "r", encoding="utf-8") as f:
                            mapping = CardmarketMapping.from_dict(json.load(f))
                    except (OSError, ValueError) as exc:
                        logger.error("Cardmarket mapping unreadable: %s", exc)
                mapping.apply_overrides(self.load_overrides())
                self.mapping = mapping
                self._mapping_signature = map_sig
                changed = True
            if price_sig != getattr(self, "_price_signature", None):
                if os.path.exists(self.price_guide_path):
                    try:
                        self.prices, self.price_created_at = self._load_prices(price_sig)
                    except Exception as exc:
                        logger.error("Cardmarket price guide unreadable: %s", exc)
                self._price_signature = price_sig
                changed = True
            if changed:
                self.generation += 1

    @property
    def price_cache_path(self) -> str:
        return self.price_guide_path + ".table"

    def _load_prices(self, price_sig) -> Tuple[PriceTable, Optional[str]]:
        """Load prices from the binary cache if it matches the guide, else parse and cache."""
        signature = list(price_sig) if price_sig else None
        if os.path.exists(self.price_cache_path):
            try:
                table, header = PriceTable.read(self.price_cache_path)
                if header.get("source_signature") == signature:
                    return table, header.get("created_at")
            except (OSError, ValueError, KeyError) as exc:
                logger.warning("Rebuilding Cardmarket price cache: %s", exc)
        table, created = load_price_guide(self.price_guide_path)
        try:
            table.write(self.price_cache_path, {"created_at": created, "source_signature": signature})
        except OSError as exc:
            logger.warning("Could not write Cardmarket price cache: %s", exc)
        return table, created

    # ----------------------------------------------------------- catalog
    def _catalog(self) -> Dict[int, CatalogProduct]:
        """Product catalog by id (loaded lazily, for the manual mapping UI)."""
        sig = self._stat(self.catalog_path)
        if getattr(self, "_catalog_sig", None) != sig:
            products: Dict[int, CatalogProduct] = {}
            if sig is not None:
                try:
                    items, _created = load_products(self.catalog_path)
                    products = {p.id_product: p for p in items}
                except Exception as exc:
                    logger.error("Cardmarket catalog unreadable: %s", exc)
            self._catalog_cache = products
            self._catalog_sig = sig
        return self._catalog_cache

    def release_catalog(self) -> None:
        self._catalog_cache = {}
        self._catalog_sig = None

    def catalog_product(self, product_id: int) -> Optional[CatalogProduct]:
        return self._catalog().get(int(product_id))

    def candidates(self, card: ApiCard, set_code: str, rarity: str) -> Dict[str, Any]:
        """Products that could belong to a printing, for manual verification.

        Returns every product of the card (all expansions), each with its
        expansion's mapping status and current prices, plus the current mapping.
        """
        self.ensure_loaded()
        identity = card_identity(card)
        names = {normalize_product_name(n)[0] for n in (card.name, card.name_en) if n}
        catalog = self._catalog()
        rows = []
        for product in catalog.values():
            key, _skill = normalize_product_name(product.name)
            if key not in names:
                continue
            exp = self.mapping.expansions.get(str(product.id_expansion), {})
            price = self.prices.get(product.id_product) or ()
            rows.append({
                "product_id": product.id_product,
                "name": product.name,
                "expansion_id": product.id_expansion,
                "expansion_set": exp.get("mapped_set") or exp.get("best_set"),
                "expansion_status": exp.get("status", "unknown"),
                "official_slug": exp.get("official_slug"),
                "metacard": product.id_metacard,
                "date_added": product.date_added,
                "prices": dict(zip(PRICE_METRICS, price, strict=True)) if price else {},
                "url": cardmarket_product_url(product.id_product),
            })
        key = slot_key(identity, set_code, rarity)
        set_name = next((cs.set_name for cs in card.card_sets if cs.set_code.upper() == set_code.upper()), None)
        rows.sort(key=lambda r: (r["expansion_set"] != set_name, r["expansion_set"] or "", r["product_id"]))
        product_id, status = self.mapping.lookup(key)
        return {
            "slot": key,
            "status": status,
            "reason": self.mapping.ambiguous.get(key) or self.mapping.unresolved.get(key) if key else None,
            "current": self.mapping.slots.get(key) if key else None,
            "blocked": self.mapping.blocked.get(key) if key else None,
            "product_id": product_id,
            "candidates": rows,
            "search_url": cardmarket_search_url(card.name_en or card.name),
        }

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
    UPSTREAM_DOCUMENTS = {SOURCE_CM_CATALOG: "cardmarket_singles", SOURCE_CM_PRICE_GUIDE: "cardmarket_guide"}

    def _upstream_active(self) -> bool:
        """True when the app's update scheduler collects Cardmarket's files (then we never download them)."""
        try:
            from src.services.sources import UpdateSettings
            from src.services.update_scheduler import switched_off
            settings = UpdateSettings().get()
            return bool(settings["enabled"] and settings["sources"].get("cardmarket", True) and not switched_off())
        except Exception:  # pragma: no cover
            return False

    def _from_upstream(self, source: str, path: str, validator) -> Optional[Dict[str, Any]]:
        """Use the copy the update scheduler downloaded (data/sources/<name>.json.gz, the file verbatim)."""
        import gzip
        import hashlib
        up = os.path.join(self.data_dir, "sources", f"{self.UPSTREAM_DOCUMENTS[source]}.json.gz")
        if not os.path.exists(up):
            return None
        started = time.monotonic()
        self.state.mark_attempt(source)
        try:
            with gzip.open(up, "rb") as fh:
                body = fh.read()
            old_sha = None
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    old_sha = hashlib.sha256(fh.read()).hexdigest()
            sha = hashlib.sha256(body).hexdigest()
            changed = sha != old_sha
            if changed:
                tmp = path + ".upstream.tmp"
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(tmp, "wb") as fh:
                    fh.write(body)
                try:
                    validator(tmp)
                except Exception as exc:
                    os.remove(tmp)
                    raise DownloadError(f"collected copy rejected: {exc}") from exc
                os.replace(tmp, path)
        except (OSError, EOFError, DownloadError) as exc:
            self.state.mark_result(source, False, errors=[str(exc)], duration=time.monotonic() - started)
            return {"ok": False, "error": str(exc), "changed": False, "available": os.path.exists(path)}
        self.state.mark_result(source, True, changed=changed, stats={
            "file_size": len(body), "from": "update scheduler", "collected_at": datetime.fromtimestamp(
                os.path.getmtime(up), timezone.utc).isoformat()}, duration=time.monotonic() - started,
            merge_stats=True)
        return {"ok": True, "changed": changed, "available": True, "error": None, "sha256": sha,
                "from_upstream": True}

    def download(self) -> Dict[str, Any]:
        """Catalog and price guide (conditional, validated). Blocking.

        When the app's update scheduler collects Cardmarket's files every night, its copies are used
        and nothing is downloaded a second time; otherwise the files are fetched here."""
        results: Dict[str, Any] = {}
        upstream = self._upstream_active()
        for source, url, path, validator in (
            (SOURCE_CM_CATALOG, PRODUCTS_URL, self.catalog_path, validate_products_file),
            (SOURCE_CM_PRICE_GUIDE, PRICE_GUIDE_URL, self.price_guide_path, validate_price_guide_file),
        ):
            if upstream:
                res = self._from_upstream(source, path, validator)
                results[source] = res or {"ok": False, "changed": False, "available": os.path.exists(path),
                                          "error": "waiting for the update scheduler's first Cardmarket download"}
                continue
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
        pins: Dict[str, Any] = {}
        for card in [*en_cards, *extra_cards]:
            identity = card_identity(card)
            for cs in card.card_sets:
                if cs.cardmarket_product_id:
                    key = slot_key(identity, cs.set_code, cs.set_rarity)
                    if key:
                        pins[key] = {
                            "product_id": int(cs.cardmarket_product_id), "card_id": card.id, "set_code": cs.set_code,
                            "rarity": cs.set_rarity, "variant_id": cs.variant_id, "source": "database_field",
                        }
        pins.update(self.load_overrides())  # explicit manual mappings win over pinned DB fields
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
            self._mapping_signature = None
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
        if status == "blocked":
            return PriceQuote(STATUS_UNMAPPED, source="manual_block")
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
        total = stats.get("printing_slots_total") or 0
        age = self._age_days()
        stats.update(
            printing_slots_mapped=len(self.mapping.slots),
            printing_slots_priced=priced,
            mapped_without_price=len(self.mapping.slots) - priced,
            pricing_coverage_pct=round(priced / total * 100, 2) if total else 0.0,
            mapping_coverage_pct=round(len(self.mapping.slots) / total * 100, 2) if total else 0.0,
            manual_mappings=sum(1 for s in self.mapping.slots.values() if s.get("m") == "manual"),
            manual_blocks=len(self.mapping.blocked),
            price_entries=len(self.prices),
            price_guide_created_at=self.price_created_at,
            price_guide_age_days=round(age, 2) if age is not None else None,
            price_guide_stale=bool(age is not None and age > self.stale_after_days()),
            metric=self.metric(),
            metric_label=METRIC_LABELS.get(self.metric(), self.metric()),
            mapping_built_at=self.mapping.meta.get("built_at"),
        )
        return stats
