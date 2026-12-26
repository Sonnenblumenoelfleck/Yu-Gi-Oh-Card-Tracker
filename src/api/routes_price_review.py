"""Fork additions to upstream's prices (docs/Prices.md): the pricing mode of the sums, how sure a printing's price is
(the card page), and the review of owned printings whose product is not verified.

``/api/v1/settings/pricing`` (admin, like every setting), ``/api/v1/prices/certainty`` (read),
``/api/v1/prices/review`` (read; deciding needs ``write``). Decisions are stated links of the price book
(``PriceBook.record_link``), audited and undone like those of ``PUT /api/v1/prices/links``."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field

from src.api import common
from src.api.common import ADMIN, _io_bound, bad_request, make_router
from src.api.routes_values import ITEM_HELP, resolve
from src.services import price_review, updates, value_rule
from src.services.market_values import GUIDE_FIGURES, CardRef

router = make_router("prices (fork)")
Certainty = Literal["verified", "manual", "inferred", "estimated", "unknown"]
Mode = Literal["strict", "balanced", "estimated"]


# ------------------------------------------------------------------ the pricing mode
class PricingSettings(BaseModel):
    mode: Mode = Field(..., description="strict: verified and recorded by hand; balanced: also inferred; estimated: also estimated")
    fallback_enabled: bool = Field(..., description="Count each copy without a price at fallback_price")
    fallback_price: float = Field(..., ge=0, description="EUR")
    counted: List[Certainty]


class PricingChange(BaseModel):
    model_config = {"extra": "forbid"}

    mode: Optional[Mode] = None
    fallback_enabled: Optional[bool] = None
    fallback_price: Optional[float] = Field(None, ge=0, le=1000)


def _settings(found: Dict[str, Any]) -> Dict[str, Any]:
    return {**found, "counted": list(value_rule.counted(found["mode"]))}


@router.get("/settings/pricing", response_model=PricingSettings, dependencies=ADMIN)
async def pricing_settings() -> Dict[str, Any]:
    """The server's pricing mode and price of a copy without one: what accounts without a choice of their own follow.
    The values do not change. Multi-user (fork): each account may choose its own (``/prices/rule``)."""
    return await _io_bound(lambda: _settings(value_rule.server_settings()))


@router.patch("/settings/pricing", response_model=PricingSettings, dependencies=ADMIN)
async def change_pricing(body: PricingChange) -> Dict[str, Any]:
    try:
        return await _io_bound(lambda: _settings(value_rule.change_server(body.mode, body.fallback_enabled, body.fallback_price)))
    except ValueError as error:
        raise bad_request(str(error)) from None


# ------------------------------------------------------------------ an account's own decisions (multi-user, fork)
class OwnRule(PricingSettings):
    own: List[Literal["mode", "fallback_enabled", "fallback_price"]] = Field(..., description="What this account chose itself; the rest follows the server")


class OwnPrice(BaseModel):
    key: str = Field(..., description="card/<card id>/<printing id> or sealed/<product id>")
    price: float = Field(..., description="EUR")
    currency: Literal["EUR"] = "EUR"
    at: str
    note: str = ""


class OwnPrices(BaseModel):
    prices: List[OwnPrice]


class OwnPriceChange(BaseModel):
    model_config = {"extra": "forbid"}
    price: float = Field(..., gt=0, le=1_000_000, description="EUR")
    note: str = Field("", max_length=200)


def _own_rule() -> Dict[str, Any]:
    from src.services.personal_prices import personal_prices

    return {**_settings(value_rule.settings()), "own": sorted(personal_prices.rule())}


@router.get("/prices/rule", response_model=OwnRule)
async def own_pricing_rule() -> Dict[str, Any]:
    """This account's pricing mode and price of a copy without one: its own choices, the server's for the rest. They
    decide this account's sums only."""
    return await _io_bound(_own_rule)


@router.patch("/prices/rule", response_model=OwnRule)
async def change_own_pricing_rule(body: PricingChange) -> Dict[str, Any]:
    try:
        await _io_bound(value_rule.change, body.mode, body.fallback_enabled, body.fallback_price)
    except ValueError as error:
        raise bad_request(str(error)) from None
    return await _io_bound(_own_rule)


