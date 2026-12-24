"""The catalog, prices and collections in the compact form the browser keeps (``src/api/models_app.py``).

The catalog is built once per version. A version is a hash of the content, so an unchanged catalog keeps its
version over a restart and the browser loads nothing again.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Dict, Generic, Iterable, List, Mapping, Optional, Tuple, TypeVar

from src.core import vocabulary
from src.core.audit_snapshots import entry_rows
from src.core.models import ApiCard, Collection
from src.services import value_rule, ygo_api
from src.services.async_utils import io_bound
from src.services.catalog_sets import belongs_to, image_key
from src.services.market_values import CardRef, references
from src.services.price_rule import cents
from src.services.sealed.shop_products import names_by_set
from src.services.shown_price import STATES, ShownPrices, card_prices

logger = logging.getLogger(__name__)

SERVER_ID = uuid.uuid4().hex
TEXT_LANGUAGES = ("en", "de", "fr", "it", "pt")
SET_LIST_RETRY_SECONDS = 600

T = TypeVar("T")


class Words(Generic[T]):
    """Numbers words in the order they are first seen."""

    def __init__(self, known: Iterable[T] = ()) -> None:
        self._index: Dict[T, int] = {}
        for word in known:
            self.number(word)

    def number(self, word: T) -> int:
        return self._index.setdefault(word, len(self._index))

    def number_or_none(self, word: Optional[T]) -> Optional[int]:
        return self.number(word) if word else None

    @property
    def list(self) -> List[T]:
        return list(self._index)


@dataclass(frozen=True)
class CatalogData:
    version: str
    cards: bytes
    printings: bytes
    card_ids: Tuple[int, ...]
    printing_refs: Tuple[CardRef, ...]  # every printing, in order
    card_prices: Dict[int, int]  # whole cents, in euros


@dataclass(frozen=True)
class PriceData:
    version: str
    body: bytes


@dataclass
class _Kept(Generic[T]):
    stamp: Any = None
    value: Optional[T] = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def to_json(content: Dict[str, Any]) -> bytes:
    return json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()


def _versioned(content: Dict[str, Any]) -> str:
    return hashlib.sha256(to_json(content)).hexdigest()[:16]


def _changed_at(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def catalog_columns(cards: List[ApiCard]) -> Dict[str, Any]:
    types, races, attributes, archetypes = Words[str](), Words[str](), Words[str](), Words[str]()
    category_sets, arrow_sets = Words[Tuple[str, ...]](), Words[Tuple[str, ...]]()
    columns: Dict[str, List[Any]] = {name: [] for name in (
        "id", "name", "type", "categories", "race", "attribute", "archetype", "level", "link", "arrows", "scale",
        "attack", "defense", "images")}
    for card in cards:
        monster = vocabulary.card_kind(card.type) in ("monster", "token")
        categories = tuple(term["id"] for term in vocabulary.MONSTER_CATEGORIES
                           if monster and card.matches_category(term["id"]))
        images = list(dict.fromkeys([card.get_best_image_id(), *(image.id for image in card.card_images)]))
        row = {
            "id": card.id, "name": card.name, "type": types.number(card.type),
            "categories": category_sets.number(categories), "race": races.number_or_none(card.race),
            "attribute": attributes.number_or_none(card.attribute),
            "archetype": archetypes.number_or_none(card.archetype), "level": card.level, "link": card.linkval,
            "arrows": arrow_sets.number_or_none(tuple(card.linkmarkers or ())),
            "scale": card.scale, "attack": card.atk, "defense": card.def_, "images": images,
        }
        for name, value in row.items():
            columns[name].append(value)
    return {
        "types": types.list, "kinds": [vocabulary.card_kind(name) for name in types.list],
        "category_sets": [list(names) for names in category_sets.list],
        "arrow_sets": [list(names) for names in arrow_sets.list], "races": races.list,
        "attributes": attributes.list, "archetypes": archetypes.list, **columns,
    }


def printing_columns(cards: List[ApiCard], set_list: List[Dict[str, Any]], products: Mapping[str, List[Dict[str, str]]] = MappingProxyType({})) -> Dict[str, Any]:
    """``products``: the sealed products by the id of their set."""
    exact = {(str(entry.get("code", "")).upper(), html.unescape(name or "")): entry for entry in set_list if isinstance(entry, dict)
             for name in [*(entry.get("names") or []), entry.get("name")]}
    mains = {code: entry for (code, _), entry in exact.items() if entry.get("primary", True)}
    sets, rarities = Words[Tuple[str, str]](), Words[str]()
    columns: Dict[str, List[Any]] = {name: [] for name in ("card", "set", "code", "rarity", "image")}
    for position, card in enumerate(cards):
        for printing in card.card_sets:
            code = printing.set_code.strip()
            columns["card"].append(position)
            columns["set"].append(sets.number((code.split("-", 1)[0].upper(), printing.set_name)))
            columns["code"].append(code)
            columns["rarity"].append(rarities.number(printing.set_rarity))
            columns["image"].append(printing.image_id)

    def cover(code: str, name: str) -> Optional[str]:
        this, main = exact.get((code, html.unescape(name))), mains.get(code)
        if this:
            return image_key(this)
        return code if main is None or belongs_to(name, main.get("name")) else None

    def described(code: str, name: str) -> Dict[str, Any]:
        entry = mains.get(code) or {}
        this = exact.get((code, html.unescape(name))) or {}
        return {"code": code, "name": name, "released": this.get("date") or None, "code_released": entry.get("date") or None,
                "picture": this.get("picture"), "cover": cover(code, name), "source_name": this.get("source_name"),
                **({"products": products[this["id"]]} if this.get("id") in products else {})}

    return {"sets": [described(*names) for names in sets.list], "rarities": rarities.list, **columns}


def build_catalog(cards: List[ApiCard], set_list: List[Dict[str, Any]], products: Mapping[str, List[Dict[str, str]]] = MappingProxyType({})) -> CatalogData:
    columns, printings = catalog_columns(cards), printing_columns(cards, set_list, products)
    version = _versioned({"cards": columns, "printings": printings, "texts": [card.desc for card in cards]})
    return CatalogData(
        version=version, cards=to_json({"version": version, **columns}),
        printings=to_json({"version": version, **printings}), card_ids=tuple(card.id for card in cards),
        printing_refs=tuple(references(cards)), card_prices=card_prices(cards))


def price_columns(catalog: CatalogData, prices: ShownPrices) -> Dict[str, Any]:
    """One price per printing, in the order of the catalog: the market's, the same for every account."""
    dates, table = Words[str](), prices.table(catalog.card_prices)
    columns: Dict[str, List[Any]] = {name: [] for name in ("cents", "state", "low", "high", "date", "certainty")}
    for ref in catalog.printing_refs:
        shown = table.of(ref)
        columns["cents"].append(shown.cents)
        columns["state"].append(STATES.index(shown.state))
        columns["low"].append(shown.low)
        columns["high"].append(shown.high)
        columns["date"].append(dates.number_or_none(shown.date))
        columns["certainty"].append(value_rule.CERTAINTIES.index(shown.certainty))
    return {"dates": dates.list, **columns}


