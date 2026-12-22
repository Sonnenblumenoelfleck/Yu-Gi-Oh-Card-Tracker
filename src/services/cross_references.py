"""Which Cardmarket product belongs to which TCGplayer product, as CardTrader states it.

TCGTracking's open API (https://openapi.tcgtracking.com, no key, ETag) publishes TCGplayer's products per set together
with the Cardmarket product number that CardTrader keeps for the same card. That number is someone else's link, not a
proof: ``market_links`` only accepts it where Cardmarket's own list agrees that the product is this card in this set,
and counts it as one piece of evidence next to the others. It is wrong now and then (CardTrader links SGX3-ENI31
*Book of Moon* to *Book of Life*), which is exactly what that check catches.

Stored as ``data/sources/tcgtracking_links.json.gz``:
``{"fetched_at", "sets": {"<id>": {"name", "modified", "rows": [[tcgplayer id, cardmarket id or null, number, rarity]]}}}``.
Only sets whose products changed since the last run are asked again, so a weekly run is a few dozen requests.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from src.services.offload import io_bound
from src.services.sources import MAX_SHRINK, Checked, SourceClient, SourceError, iso
from src.services.update_scheduler import Job

TCGTRACKING = "https://openapi.tcgtracking.com/"
YUGIOH = 2  # TCGplayer's category
DOCUMENT = "tcgtracking_links"
SETS = "tcgtracking_sets"
SAVE_EVERY = 25
MISSING_SETS = 0.05


def _check_sets(value: Any) -> Checked:
    sets = value.get("sets") if isinstance(value, dict) else None
    good = isinstance(sets, list) and sets and all(isinstance(s, dict) and type(s.get("id")) is int for s in sets)
    return Checked(len(sets) if good else 0, None if good else "no sets")


def card_rows(document: Mapping[str, Any]) -> List[List[Any]]:
    """The numbered products of one set: ``[tcgplayer id, cardmarket id or None, number, rarity]``."""
    rows = []
    for product in document.get("products") or []:
        number = str(product.get("number") or "").strip()
        if not number or number.upper() == "N/A" or type(product.get("id")) is not int:
            continue
        cardmarket = product.get("cardmarket_id")
        rows.append([product["id"], cardmarket if type(cardmarket) is int and cardmarket > 0 else None,
                     number, str(product.get("rarity") or "")])
    return rows


def links_of(document: Optional[Mapping[str, Any]]) -> Dict[int, int]:
    """TCGplayer product -> the Cardmarket product CardTrader names for it. A Cardmarket product named for products
    with different numbers is left out: one of the two is wrong and nobody can tell which."""
    numbers: Dict[int, set] = {}
    links: Dict[int, int] = {}
    for entry in ((document or {}).get("sets") or {}).values():
        for tcg, cardmarket, number, _ in entry.get("rows") or ():
            if cardmarket:
                links[tcg] = cardmarket
                numbers.setdefault(cardmarket, set()).add(str(number).upper())
    return {tcg: cm for tcg, cm in links.items() if len(numbers[cm]) == 1}


class CrossReferences:
    def __init__(self, client: SourceClient):
        self.client = client

    async def refresh(self, progress: Callable[[str], None] = lambda _: None) -> Dict[str, Any]:
        store = self.client.store
        listed = await self.client.download(SETS, f"{TCGTRACKING}v1/{YUGIOH}/sets", check=_check_sets)
        if listed is not None:
            await self.client.keep(SETS)
        else:
            listed = await io_bound(store.read, SETS)
        if not listed:
            raise SourceError("tcgtracking", "no list of sets")
        old = await io_bound(store.read, DOCUMENT) or {}
        before: Dict[str, Any] = old.get("sets") or {}
        wanted = {str(s["id"]): s for s in listed["sets"] if s.get("product_count")}
        done = {k: v for k, v in before.items() if k in wanted and v.get("modified") == wanted[k].get("products_modified")}
        waiting = [k for k in sorted(wanted, key=int) if k not in done]
        failed: List[str] = []

        def save(sets: Dict[str, Any]) -> None:
            body = {"fetched_at": iso(self.client.clock()), "source": "TCGTracking open API (CardTrader links)",
                    "sets": sets}
            store.write(DOCUMENT, json.dumps(body, separators=(",", ":")).encode("utf-8"))

        try:
            for n, key in enumerate(waiting, 1):
                entry = wanted[key]
                rows = await self._set(key)
                if rows is None:
                    failed.append(key)
                    if key in before:
                        done[key] = before[key]  # the last good answer stays until a new one comes
                else:
                    done[key] = {"name": entry.get("name"), "modified": entry.get("products_modified"), "rows": rows}
                progress(f"{len(wanted) - len(waiting) + n} of {len(wanted)} sets")
                if n % SAVE_EVERY == 0:
                    await io_bound(save, {**before, **done})  # an interrupted run continues with what it has
        except SourceError:
            await io_bound(save, {**before, **done})
            raise
        if len(failed) > len(wanted) * MISSING_SETS:
            await io_bound(save, {**before, **done})
            raise SourceError("tcgtracking", f"{len(failed)} of {len(wanted)} sets have no readable products")
        count = sum(len(v["rows"]) for v in done.values())
        had = sum(len(v.get("rows") or ()) for v in before.values())
        if had and count < had * (1 - MAX_SHRINK):
            raise SourceError("tcgtracking", f"only {count} products, there were {had}")
        await io_bound(save, done)
        await self.client.succeeded("tcgtracking")
        return {"sets": len(done), "asked": len(waiting), "failed": failed, "products": count,
                "with_cardmarket": sum(1 for v in done.values() for r in v["rows"] if r[1])}

    async def _set(self, key: str) -> Optional[List[List[Any]]]:
        response = await self.client.get(f"{TCGTRACKING}v1/{YUGIOH}/sets/{key}/cards", missing_ok=True)
        if response.status == 404:
            return None
        try:
            return await io_bound(lambda: card_rows(json.loads(response.body)))
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    def jobs(self) -> List[Job]:
        return [Job("links_tcgtracking", "Cardmarket numbers from CardTrader", "tcgtracking", timedelta(days=7),
                    self.refresh)]


def summary(document: Optional[Mapping[str, Any]]) -> Tuple[int, int]:
    rows = [r for v in ((document or {}).get("sets") or {}).values() for r in v.get("rows") or ()]
    return len(rows), sum(1 for r in rows if r[1])
