"""Official Cardmarket bulk downloads: product catalog and price guide.

Both files are published by Cardmarket for Yu-Gi-Oh! (game id 3) without
authentication:

* ``products_singles_3.json`` – ``{"version", "createdAt", "products": [...]}``
  with ``idProduct``, ``name``, ``idCategory``, ``categoryName``,
  ``idExpansion``, ``idMetacard``, ``dateAdded``.
* ``price_guide_3.json`` – ``{"version", "createdAt", "priceGuides": [...]}``
  with ``idProduct``, ``avg``, ``low``, ``trend``, ``avg1``, ``avg7``,
  ``avg30`` (EUR) and ``-foil`` counterparts.

The catalog contains no set codes or rarities; see :mod:`mapping` for how
products are linked to printings. Prices are language-, condition- and
edition-agnostic reference values for the product as a whole.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

try:
    import orjson
except ImportError:  # pragma: no cover
    orjson = None  # type: ignore

PRODUCTS_URL = "https://downloads.s3.cardmarket.com/productCatalog/productList/products_singles_3.json"
PRICE_GUIDE_URL = "https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_3.json"

PRICE_METRICS = ("trend", "low", "avg", "avg1", "avg7", "avg30")
METRIC_LABELS = {
    "trend": "Trend price",
    "low": "Lowest price",
    "avg": "Average sell price",
    "avg1": "1-day average",
    "avg7": "7-day average",
    "avg30": "30-day average",
}

MIN_PRODUCTS = 20000
MIN_PRICE_ENTRIES = 20000


@dataclass(frozen=True)
class CatalogProduct:
    id_product: int
    name: str
    id_expansion: int
    id_metacard: int
    date_added: str


def _load(path: str) -> Any:
    with open(path, "rb") as f:
        raw = f.read()
    if orjson is not None:
        return orjson.loads(raw)
    return json.loads(raw.decode("utf-8-sig"))


def validate_products_payload(data: Any, min_products: int = MIN_PRODUCTS) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("products"), list):
        raise ValueError("Cardmarket product catalog must be an object with a 'products' list")
    products = data["products"]
    if len(products) < min_products:
        raise ValueError(f"Cardmarket product catalog has only {len(products)} products (expected >= {min_products})")
    sample = products[:: max(1, len(products) // 200)]
    for key in ("idProduct", "name", "idExpansion", "idMetacard"):
        missing = sum(1 for p in sample if not isinstance(p, dict) or key not in p)
        if missing > len(sample) * 0.02:
            raise ValueError(f"Cardmarket product catalog schema changed: '{key}' missing")


def validate_price_guide_payload(data: Any, min_entries: int = MIN_PRICE_ENTRIES) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("priceGuides"), list):
        raise ValueError("Cardmarket price guide must be an object with a 'priceGuides' list")
    entries = data["priceGuides"]
    if len(entries) < min_entries:
        raise ValueError(f"Cardmarket price guide has only {len(entries)} entries (expected >= {min_entries})")
    sample = entries[:: max(1, len(entries) // 200)]
    for key in ("idProduct", "trend"):
        missing = sum(1 for p in sample if not isinstance(p, dict) or key not in p)
        if missing > len(sample) * 0.02:
            raise ValueError(f"Cardmarket price guide schema changed: '{key}' missing")


def validate_products_file(path: str) -> None:
    validate_products_payload(_load(path))


def validate_price_guide_file(path: str) -> None:
    validate_price_guide_payload(_load(path))


def parse_products(data: Dict[str, Any]) -> Tuple[List[CatalogProduct], Optional[str]]:
    products: List[CatalogProduct] = []
    for p in data.get("products") or []:
        if not isinstance(p, dict):
            continue
        try:
            products.append(
                CatalogProduct(
                    id_product=int(p["idProduct"]),
                    name=str(p.get("name") or ""),
                    id_expansion=int(p.get("idExpansion") or 0),
                    id_metacard=int(p.get("idMetacard") or 0),
                    date_added=str(p.get("dateAdded") or ""),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return products, data.get("createdAt")


def load_products(path: str, min_products: int = 1) -> Tuple[List[CatalogProduct], Optional[str]]:
    """Load an already downloaded (and size-validated) catalog; schema is re-checked."""
    data = _load(path)
    validate_products_payload(data, min_products=min_products)
    return parse_products(data)


def _price(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # Cardmarket reports 0 for "no data" in several fields; never treat it as a price.
    return number if number > 0 else None


def parse_price_guide(data: Dict[str, Any]) -> Tuple[Dict[int, Tuple[Optional[float], ...]], Optional[str]]:
    """Return ``{idProduct: (trend, low, avg, avg1, avg7, avg30)}`` and ``createdAt``."""
    prices: Dict[int, Tuple[Optional[float], ...]] = {}
    for entry in data.get("priceGuides") or []:
        if not isinstance(entry, dict):
            continue
        try:
            pid = int(entry["idProduct"])
        except (KeyError, TypeError, ValueError):
            continue
        prices[pid] = tuple(_price(entry.get(m)) for m in PRICE_METRICS)
    return prices, data.get("createdAt")


def load_price_guide(path: str, min_entries: int = 1) -> Tuple[Dict[int, Tuple[Optional[float], ...]], Optional[str]]:
    """Load an already downloaded (and size-validated) price guide; schema is re-checked."""
    data = _load(path)
    validate_price_guide_payload(data, min_entries=min_entries)
    return parse_price_guide(data)
