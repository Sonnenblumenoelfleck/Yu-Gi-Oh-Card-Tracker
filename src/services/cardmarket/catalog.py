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


class PriceTable:
    """Compact price storage: ``{idProduct: (trend, low, avg, avg1, avg7, avg30)}``.

    One ``array('d')`` per metric (NaN = no data) plus an index dict keeps the
    ~90k-product guide at a few MB instead of ~90 MB of tuples of floats.
    """

    def __init__(self) -> None:
        from array import array

        self._index: Dict[int, int] = {}
        self._columns = [array("d") for _ in PRICE_METRICS]

    def add(self, product_id: int, values) -> None:
        nan = float("nan")
        if product_id in self._index:
            row = self._index[product_id]
            for col, value in zip(self._columns, values):
                col[row] = nan if value is None else float(value)
            return
        self._index[product_id] = len(self._columns[0])
        for col, value in zip(self._columns, values):
            col.append(nan if value is None else float(value))

    def get(self, product_id, default=None):
        row = self._index.get(int(product_id))
        if row is None:
            return default
        return tuple(None if v != v else v for v in (col[row] for col in self._columns))

    def __getitem__(self, product_id):
        value = self.get(product_id)
        if value is None:
            raise KeyError(product_id)
        return value

    def __contains__(self, product_id) -> bool:
        return int(product_id) in self._index

    def __len__(self) -> int:
        return len(self._index)

    def __bool__(self) -> bool:
        return bool(self._index)

    # ---- binary cache (no per-entry Python objects when loading) -----------
    def write(self, path: str, header: Dict[str, Any]) -> None:
        import os
        import tempfile
        from array import array

        ids = array("q", sorted(self._index, key=self._index.get))
        meta = json.dumps({**header, "count": len(ids), "metrics": list(PRICE_METRICS)}).encode("utf-8")
        directory = os.path.dirname(os.path.abspath(path)) or "."
        fd, tmp = tempfile.mkstemp(prefix=".openyugi-prices-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(len(meta).to_bytes(4, "little"))
                f.write(meta)
                ids.tofile(f)
                for col in self._columns:
                    col.tofile(f)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    @classmethod
    def read(cls, path: str) -> Tuple["PriceTable", Dict[str, Any]]:
        from array import array

        table = cls()
        with open(path, "rb") as f:
            size = int.from_bytes(f.read(4), "little")
            header = json.loads(f.read(size).decode("utf-8"))
            count = int(header["count"])
            if header.get("metrics") != list(PRICE_METRICS):
                raise ValueError("price cache metrics changed")
            ids = array("q")
            ids.fromfile(f, count)
            columns = []
            for _ in PRICE_METRICS:
                col = array("d")
                col.fromfile(f, count)
                columns.append(col)
        table._index = {pid: row for row, pid in enumerate(ids)}
        table._columns = columns
        return table, header


def parse_price_guide(data: Dict[str, Any]) -> Tuple[PriceTable, Optional[str]]:
    """Return a :class:`PriceTable` and ``createdAt``."""
    prices = PriceTable()
    for entry in data.get("priceGuides") or []:
        if not isinstance(entry, dict):
            continue
        try:
            pid = int(entry["idProduct"])
        except (KeyError, TypeError, ValueError):
            continue
        prices.add(pid, [_price(entry.get(m)) for m in PRICE_METRICS])
    return prices, data.get("createdAt")


def load_price_guide(path: str, min_entries: int = 1) -> Tuple["PriceTable", Optional[str]]:
    """Load an already downloaded (and size-validated) price guide; schema is re-checked."""
    data = _load(path)
    validate_price_guide_payload(data, min_entries=min_entries)
    result = parse_price_guide(data)
    del data
    _trim_heap()
    return result


def _trim_heap() -> None:
    """Return memory freed by large JSON parses to the OS (glibc only)."""
    import gc

    gc.collect()
    try:
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
