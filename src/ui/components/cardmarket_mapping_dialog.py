"""Database editor dialog: inspect and manually verify Cardmarket product mappings.

Shows, per printing, whether its Cardmarket product was resolved automatically
(structurally / confirmed by Cardmarket's official expansion name), verified
manually, blocked, or is still unresolved (with the reason). For unresolved
printings it lists every Cardmarket product of the card with expansion
information, current prices and a link to the product page so the user can
explicitly pick the correct one. Manual choices are persisted in
``data/prices/cardmarket_overrides.json`` and survive every update.
"""

from __future__ import annotations

import html
import logging
from typing import Any, Dict, List, Optional

from nicegui import run, ui

from src.core.persistence import persistence
from src.services.cardmarket.mapping import (
    VERIFIED_AUTO,
    VERIFIED_MANUAL,
    VERIFIED_NAME,
    card_identity,
    slot_key,
)

logger = logging.getLogger(__name__)

STATUS_TEXT = {
    VERIFIED_AUTO: ("Automatic (structural match)", "text-green-300"),
    VERIFIED_NAME: ("Automatic (confirmed by Cardmarket expansion name)", "text-green-300"),
    VERIFIED_MANUAL: ("Manually verified", "text-cyan-300"),
    "policy_unverified": ("Automatic (reprint policy, unverified)", "text-amber-300"),
    "ambiguous": ("Unresolved: ambiguous", "text-amber-300"),
    "unmapped": ("Unresolved", "text-red-300"),
    "blocked": ("Blocked manually (no product)", "text-red-300"),
}


def owned_printing_keys() -> Dict[str, int]:
    """Slot keys of all printings owned in any collection, with quantities."""
    from src.services.data_services import cardmarket_pricing

    owned: Dict[str, int] = {}
    for filename in persistence.list_collections():
        try:
            collection = persistence.load_collection(filename)
        except Exception:
            continue
        for c_card in collection.cards:
            identity = cardmarket_pricing.identity_for(c_card.card_id)
            for variant in c_card.variants:
                key = slot_key(identity, variant.set_code, variant.rarity)
                if key and variant.total_quantity > 0:
                    owned[key] = owned.get(key, 0) + variant.total_quantity
    return owned


def slot_status(mapping, key: Optional[str]) -> str:
    if not key:
        return "unmapped"
    hit = mapping.slots.get(key)
    if hit is not None:
        return hit.get("v") or VERIFIED_AUTO
    if key in mapping.blocked:
        return "blocked"
    if key in mapping.ambiguous:
        return "ambiguous"
    return "unmapped"


