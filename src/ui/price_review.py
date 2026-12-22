"""Price review page: owned printings whose value is not verified, the most valuable first."""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from nicegui import ui

from src.services import price_review
from src.services.async_utils import io_bound
from src.ui.components import printing_prices
from src.ui.theme import page_header

logger = logging.getLogger(__name__)
PAGE = 50


def _load(kinds: List[str], collection: str) -> Dict[str, Any]:
    from src.core.persistence import persistence
    from src.services.data_services import valuation_service
    from src.services.ygo_api import ygo_service

    book = valuation_service.book()
    if book is None:
        return {"ready": False, "rows": [], "collections": persistence.list_collections()}
    names = persistence.list_collections()
    chosen = [n for n in names if not collection or n == collection]
    loaded = []
    for name in chosen:
        try:
            loaded.append((name, persistence.load_collection(name)))
        except Exception as exc:  # one unreadable collection must not hide the others
            logger.warning("Price review skips %s: %s", name, exc)

    def name_of(card_id: int):
        card = ygo_service.get_card(card_id)
        return card.name if card else None

    return {"ready": True, "rows": price_review.review_rows(book, loaded, kinds, name_of), "collections": names}


def price_review_page() -> None:
    page_header("Price Review", "Owned printings whose price is not verified: confirm the product, choose another, "
                                "or mark it wrong. The most valuable come first.")
    state: Dict[str, Any] = {"kinds": ["estimated", "inferred", "unknown"], "collection": "", "page": 0, "rows": [],
                             "selected": set(), "collections": [], "query": ""}

    with ui.row().classes("w-full items-end gap-3 flex-wrap"):
        ui.select({"estimated": "Estimate (several products possible)", "inferred": "Inferred", "unknown": "No price"},
                  multiple=True, value=state["kinds"], label="Show",
                  on_change=lambda e: (state.update(kinds=list(e.value or [])), reload())
                  ).props("dark outlined dense use-chips").classes("min-w-[320px]").props('data-testid="review-kinds"')
        collection_select = ui.select({"": "All collections"}, value="", label="Collection",
                                      on_change=lambda e: (state.update(collection=e.value or ""), reload())
                                      ).props("dark outlined dense").classes("min-w-[200px]")
        ui.input("Search card or set code", on_change=lambda e: (state.update(query=(e.value or "").lower(), page=0),
                                                                 render.refresh())
                 ).props("dark outlined dense clearable debounce=300").classes("min-w-[220px]")
        ui.button("Confirm selected", icon="done_all", on_click=lambda: ask_confirm_many()).props(
            'outline data-testid="review-confirm-selected"')
    summary = ui.label("").classes("text-sm oy-text-soft").props('data-testid="review-summary"')

    def visible() -> List[price_review.ReviewRow]:
        q = state["query"]
        return [r for r in state["rows"] if not q or q in r.name.lower() or q in r.set_code.lower()]

    async def reload() -> None:
        summary.text = "Loading…"
        data = await io_bound(_load, state["kinds"], state["collection"])
        state.update(rows=data["rows"], page=0, selected=set(), collections=data["collections"])
        collection_select.options = {"": "All collections", **{n: n for n in data["collections"]}}
        collection_select.update()
        if not data["ready"]:
            summary.text = "No prices yet: they appear after the first automatic price update."
        else:
            copies = sum(r.copies for r in data["rows"])
            summary.text = f"{len(data['rows']):,} printings ({copies:,} copies) to review"
        render.refresh()

    async def act(func, *args) -> None:
        from src.services.data_services import valuation_service

        book = valuation_service.book()
        if book is None:
            return
        try:
            await io_bound(func, book, *args)
        except LookupError as exc:
            ui.notify(str(exc), type="warning")
            return
        ui.notify("Saved. It is in the history and can be undone there.", type="positive")
        await reload()

    async def ask_confirm_many() -> None:
        rows = [r for r in state["rows"] if r.item in state["selected"]]
        single = [r for r in rows if len(r.candidates) == 1]
        if not rows:
            ui.notify("Select printings first", type="info")
            return
        with ui.dialog() as dialog, ui.card():
            ui.label(f"Confirm the product of {len(single)} printings?").classes("font-semibold")
            if len(single) < len(rows):
                ui.label(f"{len(rows) - len(single)} selected printings have several possible products and are "
                         "skipped: choose their product one by one.").classes("text-sm oy-text-soft")
            with ui.row():
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Confirm", on_click=lambda: (dialog.close(), _run_many(single))).props(
                    'color=primary data-testid="review-confirm-many-ok"')
        dialog.open()

    def _run_many(rows) -> None:
        async def go() -> None:
            await act(price_review.confirm_many, rows)
        ui.timer(0.01, go, once=True)

    @ui.refreshable
    def render() -> None:
        rows = visible()
        start = state["page"] * PAGE
        for row in rows[start:start + PAGE]:
            with ui.card().classes("oy-single-card-panel w-full p-3").props(f'data-testid="review-row-{row.set_code}-{row.rarity}"'):
                with ui.row().classes("w-full items-center gap-3"):
                    ui.checkbox(value=row.item in state["selected"],
                                on_change=lambda e, r=row: state["selected"].add(r.item) if e.value else state["selected"].discard(r.item))
                    ui.label(row.name).classes("font-semibold")
                    ui.label(f"{row.set_code} · {row.rarity}").classes("oy-mono oy-text-gold text-sm")
                    ui.label(f"{row.copies}×").classes("text-sm")
                    printing_prices.status_chip(row.certainty)
                    if row.value is not None:
                        ui.label(f"€{row.value:,.2f}" + (f" (up to €{row.high:,.2f})" if row.high and row.high > row.value * 1.01 else "")
                                 ).classes("text-sm oy-text-green")
                    ui.label(", ".join(row.collections)).classes("text-xs oy-text-faint ml-auto")
                if row.method:
                    ui.label(printing_prices.METHODS.get(row.method, row.method)).classes("text-xs oy-text-soft")
                with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                    for product, value in row.candidates:
                        label = f"Product {product}: " + (f"€{value:,.2f}" if value is not None else "no price")
                        ui.button(label, on_click=lambda _, r=row, p=product: act(price_review.confirm, r, p)).props(
                            f'outline dense size=sm data-testid="review-choose-{product}"')
                    for product in row.conflict:
                        ui.button(f"CardTrader says {product}", on_click=lambda _, r=row, p=product: act(price_review.confirm, r, p)
                                  ).props("outline dense size=sm color=warning").tooltip(
                            "CardTrader links this printing to a product that Cardmarket's list does not show for "
                            "this card in this set. Choose it only if you checked it.")
                    if row.candidates:
                        ui.button("Mark wrong", icon="block", on_click=lambda _, r=row: act(price_review.block, r)).props(
                            'flat dense size=sm color=negative data-testid="review-block"')
                    ui.link("Find on Cardmarket", printing_prices.cardmarket_search(row.name), new_tab=True).classes("text-xs")
        pages = max(1, (len(rows) + PAGE - 1) // PAGE)
        if pages > 1:
            with ui.row().classes("items-center gap-2"):
                ui.button(icon="chevron_left", on_click=lambda: (state.update(page=max(0, state["page"] - 1)), render.refresh())).props("flat dense")
                ui.label(f"Page {state['page'] + 1} of {pages}")
                ui.button(icon="chevron_right", on_click=lambda: (state.update(page=min(pages - 1, state["page"] + 1)), render.refresh())).props("flat dense")

    render()
    ui.timer(0.05, reload, once=True)