@router.delete("/prices/rule", response_model=OwnRule)
async def follow_server_pricing_rule() -> Dict[str, Any]:
    """Follow the server's settings again."""
    await _io_bound(value_rule.follow_server)
    return await _io_bound(_own_rule)


def _own_prices() -> Dict[str, Any]:
    from src.services.personal_prices import personal_prices

    return {"prices": [{"key": key, **value} for key, value in sorted(personal_prices.prices().items())]}


@router.get("/prices/own", response_model=OwnPrices)
async def own_prices() -> Dict[str, Any]:
    """This account's own prices. They come before the market's value in this account's sums, and in nobody else's."""
    return await _io_bound(_own_prices)


@router.put("/prices/own/{key:path}", response_model=OwnPrice)
async def set_own_price(key: str, body: OwnPriceChange) -> Dict[str, Any]:
    from src.services.personal_prices import personal_prices

    try:
        entry = await _io_bound(personal_prices.set_price, key, body.price, body.note)
    except ValueError as error:
        raise bad_request(str(error)) from None
    return {"key": key, **entry}


@router.delete("/prices/own/{key:path}", status_code=204)
async def remove_own_price(key: str) -> None:
    from src.services.personal_prices import personal_prices

    if not await _io_bound(personal_prices.remove_price, key):
        raise HTTPException(404, "There is no own price for this")


# ------------------------------------------------------------------ how sure a price is
class GuideFigures(BaseModel):
    trend: Optional[float] = None
    low: Optional[float] = None
    avg: Optional[float] = None
    avg1: Optional[float] = None
    avg7: Optional[float] = None
    avg30: Optional[float] = None


class PriceCertainty(BaseModel):
    item: str
    certainty: Certainty
    counted: bool = Field(..., description="Whether the sums count it in the pricing mode")
    method: Optional[str] = Field(None, description="exact, cross reference, elimination, price order, recorded, unconfirmed")
    blocked: bool = Field(..., description="The owner marked the found product as wrong")
    other_language: bool = Field(..., description="The product is the printing with this number in other languages")
    stated_by: str = ""
    conflicts: List[int] = Field([], description="Products CardTrader names for this printing that Cardmarket's list contradicts")
    cardmarket: Dict[str, GuideFigures] = Field({}, description="Price guide of each possible product, EUR")
    cardmarket_date: Optional[str] = None
    tcgplayer_product: Optional[int] = None
    tcgplayer: Dict[str, Dict[str, Optional[float]]] = Field({}, description="Edition -> TCGplayer prices, USD")
    tcgplayer_date: Optional[str] = None
    rate: Optional[float] = Field(None, description="USD per EUR (ECB)")
    rate_date: Optional[str] = None


def _certainty(item: str, ref: CardRef) -> Dict[str, Any]:
    book = updates.price_book
    found = book.details(ref)
    return {
        "item": item, "certainty": found["certainty"], "counted": found["certainty"] in value_rule.counted(),
        "method": found["method"], "blocked": found["blocked"], "other_language": found["other_language"], "stated_by": found["stated_by"] or "",
        "conflicts": [int(p) for p in book.conflict(ref)],
        "cardmarket": {str(product): {k: v for k, v in figures.items() if k in GUIDE_FIGURES} for product, figures in found["cardmarket"].items()},
        "cardmarket_date": found["cardmarket_date"], "tcgplayer_product": found["tcgplayer_product"], "tcgplayer": found["tcgplayer"],
        "tcgplayer_date": found["tcgplayer_date"], "rate": found["rate"], "rate_date": found["rate_date"],
    }


@router.get("/prices/certainty", response_model=PriceCertainty)
async def price_certainty(item: str = Query(description=ITEM_HELP)) -> Dict[str, Any]:
    """How sure the price of a printing is, how its Cardmarket product was found, every figure of the price guide for each
    possible product, and TCGplayer's prices per edition."""
    found = await resolve(item)
    if not isinstance(found, CardRef):
        raise bad_request("Only printings of cards")
    return await _io_bound(_certainty, item, found)


# ------------------------------------------------------------------ the review
class Candidate(BaseModel):
    product: int
    value: Optional[float] = Field(None, description="EUR")