def open_mapping_dialog(rows: List[Any], on_changed=None) -> None:
    """``rows``: DbEditorRow-like objects with api_card, set_code, set_name, rarity, variant_id."""
    from src.services.data_services import cardmarket_pricing, update_manager
    from src.services.data_update_manager import UpdateBusyError

    state: Dict[str, Any] = {"query": "", "owned_only": True, "status": "unresolved", "selected": None, "owned": {}}

    dialog = ui.dialog().props('maximized')
    with dialog, ui.card().classes('w-full h-full bg-gray-900 p-4 flex flex-col'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label('Cardmarket product mapping').classes('text-h6 text-white')
            ui.button(icon='close', on_click=dialog.close).props('flat round')
        ui.label(
            'Automatic mappings are only created when they are structurally unambiguous. For unresolved printings, '
            'check the candidates (open them on Cardmarket) and explicitly select the correct product. Manual '
            'mappings are stored separately and are never overwritten by updates.'
        ).classes('text-xs text-gray-400')

        with ui.row().classes('w-full items-end gap-3 q-mt-sm'):
            search = ui.input('Search card / set code').props('dense outlined clearable debounce=300').classes('w-64')
            owned_only = ui.checkbox('Only printings in my collections', value=True)
            status_sel = ui.select(
                {'unresolved': 'Unresolved only', 'mapped': 'Mapped only', 'all': 'All'},
                value='unresolved', label='Status',
            ).props('dense outlined').classes('w-48')
            summary_label = ui.label('').classes('text-xs text-gray-400')

        with ui.row().classes('w-full flex-grow no-wrap gap-4 overflow-hidden q-mt-sm'):
            list_col = ui.scroll_area().classes('w-1/3 h-full border border-gray-700 rounded')
            detail_col = ui.scroll_area().classes('w-2/3 h-full border border-gray-700 rounded')

    def filtered_rows() -> List[Any]:
        mapping = cardmarket_pricing.mapping
        q = (state['query'] or '').strip().lower()
        result = []
        for row in rows:
            if row.set_code == 'NO SET':
                continue
            key = slot_key(cardmarket_pricing.identity_for(row.api_card.id, row.api_card), row.set_code, row.rarity)
            if state['owned_only'] and key not in state['owned']:
                continue
            status = slot_status(mapping, key)
            mapped = status in (VERIFIED_AUTO, VERIFIED_NAME, VERIFIED_MANUAL, 'policy_unverified')
            if state['status'] == 'unresolved' and mapped:
                continue
            if state['status'] == 'mapped' and not mapped:
                continue
            if q and q not in row.api_card.name.lower() and q not in (row.api_card.name_en or '').lower() and q not in row.set_code.lower():
                continue
            result.append((row, key, status))
        result.sort(key=lambda t: (-state['owned'].get(t[1], 0), t[0].api_card.name, t[0].set_code))
        return result[:500]

    @ui.refreshable
    def render_list() -> None:
        items = filtered_rows()
        summary_label.set_text(f"{len(items)} printing(s) shown" + (' (first 500)' if len(items) == 500 else ''))
        for row, key, status in items:
            text, color = STATUS_TEXT.get(status, (status, 'text-gray-300'))
            owned = state['owned'].get(key, 0)
            with ui.card().classes('w-full p-2 cursor-pointer hover:bg-white/5').on(
                'click', lambda r=row: select(r)
            ):
                ui.label(f"{row.api_card.name}").classes('text-sm text-white')
                ui.label(f"{row.set_code} · {row.rarity}" + (f" · owned {owned}" if owned else '')).classes('text-xs text-gray-400')
                ui.label(text).classes(f'text-xs {color}')

    async def select(row) -> None:
        state['selected'] = row
        state['info'] = None
        render_detail.refresh()
        state['info'] = await run.io_bound(cardmarket_pricing.candidates, row.api_card, row.set_code, row.rarity)
        render_detail.refresh()

    @ui.refreshable
    def render_detail() -> None:
        row = state['selected']
        if row is None:
            ui.label('Select a printing on the left.').classes('text-gray-400 p-4')
            return
        info = state.get('info')
        if info is None:
            ui.spinner('dots').classes('m-4')
            return
        mapping = cardmarket_pricing.mapping
        status = slot_status(mapping, info['slot'])
        text, color = STATUS_TEXT.get(status, (status, 'text-gray-300'))
        ui.label(f"{row.api_card.name} — {row.set_code} ({row.rarity}) · {row.set_name}").classes('text-subtitle1 text-white p-2')
        ui.label(text).classes(f'text-sm {color} px-2')
        if info.get('reason'):
            ui.label(f"Reason: {info['reason'].replace('_', ' ')}").classes('text-xs text-gray-400 px-2')
        current = info.get('current')
        if current:
            quote = cardmarket_pricing.quote(row.api_card.id, row.set_code, row.rarity, card=row.api_card)
            price = f"€{quote.price:,.2f} ({quote.metric})" if quote.has_price else 'no price data'
            ui.label(
                f"Product {current['p']} · expansion {current.get('e') or '?'} · strategy {current.get('m')} · "
                f"verified {current.get('at') or '?'} · {price}"
            ).classes('text-xs text-gray-300 px-2')

        async def apply(product_id: Optional[int], block: bool = False) -> None:
            try:
                await run.io_bound(
                    lambda: cardmarket_pricing.set_override(
                        row.api_card, row.set_code, row.rarity, product_id, block=block, variant_id=row.variant_id
                    )
                )
            except ValueError as error:
                ui.notify(str(error), type='negative')
                return
            ui.notify('Mapping saved.' if product_id else ('Automatic mapping blocked.' if block else 'Manual mapping removed.'), type='positive')
            render_list.refresh()
            await select(row)
            if on_changed:
                await on_changed()

        async def refresh_price() -> None:
            try:
                await update_manager.update_prices()
                ui.notify('Prices refreshed.', type='positive')
            except UpdateBusyError as busy:
                ui.notify(str(busy), type='warning')
            await select(row)

        with ui.row().classes('gap-2 p-2'):
            if current and current.get('m') == 'manual' or info.get('blocked'):
                ui.button('Remove manual mapping', icon='undo', on_click=lambda: apply(None)).props('flat dense')
            if current and current.get('m') != 'manual':
                ui.button('Mark automatic mapping as wrong', icon='block', on_click=lambda: apply(None, block=True)).props('flat dense color=negative')
            ui.button('Refresh prices', icon='sync', on_click=refresh_price).props('flat dense')
            ui.link('Search on Cardmarket', info['search_url'], new_tab=True).classes('text-xs self-center')

        ui.label('Candidate products (all Cardmarket products of this card)').classes('text-sm text-white px-2 q-mt-md')
        if not info['candidates']:
            ui.label('No products with this card name in the Cardmarket catalog (download prices first).').classes('text-xs text-gray-400 px-2')
        for cand in info['candidates']:
            is_current = current and int(current['p']) == cand['product_id']
            prices = cand['prices']
            price_text = ' · '.join(
                f"{k} €{v:,.2f}" for k, v in prices.items() if v is not None and k in ('trend', 'low', 'avg30')
            ) or 'no price data'
            with ui.card().classes('w-full p-2 ' + ('border border-cyan-400' if is_current else 'bg-white/[.02]')):
                with ui.row().classes('w-full items-center justify-between no-wrap'):
                    with ui.column().classes('gap-0'):
                        ui.label(f"#{cand['product_id']} · {cand['name']}").classes('text-sm text-white')
                        ui.html(
                            f"<span class='text-xs text-gray-400'>Expansion {cand['expansion_id']} → "
                            f"{html.escape(cand['expansion_set'] or 'no matching set')} "
                            f"({html.escape(cand['expansion_status'])}) · added {html.escape(cand['date_added'][:10])}</span>"
                        )
                        ui.label(price_text).classes('text-xs text-gray-300')
                    with ui.row().classes('gap-1 no-wrap'):
                        ui.link('Open', cand['url'], new_tab=True).classes('text-xs')
                        if not is_current:
                            ui.button('Use this product', on_click=lambda c=cand: apply(c['product_id'])).props('dense size=sm color=secondary')

    async def reload_owned() -> None:
        state['owned'] = await run.io_bound(owned_printing_keys)
        render_list.refresh()

    def on_filter_change() -> None:
        state['query'] = search.value or ''
        state['owned_only'] = bool(owned_only.value)
        state['status'] = status_sel.value
        render_list.refresh()

    search.on_value_change(lambda _e: on_filter_change())
    owned_only.on_value_change(lambda _e: on_filter_change())
    status_sel.on_value_change(lambda _e: on_filter_change())

    with list_col:
        render_list()
    with detail_col:
        render_detail()
    dialog.open()
    ui.timer(0.05, reload_owned, once=True)
    dialog.on('hide', lambda _e: cardmarket_pricing.release_catalog())
    _ = card_identity  # imported for API consumers
