"""Prices of one printing, as the card screens show them.

Everything comes from the price book (``market_values.PriceBook``) and is loaded off the event loop. A value always
says how sure it is and why; there are no placeholders: a price that is not known is shown as not known. Prices of
the whole card (YGOPRODeck: the cheapest printing) are kept apart and say so.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus

from nicegui import ui

from src.services.async_utils import io_bound

logger = logging.getLogger(__name__)

CERTAINTY_STYLE = {
    "verified": ("Verified", "positive", "The European price of a product that is certainly this printing"),
    "manual": ("Recorded by hand", "teal", "A price you recorded"),
    "inferred": ("Inferred", "warning", "The product was concluded, not stated: see how below"),
    "estimated": ("Estimate", "orange", "Several products are possible, or the price is converted from dollars"),
    "unknown": ("No price", "grey", "No market price is known for this printing"),
}
METHODS = {
    "exact": "Cardmarket lists exactly one product of this card in this set.",
    "cross reference": "CardTrader links this printing's TCGplayer product to the Cardmarket product, and Cardmarket "
                       "lists that product for this card and set.",
    "elimination": "The other versions of this card in the set are known; this is the one that is left.",
    "price order": "Concluded from the order of the prices of the versions (about 1 in 80 such links is wrong).",
    "recorded": "The product was stated by hand.",
    "unconfirmed": "Several Cardmarket products are possible. The lowest counts until one is confirmed.",
}
FIGURES = (("trend", "Trend", "Cardmarket's trend of recent sales"), ("low", "Lowest offer", "The cheapest listing now"),
           ("avg", "Average sale", "Average price of all sales"), ("avg1", "1-day average", "Sales of the last day"),
           ("avg7", "7-day average", "Sales of the last 7 days"), ("avg30", "30-day average", "Sales of the last 30 days"))
GUIDE_NOTE = ("Cardmarket's price guide is per product: it does not tell languages, conditions or editions apart. "
              "No adjustment is made for them.")


def _book() -> Optional[Any]:
    """The price book if it can give values (links and a Cardmarket day are there), else None."""
    from src.services import updates

    book = updates.price_book
    try:
        return book if book.ready() else None
    except Exception:
        logger.debug("Price book not available", exc_info=True)
        return None


@dataclass(frozen=True)
class ListQuote:
    """A value for lists: euro or None, how sure, and the lowest offer when there is no value."""

    price: Optional[float]
    certainty: str
    offer: Optional[float] = None


def quote_of(value: Any) -> ListQuote:
    from src.services.market_values import certainty

    return ListQuote(value.price.value, certainty(value), value.price.lowest_offer)


def _details(card_id: int, set_code: str, rarity: str, variant_id: Optional[str], image_id: Optional[int]) -> Optional[Dict[str, Any]]:
    from src.services.market_values import CardRef

    book = _book()
    if book is None:
        return None
    return book.details(CardRef(int(card_id), set_code, rarity, image_id, variant_id or ""))


async def load_details(card_id: int, set_code: str, rarity: str, variant_id: Optional[str] = None,
                       image_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """None when the price book has no values yet (first start, automatic updates off)."""
    try:
        return await io_bound(_details, card_id, set_code, rarity, variant_id, image_id)
    except Exception:
        logger.warning("Could not load the prices of %s %s", set_code, rarity, exc_info=True)
        return None


def _quotes(card_id: int, printings: List[Tuple[str, str, Optional[str], Optional[int]]]) -> List[Any]:
    from src.services.market_values import CardRef

    book = _book()
    if book is None:
        return [None] * len(printings)
    return [quote_of(v) for v in book.values([CardRef(int(card_id), c, r, i, v or "") for c, r, v, i in printings])]


async def load_quotes(card_id: int, printings: List[Tuple[str, str, Optional[str], Optional[int]]]) -> List[Any]:
    try:
        return await io_bound(_quotes, card_id, printings)
    except Exception:
        logger.warning("Could not load the prices of card %s", card_id, exc_info=True)
        return [None] * len(printings)


def status_chip(kind: Optional[str], *, dense: bool = True) -> None:
    label, color, tip = CERTAINTY_STYLE.get(kind or "unknown", CERTAINTY_STYLE["unknown"])
    chip = ui.chip(label, color=color).props(f'{"dense " if dense else ""}text-color=white').classes('text-xs')
    chip.tooltip(tip)
    chip.props(f'data-testid="price-status-{kind or "unknown"}"')


def _euro(value: Optional[float]) -> str:
    return f"€{value:,.2f}" if value is not None else "–"


def _dollar(value: Optional[float]) -> str:
    return f"${value:,.2f}" if value is not None else "–"


def _age(day: Optional[str]) -> str:
    if not day:
        return ""
    try:
        days = (date.today() - date.fromisoformat(day[:10])).days
    except ValueError:
        return day
    return f"{day[:10]} (today)" if days <= 0 else f"{day[:10]} ({days} day{'s' if days != 1 else ''} old)"


def cardmarket_search(card_name: str) -> str:
    return f"https://www.cardmarket.com/en/YuGiOh/Products/Search?searchString={quote_plus(card_name)}"


def render_prices(details: Optional[Dict[str, Any]], *, card: Any, set_code: str, rarity: str, language: str,
                  legacy_text: Optional[str] = None, on_choose_product: Optional[Callable[[], None]] = None) -> None:
    """The price panel of one printing. ``details`` from :func:`load_details`; None: no price book yet."""
    with ui.row().classes('w-full items-center gap-2 mb-2').props('data-testid="printing-identity"'):
        ui.label(f"{set_code} · {rarity} · {language}").classes('oy-mono oy-text-gold font-semibold')
        if details is not None:
            status_chip(details["certainty"], dense=False)
            if details.get("blocked"):
                ui.chip('Product marked wrong', color='negative').props('dense text-color=white').classes('text-xs')
    if details is None:
        ui.label(legacy_text or 'Prices are not collected yet. They appear after the first automatic price update '
                 '(Settings → Automatic updates).').classes('oy-text-faint text-sm').props('data-testid="price-none"')
        _card_level(card)
        return
    value = details["value"]
    price = value.price
    with ui.element('div').classes('grid grid-cols-1 lg:grid-cols-2 gap-3 w-full'):
        with ui.element('div').classes('oy-single-card-panel p-4').props('data-testid="price-cardmarket"'):
            ui.label('Cardmarket (EUR)').classes('oy-seclabel mb-1')
            if price.value is not None:
                ui.label(_euro(price.value)).classes('text-2xl font-bold oy-text-green').props('data-testid="price-value"')
                if price.low is not None and price.high is not None and price.high > price.low * 1.01:
                    ui.label(f"Possible range {_euro(price.low)} – {_euro(price.high)}").classes('text-xs oy-text-soft')
            else:
                text = f"No sales; lowest offer {_euro(price.lowest_offer)}" if price.lowest_offer else "No price known"
                ui.label(text).classes('text-lg oy-text-faint').props('data-testid="price-value"')
            if value.price_date:
                ui.label(f"Price of {_age(value.price_date)}").classes('text-xs oy-text-soft')
            method = details.get("method")
            if method:
                ui.label(METHODS.get(method, method)).classes('text-xs oy-text-soft mt-1').props('data-testid="price-method"')
            if details.get("other_language"):
                ui.label("Same product as the printing with this number in other languages (Cardmarket has one "
                         "product for all languages).").classes('text-xs oy-text-soft')
            products = details.get("cardmarket_products") or []
            figures = details.get("cardmarket") or {}
            for product in products:
                with ui.row().classes('w-full items-center gap-2 mt-2'):
                    ui.label(f"Product {product}").classes('oy-mono text-xs').props('data-testid="price-product"')
                    ui.link('Find on Cardmarket', cardmarket_search(card.name), new_tab=True).classes('text-xs')
                row = figures.get(product) or {}
                if row:
                    with ui.grid(columns=3).classes('w-full gap-x-3 gap-y-1 text-xs mt-1'):
                        for key, label, tip in FIGURES:
                            if row.get(key) is not None:
                                ui.label(f"{label}: {_euro(row[key])}").tooltip(tip)
            if figures:
                ui.label(f"Price guide of {details.get('cardmarket_date')}. {GUIDE_NOTE}").classes('text-xs oy-text-faint mt-2')
            if on_choose_product is not None:
                ui.button('Choose the product…', icon='link', on_click=on_choose_product).props('flat dense size=sm').classes('mt-2')
        with ui.element('div').classes('oy-single-card-panel p-4').props('data-testid="price-tcgplayer"'):
            ui.label('TCGplayer (USD)').classes('oy-seclabel mb-1')
            tcg = details.get("tcgplayer") or {}
            if tcg:
                for edition, row in tcg.items():
                    parts = [f"market {_dollar(row.get('market'))}"] + ([f"low {_dollar(row['low'])}"] if row.get("low") else [])
                    ui.label(f"{edition}: " + ", ".join(parts)).classes('text-sm')
                ui.label(f"Prices of {_age(details.get('tcgplayer_date'))}, product {details.get('tcgplayer_product')}"
                         ).classes('text-xs oy-text-soft')
                if (language or "EN").upper() != "EN":
                    ui.label("TCGplayer sells English printings: this is the price of the English printing with the "
                             "same number, not of this language.").classes('text-xs oy-text-faint')
                rate = details.get("rate")
                market = next((r.get("market") for r in tcg.values() if r.get("market")), None)
                if rate and market:
                    ui.label(f"≈ {_euro(market / rate)} at 1 EUR = {rate:.4f} USD (ECB, {details.get('rate_date')}); "
                             "only for comparison, never added to euro values.").classes('text-xs oy-text-faint')
            else:
                ui.label('No TCGplayer price for this printing').classes('text-sm oy-text-faint')
    _card_level(card)


def _card_level(card: Any) -> None:
    prices = card.card_prices[0] if getattr(card, "card_prices", None) else None
    if prices is None:
        return
    parts = []
    for label, field, sign in (("Cardmarket", "cardmarket_price", "€"), ("TCGplayer", "tcgplayer_price", "$"),
                               ("CoolStuffInc", "coolstuffinc_price", "$")):
        raw = getattr(prices, field, None)
        try:
            number = float(raw) if raw not in (None, "") else 0.0
        except (TypeError, ValueError):
            number = 0.0
        if number > 0:
            parts.append(f"{label} {sign}{number:,.2f}")
    if parts:
        with ui.expansion('Card-level prices (not this printing)').classes('w-full text-xs mt-2').props(
                'dense data-testid="price-card-level"'):
            ui.label("YGOPRODeck's prices of the whole card, usually its cheapest printing: " + ", ".join(parts)
                     ).classes('text-xs oy-text-faint')


def set_price_text(raw: Any) -> Optional[str]:
    """YGOPRODeck's set price, or None when it is missing or 0 (0 means unknown there, not free)."""
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    return f"${number:,.2f}" if number > 0 else None


def printing_rows(card: Any) -> List[Tuple[str, str, Optional[str], Optional[int], str]]:
    rows = []
    for s in card.card_sets or []:
        image = s.image_id if s.image_id is not None else (card.card_images[0].id if card.card_images else None)
        rows.append((s.set_code, s.set_rarity, s.variant_id, image, s.set_name))
    return rows


def describe(quote: Any) -> Tuple[str, str]:
    """Price text and certainty for the list of printings."""
    if quote is None:
        return "–", "unknown"
    if quote.price is not None:
        return _euro(quote.price), quote.certainty or "unknown"
    if quote.offer:
        return f"offer {_euro(quote.offer)}", "unknown"
    return "–", "unknown"


def chosen(rows: Iterable[Tuple[str, str, Optional[str], Optional[int], str]], code: str, rarity: str) -> bool:
    return any(r[0] == code and r[1] == rarity for r in rows)