def finish_prices(catalog: CatalogData, columns: Dict[str, Any], rule: Mapping[str, Any], own: Mapping[str, Mapping[str, Any]]) -> PriceData:
    """The prices for one account's pages (multi-user, fork): its own prices over the market's, and its pricing rule
    (which values its sums count, the price of a copy without one)."""
    content: Dict[str, Any] = {"catalog": catalog.version, "currency": "EUR", "states": list(STATES), **columns}
    if own:
        content = {**content, **{name: list(columns[name]) for name in ("cents", "state", "low", "high", "date", "certainty")}}
        dates = list(columns["dates"])
        manual, priced = value_rule.CERTAINTIES.index("manual"), STATES.index("normal")  # an ordinary value, recorded by hand
        for place, ref in enumerate(catalog.printing_refs):
            found = own.get(f"card/{ref.card_id}/{ref.variant_id}")
            if found:
                amount = max(1, round(float(found["price"]) * 100))
                day = str(found.get("at", ""))[:10] or None
                if day and day not in dates:
                    dates.append(day)
                content["cents"][place] = content["low"][place] = content["high"][place] = amount
                content["state"][place], content["certainty"][place] = priced, manual
                content["date"][place] = dates.index(day) if day else None
        content["dates"] = dates
    content.update({"certainties": list(value_rule.CERTAINTIES), "mode": rule["mode"], "counted": list(value_rule.counted(rule["mode"])),
                    "fallback": max(1, round(rule["fallback_price"] * 100)) if rule["fallback_enabled"] and rule["fallback_price"] > 0 else None})
    version = _versioned(content)
    return PriceData(version, to_json({"version": version, **content}))


def build_prices(catalog: CatalogData, prices: ShownPrices) -> PriceData:
    """The prices for the current account's pages."""
    from src.services.personal_prices import personal_prices

    return finish_prices(catalog, price_columns(catalog, prices), value_rule.settings(), personal_prices.prices())


