"""Settings section: data sources, automatic updates, pricing and mappings."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from nicegui import run, ui
from src.ui.components.page_timer import page_timer

from src.core.config import config_manager
from src.services.cardmarket.catalog import METRIC_LABELS, PRICE_METRICS
from src.services.data_services import cardmarket_pricing, update_manager
from src.services.data_update_manager import UpdateBusyError
from src.services.valuation_service import parse_fallback_price
from src.services.multisource.state import (
    SOURCE_CM_CATALOG,
    SOURCE_CM_PRICE_GUIDE,
    SOURCE_VALUATION,
    SOURCE_YAML_YUGI,
    SOURCE_YGOPRODECK,
)
from src.services.ygo_api import ygo_service

logger = logging.getLogger(__name__)

LANGUAGES = ["en", "de", "fr", "it", "pt"]
STATUS_COLORS = {"ok": "positive", "warning": "warning", "error": "negative", "running": "info", "never": "grey"}


def _fmt_time(value: Optional[str]) -> str:
    if not value:
        return "never"
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def _num(value: Any) -> str:
    return f"{value:,}" if isinstance(value, int) else ("–" if value is None else str(value))


def _source_rows(status: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    sources = status["sources"]
    reports = status.get("merge_reports") or {}
    ygo = sources.get(SOURCE_YGOPRODECK, {})
    yy = sources.get(SOURCE_YAML_YUGI, {})
    cat = sources.get(SOURCE_CM_CATALOG, {})
    guide = sources.get(SOURCE_CM_PRICE_GUIDE, {})
    val = sources.get(SOURCE_VALUATION, {})

    db_lines = []
    for lang in LANGUAGES:
        cards = ygo.get("stats", {}).get(f"cards_{lang}")
        if cards is not None:
            db_lines.append(f"{lang.upper()}: {cards:,} cards / {ygo['stats'].get(f'printings_{lang}', 0):,} printings")
    yy_lines = []
    for lang, rep in sorted(reports.items()):
        yy_lines.append(
            f"{lang.upper()}: +{rep.get('cards_added', 0):,} cards, +{rep.get('printings_added', 0):,} localized printings, "
            f"{rep.get('unresolved_identifiers', 0) + rep.get('identity_conflicts', 0):,} unresolved ids, "
            f"{rep.get('unresolved_printings', 0):,} unresolved printings"
        )
    cat_stats = cat.get("stats", {})
    mapping_lines = []
    if cat_stats.get("printing_slots_total"):
        total = cat_stats["printing_slots_total"]
        mapped = cat_stats.get("printing_slots_mapped", 0)
        mapping_lines = [
            f"Mapping coverage: {mapped:,} of {total:,} printings ({mapped / total * 100:.1f}%)",
            f"Mapped products: {cat_stats.get('products_mapped', 0):,} of {cat_stats.get('products_total', 0):,} · "
            f"expansions mapped {cat_stats.get('expansions_mapped', 0):,} "
            f"({cat_stats.get('expansions_name_confirmed', 0):,} confirmed by official name)",
            f"Manual mappings: {_num(cat_stats.get('manual_mappings', cat_stats.get('manual_overrides')))} · "
            f"blocked: {_num(cat_stats.get('manual_blocks', 0))}",
        ]
        for reason, count in list((cat_stats.get("unresolved_by_reason") or {}).items())[:8]:
            mapping_lines.append(f"Unresolved – {reason.replace('_', ' ')}: {count:,}")
        if cat_stats.get("mapping_built_at"):
            mapping_lines.append(f"Mapping built: {_fmt_time(cat_stats['mapping_built_at'])}")
    g_stats = guide.get("stats", {})
    price_lines = []
    if g_stats.get("price_entries"):
        price_lines = [
            f"Price guide created: {g_stats.get('price_guide_created_at') or '–'} · {g_stats['price_entries']:,} products",
            f"Pricing coverage: {_num(g_stats.get('printing_slots_priced'))} printings with a "
            f"{(g_stats.get('metric_label') or 'trend price').lower()} ({g_stats.get('pricing_coverage_pct', 0)}%)",
            f"Mapped but without price data: {_num(g_stats.get('mapped_without_price'))}",
        ]
        if g_stats.get("price_guide_stale"):
            price_lines.append("WARNING: price guide is stale – prices are marked as outdated")
    val_lines = []
    for name, detail in (val.get("stats", {}).get("collections_detail") or {}).items():
        line = (
            f"{name}: €{detail.get('total_value', 0):,.2f} known · {detail.get('coverage_pct', 0):.1f}% priced · "
            f"{detail.get('unpriced_qty', 0):,} unpriced"
        )
        if detail.get('fallback_enabled'):
            line += f" · +€{detail.get('fallback_value', 0):,.2f} fallback estimate"
        val_lines.append(line)
    return {
        SOURCE_YGOPRODECK: {**ygo, "lines": db_lines},
        SOURCE_YAML_YUGI: {**yy, "lines": [
            f"Source cards: {_num(yy.get('stats', {}).get('source_cards'))} · file from "
            f"{_fmt_time(yy.get('stats', {}).get('downloaded_at'))}",
            *yy_lines,
        ]},
        SOURCE_CM_CATALOG: {**cat, "lines": mapping_lines},
        SOURCE_CM_PRICE_GUIDE: {**guide, "lines": price_lines},
        SOURCE_VALUATION: {**val, "lines": val_lines},
    }


def data_sources_section() -> None:
    """Render the data sources / automatic update section of the settings page."""

    with ui.card().classes('w-full q-pa-lg q-mt-md'):
        ui.label('Data sources & automatic updates').classes('text-h6')
        ui.label(
            'YGOPRODeck provides card metadata and images, YAML Yugi adds genuine localized printings and missing '
            'localized cards, Cardmarket bulk files provide reference market prices. Updates run automatically; '
            'use the buttons for an immediate refresh.'
        ).classes('text-caption text-grey-5 q-mb-md')

        progress_row = ui.column().classes('w-full gap-1')
        with progress_row:
            progress_label = ui.label('').classes('text-sm text-grey-4')
            progress_bar = ui.linear_progress(0, show_value=False).classes('w-full')
        progress_row.set_visibility(False)

        @ui.refreshable
        def render_sources() -> None:
            status = update_manager.status()
            rows = _source_rows(status)
            with ui.grid(columns=1).classes('w-full gap-3 md:grid-cols-2'):
                for key, row in rows.items():
                    with ui.card().classes('w-full q-pa-md bg-white/[.02] border border-white/10'):
                        with ui.row().classes('w-full items-center justify-between no-wrap'):
                            ui.label(row.get('label', key)).classes('text-subtitle1 font-bold')
                            enabled = True
                            if key == SOURCE_YAML_YUGI:
                                enabled = bool(config_manager.get_value('source_yaml_yugi_enabled', True))
                            ui.badge(
                                (row.get('status') or 'never') if enabled else 'disabled',
                                color=STATUS_COLORS.get(row.get('status') or 'never', 'grey') if enabled else 'grey',
                            )
                        ui.label(
                            f"Last success: {_fmt_time(row.get('last_success'))} · "
                            f"last attempt: {_fmt_time(row.get('last_attempt'))}"
                            + (f" · {row['duration_seconds']}s" if row.get('duration_seconds') is not None else '')
                        ).classes('text-xs text-grey-5')
                        for line in row.get('lines') or []:
                            ui.label(line).classes('text-xs oy-text-body')
                        for err in row.get('errors') or []:
                            ui.label(f"Error: {err}").classes('text-xs text-red-300 break-all')
                        for warn in row.get('warnings') or []:
                            ui.label(f"Warning: {warn}").classes('text-xs text-amber-300 break-all')

        render_sources()

        def on_progress(value: float, message: str) -> None:
            progress_bar.set_value(value)
            progress_label.set_text(f"{int(value * 100)}% · {message}")

        own_job = {'running': False}

        async def run_update(title: str, factory) -> None:
            own_job['running'] = True
            progress_row.set_visibility(True)
            on_progress(0.0, title)
            await asyncio.sleep(0)
            try:
                result = await factory(on_progress)
                if result.get('ok', True):
                    ui.notify(f'{title}: done.', type='positive')
                else:
                    errors = result.get('errors') or result.get('error') or 'see data source status'
                    ui.notify(f'{title}: finished with problems ({errors}).', type='warning', timeout=10000)
            except UpdateBusyError as busy:
                ui.notify(str(busy), type='warning')
            except Exception as error:  # surfaced to the operator
                logger.exception('%s failed', title)
                ui.notify(f'{title} failed: {error}', type='negative', timeout=10000)
            finally:
                own_job['running'] = False
                progress_row.set_visibility(False)
                render_sources.refresh()
                render_reports.refresh()

        async def update_everything() -> None:
            async def job(progress):
                db = await update_manager.update_all_languages(progress, languages=update_manager.known_languages())
                prices = await update_manager.update_prices(progress)
                return {'ok': db.get('ok') and prices.get('ok'), 'errors': db.get('errors')}
            await run_update('Update all enabled sources', job)

        with ui.grid(columns=1).classes('w-full gap-3 sm:grid-cols-2 lg:grid-cols-4 q-mt-md'):
            ui.button('Update all sources', icon='sync', on_click=update_everything).props('color=secondary').classes('w-full')
            ui.button(
                'Update card databases',
                icon='cloud_sync',
                on_click=lambda: run_update(
                    'Card databases',
                    lambda p: update_manager.update_all_languages(p, languages=update_manager.known_languages()),
                ),
            ).classes('w-full')
            ui.button(
                'Update prices',
                icon='euro',
                on_click=lambda: run_update('Cardmarket prices', update_manager.update_prices),
            ).classes('w-full')
            ui.button(
                'Rebuild product mapping',
                icon='hub',
                on_click=lambda: run_update(
                    'Cardmarket mapping', lambda p: update_manager.update_prices(p, force_mapping=True)
                ),
            ).classes('w-full')

        # ---------------------------------------------------- settings
        ui.separator().classes('q-my-md')
        ui.label('Automatic updates & pricing').classes('text-subtitle1 font-bold')
        with ui.grid(columns=1).classes('w-full gap-3 md:grid-cols-3'):
            auto_enabled = ui.switch('Automatic background updates', value=bool(config_manager.get_value('auto_update_enabled', True)))
            yy_enabled = ui.switch('Use YAML Yugi localized data', value=bool(config_manager.get_value('source_yaml_yugi_enabled', True)))
            fallback = ui.switch(
                'Fall back to other price metrics if missing',
                value=bool(config_manager.get_value('pricing_metric_fallback', False)),
            )
            db_hours = ui.number('Card database interval (hours)', value=config_manager.get_value('auto_update_db_hours', 24), min=1, max=720).props('outlined')
            yy_hours = ui.number('YAML Yugi interval (hours)', value=config_manager.get_value('auto_update_yaml_yugi_hours', 24), min=1, max=720).props('outlined')
            price_hours = ui.number('Price interval (hours)', value=config_manager.get_value('auto_update_prices_hours', 24), min=1, max=720).props('outlined')
            metric = ui.select(
                {m: METRIC_LABELS[m] for m in PRICE_METRICS},
                label='Valuation metric (Cardmarket)',
                value=config_manager.get_value('pricing_metric', 'trend'),
            ).props('outlined')
            stale_days = ui.number('Prices are stale after (days)', value=config_manager.get_value('pricing_stale_days', 3), min=1, max=60).props('outlined')
            fallback_toggle = ui.switch(
                'Use fallback price for unpriced cards',
                value=bool(config_manager.get_value('use_unpriced_card_fallback', False)),
            )
            fallback_price = ui.number(
                'Fallback price per card (€)',
                value=config_manager.get_value('unpriced_card_fallback_price', 0.02),
                min=0, step=0.01, format='%.2f',
            ).props('outlined')
            fallback_price.bind_enabled_from(fallback_toggle, 'value')
            pricing_mode_select = ui.select(
                {'strict': 'Strict: verified products only',
                 'balanced': 'Balanced: verified and inferred (default)',
                 'estimated': 'Estimated: also the lowest of several possible products'},
                label='Values counted in totals',
                value=config_manager.get_value('pricing_mode', 'balanced'),
            ).props('outlined data-testid="pricing-mode"').tooltip(
                'Every value says how sure it is; the others are shown next to the total, never hidden in it.')
            policy = ui.select(
                {
                    'skip': 'Reprinted sets: leave unpriced (strict)',
                    'earliest': 'Reprinted sets: use the original expansion',
                },
                label='Cardmarket reprint expansions',
                value=config_manager.get_value('cardmarket_reprint_policy', 'skip'),
            ).props('outlined')

        async def save_settings() -> None:
            try:
                values = {
                    'auto_update_enabled': bool(auto_enabled.value),
                    'source_yaml_yugi_enabled': bool(yy_enabled.value),
                    'pricing_metric_fallback': bool(fallback.value),
                    'auto_update_db_hours': max(1, int(db_hours.value)),
                    'auto_update_yaml_yugi_hours': max(1, int(yy_hours.value)),
                    'auto_update_prices_hours': max(1, int(price_hours.value)),
                    'pricing_metric': metric.value if metric.value in PRICE_METRICS else 'trend',
                    'pricing_stale_days': max(1, int(stale_days.value)),
                    'cardmarket_reprint_policy': policy.value if policy.value in ('skip', 'earliest') else 'skip',
                    'pricing_mode': pricing_mode_select.value if pricing_mode_select.value in ('strict', 'balanced', 'estimated') else 'balanced',
                }
            except (TypeError, ValueError):
                ui.notify('Please enter valid numbers.', type='negative')
                return
            try:
                values['use_unpriced_card_fallback'] = bool(fallback_toggle.value)
                values['unpriced_card_fallback_price'] = parse_fallback_price(
                    fallback_price.value if fallback_price.value is not None else 'invalid'
                )
            except ValueError as error:
                ui.notify(f'Fallback price: {error}', type='negative')
                return
            policy_changed = values['cardmarket_reprint_policy'] != config_manager.get_value('cardmarket_reprint_policy', 'skip')
            await run.io_bound(config_manager.set_values, values)
            cardmarket_pricing.generation += 1  # metric/staleness affect every valuation
            ui.notify('Data source settings saved.', type='positive')
            if policy_changed:
                ui.notify('Reprint policy changed - rebuild the product mapping to apply it.', type='info')
            render_sources.refresh()

        ui.button('Save data source settings', icon='save', on_click=save_settings).props('color=secondary').classes('q-mt-md')

        # ------------------------------------- marketplace identity links (opt-in)
        tcgtracking_section()

        # ------------------------------------------- manual product mapping
        ui.separator().classes('q-my-md')
        ui.label('Manual Cardmarket product mapping').classes('text-subtitle1 font-bold')
        ui.label(
            'Pin the Cardmarket product (idProduct from the price guide or product URL) for a printing the automatic '
            'mapping could not resolve unambiguously. Applies to all languages of that set number and rarity.'
        ).classes('text-caption text-grey-5')
        with ui.row().classes('w-full gap-3 items-end'):
            card_ref = ui.input('Card ID / password / name').props('outlined dense').classes('w-56')
            set_code_in = ui.input('Set code (e.g. LD10-DE019)').props('outlined dense').classes('w-48')
            rarity_in = ui.input('Rarity (e.g. Ultra Rare)').props('outlined dense').classes('w-48')
            product_in = ui.number('Cardmarket product ID', format='%d').props('outlined dense').classes('w-48')

            async def resolve_card():
                lang = config_manager.get_language()
                ref = (card_ref.value or '').strip()
                await ygo_service.load_card_database(lang)
                card = None
                if ref.isdigit():
                    card = ygo_service.lookup_card_by_id_or_image(int(ref), lang) or ygo_service.lookup_by_passcode(ref, lang)
                if card is None and ref:
                    card = ygo_service.search_by_name(ref, lang) or ygo_service.lookup_by_normalized_name(ref, lang)
                return card

            async def apply_mapping(remove: bool = False) -> None:
                card = await resolve_card()
                if card is None:
                    ui.notify('Card not found.', type='negative')
                    return
                try:
                    pid = None if remove else int(product_in.value)
                    key = await run.io_bound(
                        cardmarket_pricing.set_override, card, (set_code_in.value or '').strip().upper(),
                        (rarity_in.value or '').strip(), pid,
                    )
                except (TypeError, ValueError) as error:
                    ui.notify(f'Invalid mapping: {error}', type='negative')
                    return
                ui.notify(f"{'Removed' if remove else 'Saved'} mapping for {card.name} ({key}).", type='positive')

            ui.button('Save mapping', icon='link', on_click=lambda: apply_mapping(False)).props('dense')
            ui.button('Remove', icon='link_off', on_click=lambda: apply_mapping(True)).props('dense flat')

        # -------------------------------------------- unresolved reports
        with ui.expansion('Unresolved and ambiguous entries', icon='report').classes('w-full q-mt-md'):
            @ui.refreshable
            def render_reports() -> None:
                status = update_manager.status()
                for lang, rep in sorted((status.get('merge_reports') or {}).items()):
                    samples = rep.get('samples') or {}
                    if not samples:
                        continue
                    ui.label(f"Card database {lang.upper()}").classes('text-sm font-bold q-mt-sm')
                    for category, items in samples.items():
                        with ui.expansion(f"{category.replace('_', ' ')} ({len(items)} shown)").classes('w-full'):
                            ui.label('\n'.join(items)).classes('text-xs whitespace-pre-wrap oy-text-body')
                samples = cardmarket_pricing.mapping.samples or {}
                if samples:
                    ui.label('Cardmarket mapping').classes('text-sm font-bold q-mt-sm')
                    for category, items in samples.items():
                        with ui.expansion(f"{category.replace('_', ' ')} ({len(items)} shown)").classes('w-full'):
                            ui.label('\n'.join(items)).classes('text-xs whitespace-pre-wrap oy-text-body')

            render_reports()

        # ---------------------------------------------------- backups
        ui.separator().classes('q-my-md')
        ui.label('Database backups').classes('text-subtitle1 font-bold')
        ui.label('A backup is created before every database replacement (newest three kept per language).').classes(
            'text-caption text-grey-5'
        )
        with ui.row().classes('items-end gap-3'):
            backup_lang = ui.select(LANGUAGES, value=config_manager.get_language(), label='Language').props('outlined dense').classes('w-32')

            async def restore_backup() -> None:
                lang = backup_lang.value
                backups = ygo_service.list_database_backups(lang)
                if not backups:
                    ui.notify(f'No backup available for {lang.upper()}.', type='warning')
                    return
                with ui.dialog() as dialog, ui.card():
                    ui.label(f'Restore {lang.upper()} database from {backups[0].rsplit("/", 1)[-1]}?')
                    ui.label('The current database is replaced; collections are not touched.').classes('text-caption')
                    with ui.row():
                        ui.button('Cancel', on_click=dialog.close).props('flat')

                        async def confirm():
                            dialog.close()
                            try:
                                count = await ygo_service.restore_database_backup(lang)
                                ui.notify(f'Restored {count:,} cards for {lang.upper()}.', type='positive')
                            except Exception as error:
                                ui.notify(f'Restore failed: {error}', type='negative')

                        ui.button('Restore', on_click=confirm).props('color=negative')
                dialog.open()

            ui.button('Restore latest backup', icon='restore', on_click=restore_backup).props('flat')

            async def restore_mappings() -> None:
                try:
                    count = await run.io_bound(cardmarket_pricing.restore_overrides)
                    ui.notify(f'Restored {count} manual Cardmarket mapping(s) from the latest backup.', type='positive')
                except (FileNotFoundError, ValueError) as error:
                    ui.notify(str(error), type='warning')

            ui.button('Restore previous manual mappings', icon='settings_backup_restore', on_click=restore_mappings).props('flat')

        def tick() -> None:
            job = update_manager.current_job
            if job is not None:
                progress_row.set_visibility(True)
                progress_bar.set_value(job.progress)
                progress_label.set_text(f"{int(job.progress * 100)}% · {job.message or job.name}")
            elif not own_job['running']:
                progress_row.set_visibility(False)
            render_sources.refresh()

        page_timer(10.0, tick)


TCGTRACKING_EXPLANATION = (
    "TCGTracking's open API tells which Cardmarket product belongs to which TCGplayer product (CardTrader's links). "
    "OpenYuGi uses it as one piece of evidence to tell versions of a card apart, for example the Super Rare and the "
    "Collector's Rare of the same number; it only counts where Cardmarket's own list agrees. With it, about 90 % of "
    "English and 94 % of German printings get a confirmed product; without it, about 81 % and 88 %. "
    "The operator has not published terms of use yet, so this stays off until you switch it on. When on, the app asks "
    "once a week, only for sets that changed, one request per second (the first time about 12 minutes). "
    "Switching it off stops the requests and the links are rebuilt without it; a file downloaded earlier stays on "
    "disk and is not used. Cardmarket prices, TCGplayer prices and links you confirmed yourself work either way."
)


def tcgtracking_section() -> None:
    """The switch for the opt-in TCGTracking source (``config.json`` → ``updates.sources.tcgtracking``)."""
    from src.services.async_utils import io_bound
    from src.services.sources import UpdateSettings

    ui.separator().classes('q-my-md')
    ui.label('Marketplace identity links (TCGTracking)').classes('text-subtitle1 font-bold')
    ui.label(TCGTRACKING_EXPLANATION).classes('text-sm text-grey-5').props('data-testid="tcgtracking-explanation"')
    current = bool(UpdateSettings().get()["sources"].get("tcgtracking"))

    async def changed(e) -> None:
        try:
            await io_bound(UpdateSettings().update, sources={"tcgtracking": bool(e.value)})
        except ValueError as exc:
            ui.notify(str(exc), type='negative')
            return
        ui.notify('TCGTracking switched on: the first weekly run starts with the next update round.' if e.value else
                  'TCGTracking switched off: no more requests; the links are rebuilt without it.', type='positive')

    ui.switch('Use TCGTracking to link printings to marketplace products (opt-in)', value=current,
              on_change=changed).props('data-testid="tcgtracking-switch"')