class ReviewRowOut(BaseModel):
    item: str
    card_id: int
    name: str
    set_code: str
    rarity: str
    variant_id: str
    image_id: Optional[int] = None
    copies: int
    certainty: Certainty
    method: Optional[str] = None
    value: Optional[float] = None
    high: Optional[float] = None
    candidates: List[Candidate]
    conflicts: List[int]
    collections: List[str]


class Review(BaseModel):
    collections: List[str]
    rows: List[ReviewRowOut]
    total: int
    at_stake: float = Field(..., description="EUR: the dearest possible value of the shown rows times their copies")


class Printing(BaseModel):
    model_config = {"extra": "forbid"}

    card_id: int = Field(..., gt=0)
    set_code: str = Field(..., min_length=1, max_length=40)
    rarity: str = Field(..., min_length=1, max_length=60)
    variant_id: str = Field(..., min_length=1, max_length=100)
    image_id: Optional[int] = None


class ConfirmAsk(Printing):
    product: int = Field(..., gt=0)
    note: str = Field("", max_length=300)


class ConfirmMany(BaseModel):
    model_config = {"extra": "forbid"}

    printings: List[Printing] = Field(..., min_length=1, max_length=500)


class Decided(BaseModel):
    done: int
    skipped: int = Field(0, description="Several products were possible: one has to be chosen by a person")


def _row_out(row: price_review.ReviewRow) -> Dict[str, Any]:
    return {"item": row.item, "card_id": row.card_id, "name": row.name, "set_code": row.set_code, "rarity": row.rarity, "variant_id": row.variant_id,
            "image_id": row.image_id, "copies": row.copies, "certainty": row.certainty, "method": row.method, "value": row.value, "high": row.high,
            "candidates": [{"product": p, "value": v} for p, v in row.candidates], "conflicts": list(row.conflict), "collections": row.collections}


def _review(kinds: List[str], collection: str, limit: int) -> Dict[str, Any]:
    found = price_review.load(updates.price_book, common.persistence, common.ygo_service, kinds, collection)
    rows = found["rows"]
    return {"collections": found["collections"], "rows": [_row_out(r) for r in rows[:limit]], "total": len(rows),
            "at_stake": round(sum(r.priority for r in rows[:limit]), 2)}


@router.get("/prices/review", response_model=Review)
async def review(kinds: List[Literal["inferred", "estimated", "unknown"]] = Query(["estimated", "inferred", "unknown"]),
                 collection: str = Query("", max_length=200), limit: int = Query(200, ge=1, le=2000)) -> Dict[str, Any]:
    """Owned printings whose product is not verified, the most valuable first, with the possible products and what
    CardTrader claims where Cardmarket's list contradicts it."""
    return await _io_bound(_review, list(kinds), collection, limit)


def _row(ask: Printing) -> price_review.ReviewRow:
    return price_review.row_for(updates.price_book, ask.card_id, ask.set_code, ask.rarity, ask.variant_id, ask.image_id)


@router.post("/prices/review/confirm", response_model=Decided)
async def confirm(body: ConfirmAsk) -> Dict[str, Any]:
    """This product is the printing: the shown one, another possible one, or the one CardTrader names."""
    def work() -> None:
        price_review.confirm(updates.price_book, _row(body), body.product, body.note)
    try:
        await _io_bound(work)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    return {"done": 1}


@router.post("/prices/review/block", response_model=Decided)
async def block(body: Printing) -> Dict[str, Any]:
    """The found product is wrong: no value until a product is stated."""
    await _io_bound(lambda: price_review.block(updates.price_book, _row(body)))
    return {"done": 1}


@router.post("/prices/review/take-back", response_model=Decided)
async def take_back(body: Printing) -> Dict[str, Any]:
    """Forget what was stated for the printing; the price book finds its product again."""
    return {"done": int(await _io_bound(lambda: price_review.take_back(updates.price_book, _row(body))))}


@router.post("/prices/review/confirm-many", response_model=Decided)
async def confirm_many(body: ConfirmMany) -> Dict[str, Any]:
    """Confirm the one product each printing already has; printings with several possible products are skipped. One
    history batch."""
    def work() -> int:
        return price_review.confirm_many(updates.price_book, [_row(p) for p in body.printings])
    done = await _io_bound(work)
    return {"done": done, "skipped": len(body.printings) - done}