def collection_columns(filename: str, collection: Collection, revision: str) -> Dict[str, Any]:
    rarities, languages = Words[str](), Words[str]()
    conditions = Words[str](term["id"] for term in vocabulary.conditions())
    storages = Words[str](storage.name for storage in collection.storage_definitions)
    columns: Dict[str, List[Any]] = {name: [] for name in (
        "card_id", "variant_id", "set_code", "rarity", "image_id", "quantity", "condition", "language",
        "first_edition", "storage", "position", "paid_cents", "bought", "added")}
    for stack in entry_rows(collection.cards).values():  # a stack that the file lists twice is one row
        row = {
            "card_id": stack["card_id"], "variant_id": stack["variant_id"], "set_code": stack["set_code"],
            "rarity": rarities.number(stack["rarity"]),
            "image_id": stack["image_id"], "quantity": stack["quantity"],
            "condition": conditions.number(stack["condition"]),
            "language": languages.number(stack["language"]), "first_edition": stack["first_edition"],
            "storage": storages.number_or_none(stack["storage_location"]), "position": stack["storage_position"],
            "paid_cents": cents(stack["purchase_price"]), "bought": stack["purchase_date"],
            "added": stack.get("scanned_at"),
        }
        for name, value in row.items():
            columns[name].append(value)
    defined = {storage.name: storage for storage in collection.storage_definitions}
    return {
        "file": filename, "name": collection.name, "revision": revision, "rarities": rarities.list,
        "conditions": conditions.list, "languages": languages.list,
        "storages": [{"name": name, "type": defined[name].type if name in defined else "",
                      "set_code": defined[name].set_code if name in defined else None} for name in storages.list],
        "names": {card.card_id: card.name for card in collection.cards}, "entries": columns,
    }


class AppData:
    """Keeps the built forms until their source changes."""

    def __init__(self, ygo_service: Any, prices: ShownPrices) -> None:
        self._ygo, self._shown = ygo_service, prices
        self._catalog: _Kept[CatalogData] = _Kept()
        self._prices: _Kept[PriceData] = _Kept()  # its lock guards the shared columns
        self._columns: _Kept[Dict[str, Any]] = _Kept()
        self._finished: Dict[Any, PriceData] = {}  # by account's rule and own prices
        self._set_list_failed_at: Optional[float] = None

    async def catalog(self) -> CatalogData:
        cards = await self._ygo.load_card_database("en")
        async with self._catalog.lock:
            book = getattr(self._shown, "book", None)
            # An edit is in the overlay file a moment before it is in the cards. Who asks in between gets the cards of
            # before, so the time of the file alone would keep those for good.
            stamp = (id(cards), len(cards), self._ygo.times_shown.get("en"), _changed_at(self._ygo._get_db_file("en")),
                     _changed_at(ygo_api.overlay_path()), _changed_at(ygo_api.SETS_FILE), _changed_at(book.links_path) if book else None)
            if self._catalog.value is None or self._catalog.stamp != stamp or self._set_list_is_due():
                set_list = await self._set_list()
                products = await io_bound(names_by_set, book)
                self._catalog.value = await io_bound(build_catalog, cards, set_list, products)
                self._catalog.stamp = stamp
            return self._catalog.value

    def _set_list_is_due(self) -> bool:
        failed_at = self._set_list_failed_at
        return failed_at is not None and time.monotonic() - failed_at >= SET_LIST_RETRY_SECONDS

    async def _set_list(self) -> List[Dict[str, Any]]:
        """The release days. Without them the catalog is complete except for the days."""
        if self._set_list_failed_at is not None and not self._set_list_is_due():
            return []
        try:
            set_list = await self._ygo.get_all_sets_info()
        except Exception as error:  # requests, JSON, disk: all mean "no list now"
            logger.warning("The list of sets could not be loaded: %s", error)
            self._set_list_failed_at = time.monotonic()
            return []
        self._set_list_failed_at = None
        return set_list

    async def prices(self) -> PriceData:
        catalog = await self.catalog()
        from src.services.personal_prices import personal_prices

        async with self._prices.lock:
            stamp = (catalog.version, catalog.card_prices, *self._shown.stamp())
            if self._columns.value is None or self._columns.stamp != stamp:
                self._columns.value = await io_bound(price_columns, catalog, self._shown)
                self._columns.stamp = stamp
                self._finished.clear()
            columns = self._columns.value
        # Multi-user (fork): finished per account, from the shared columns; a few accounts are kept.
        rule, own = await io_bound(value_rule.settings), await io_bound(personal_prices.prices)
        mark = (catalog.version, id(columns), tuple(sorted(rule.items())), tuple(sorted((key, value.get("price"), value.get("at")) for key, value in own.items())))
        found = self._finished.get(mark)
        if found is None:
            found = await io_bound(finish_prices, catalog, columns, rule, own)
            self._finished[mark] = found
            while len(self._finished) > 8:
                self._finished.pop(next(iter(self._finished)))
        return found

    def text_languages(self) -> List[str]:
        return [name for name in TEXT_LANGUAGES if os.path.exists(self._ygo._get_db_file(name))]

    async def texts(self, catalog: CatalogData, language: str) -> bytes:
        cards = {card.id: card for card in await self._ygo.load_card_database(language)}
        found = [cards.get(card_id) for card_id in catalog.card_ids]
        return await io_bound(to_json, {
            "version": catalog.version, "language": language,
            "name": [card.name if card else None for card in found],
            "text": [card.desc if card else None for card in found]})
