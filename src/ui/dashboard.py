from nicegui import ui, run
from src.ui.components.page_timer import page_timer
from src.core.persistence import persistence
from src.services.ygo_api import ygo_service
from src.core.config import config_manager
from src.services.pricing_service import pricing_service
from src.services.data_services import cardmarket_pricing, valuation_history, valuation_service
from src.services.cardmarket.catalog import METRIC_LABELS
from src.services.purchases_service import purchases_service
from datetime import datetime
from src.ui.theme import CHART_COLORS, METRIC_VALUE_CLASSES, page_header
import logging
import math

logger = logging.getLogger(__name__)


def pricing_generation():
    """Changes whenever price data, mappings or valuation settings change (live refresh)."""
    from src.core.config import config_manager as _cfg
    return (
        getattr(cardmarket_pricing, 'generation', 0),
        getattr(pricing_service, 'generation', 0),
        _cfg.get_value('pricing_metric', 'trend'),
        valuation_service.fallback(),
    )

async def load_dashboard_data(filename=None):
    """
    Loads the necessary data for the dashboard:
    1. Card Database (for total unique counts)
    2. Selected Collection (for user stats)

    Returns: (stats, all_collections, current_selection)
    """
    try:
        # 1. Load Database Size
        lang = config_manager.get_language()
        total_db_unique, total_db_variants = await ygo_service.get_database_counts(lang)

        # 2. Determine Collection to load
        files = persistence.list_collections()
        ui_state = persistence.load_ui_state()

        selected_file = filename
        if not selected_file:
             selected_file = ui_state.get('collection_selected_file')

        # Fallback if no selection or selection not found
        if not selected_file and files:
            selected_file = files[0]
        elif selected_file and selected_file not in files and files:
             selected_file = files[0]
        elif not files:
             selected_file = None

        collection = None
        if selected_file:
            try:
                collection = await run.io_bound(persistence.load_collection, selected_file)
            except Exception as e:
                logger.error(f"Failed to load collection {selected_file}: {e}")

        # 3. Calculate Stats
        stats = {
            'unique_owned': 0,
            'unique_variants_owned': 0,
            'total_qty': 0,
            'total_value': 0.0,
            'completion_unique_pct': 0.0,
            'completion_variants_pct': 0.0,
            'total_db_unique': total_db_unique,
            'total_db_variants': total_db_variants,
            'rarity_dist': {},
            'condition_dist': {},
            'language_dist': {}
        }

        if collection:
            stats['unique_owned'] = len(collection.cards)
            stats['total_qty'] = collection.total_cards

            # Count unique variants owned
            unique_vars = sum(1 for card in collection.cards for var in card.variants if var.total_quantity > 0)

            # Value only exact-printing market prices; missing prices are
            # reported, never counted as a fake default value.
            valuation = await run.io_bound(valuation_service.value_collection, collection)
            stats['valuation'] = valuation.to_dict()
            stats['total_value'] = valuation.total_value

            stats['unique_variants_owned'] = unique_vars

            if total_db_unique > 0:
                stats['completion_unique_pct'] = (len(collection.cards) / total_db_unique) * 100

            if total_db_variants > 0:
                stats['completion_variants_pct'] = (unique_vars / total_db_variants) * 100

            # Distributions
            r_dist = {}
            c_dist = {}
            l_dist = {}

            for card in collection.cards:
                for var in card.variants:
                    # Rarity - weighted by quantity
                    qty = var.total_quantity
                    r = var.rarity
                    r_dist[r] = r_dist.get(r, 0) + qty

                    # Condition
                    for entry in var.entries:
                        c = entry.condition
                        c_dist[c] = c_dist.get(c, 0) + entry.quantity

                        l = entry.language
                        l_dist[l] = l_dist.get(l, 0) + entry.quantity

            stats['rarity_dist'] = r_dist
            stats['condition_dist'] = c_dist
            stats['language_dist'] = l_dist
            stats['collection_name'] = collection.name
        else:
            stats['collection_name'] = "No Collection Selected"

        try:
            stats['spend'] = await run.io_bound(purchases_service.spend_summary)
        except Exception as e:
            logger.error(f"Failed to load purchase summary: {e}")
            stats['spend'] = None

        return stats, files, selected_file

    except Exception as e:
        logger.error(f"Error loading dashboard data: {e}")
        return None, [], None

def metric_card(label, value, icon, color='accent', sub_text=None):
    with ui.card().classes('oy-metric-card flex-1 p-5 gap-2 min-w-[180px] transition-colors'):
        ui.label(label).classes('oy-label')
        ui.label(str(value)).classes(f"oy-stat {METRIC_VALUE_CLASSES.get(color, 'text-white')}")
        if sub_text:
            ui.label(sub_text).classes('text-xs oy-text-faint')

def nav_card(title, description, icon, target_url, color_class='text-accent', is_large=False):
    with ui.card().classes('oy-nav-card group relative overflow-hidden p-6 cursor-pointer hover:bg-white/[.05] transition-all duration-300') \
            .on('click', lambda: ui.navigate.to(target_url)):

        # Hover glow effect
        ui.element('div').classes('oy-nav-glow absolute -right-6 -top-6 w-24 h-24 rounded-full blur-xl transition-all')

        with ui.row().classes('w-full items-start justify-between q-mb-md'):
            with ui.element('div').classes('p-3 rounded-lg bg-white/5 group-hover:bg-white/10 transition-colors'):
                ui.icon(icon, size='2rem').classes(color_class)

            ui.icon('arrow_forward', size='1.2rem').classes('text-gray-600 group-hover:text-white transition-colors opacity-0 group-hover:opacity-100 transform translate-x-[-10px] group-hover:translate-x-0 transition-all duration-300')

        title_size = 'text-2xl' if is_large else 'text-xl'
        desc_size = 'text-base' if is_large else 'text-sm'

        ui.label(title).classes(f'oy-nav-card-title oy-display {title_size} font-bold text-white q-mb-sm transition-colors')
        ui.label(description).classes(f'{desc_size} text-gray-400 leading-relaxed')

@ui.refreshable
def render_metrics(stats):
    if not stats: return

    # Display Collection Name context inside metrics area or above?
    # User asked for dropdown in header, so maybe just metrics here.

    # Use responsive grid: 1 col on mobile, 2 on medium, 3 on large, 4 on xl
    with ui.element('div').classes('grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 w-full gap-4'):
        # Row 1: Unique Focus
        metric_card('Unique Cards (Owned)', f"{stats['unique_owned']:,}", 'style', 'primary')
        metric_card('Total DB Cards', f"{stats['total_db_unique']:,}", 'dns', 'primary')
        metric_card('Completion (Unique)', f"{stats['completion_unique_pct']:.1f}%", 'pie_chart', 'info')
        val = stats.get('valuation') or {}
        metric_label = METRIC_LABELS.get(val.get('metric') or 'trend', 'Trend price')
        as_of = (val.get('as_of') or '')[:10]
        groups = val.get('by_certainty') or {}
        mode = val.get('mode') or 'balanced'
        if val.get('total_qty') and groups:
            # Price book: the verified value, and what inferred and estimated prices would add, each shown apart.
            verified = groups.get('verified', {}).get('value', 0) + groups.get('manual', {}).get('value', 0)
            value_sub = f"{mode.capitalize()} mode · {val.get('coverage_pct', 0):.0f}% of copies counted"
            if as_of:
                value_sub += f" · prices of {as_of}"
            value_text = f"€{val.get('total_value', 0):,.2f}" if val.get('priced_qty') else 'Unknown'
            metric_card('Market Value', value_text, 'euro', 'secondary', value_sub)
            metric_card('Verified Value', f"€{verified:,.2f}", 'verified', 'secondary',
                        f"{groups.get('verified', {}).get('qty', 0) + groups.get('manual', {}).get('qty', 0):,} copies whose product is certain")
            extra = [f"+€{groups[k]['value']:,.2f} {label} ({groups[k]['qty']:,} copies)" for k, label in
                     (('inferred', 'inferred'), ('estimated', 'estimated')) if groups.get(k, {}).get('qty')]
            if extra:
                metric_card('Not Verified', ' · '.join(e.split(' (')[0] for e in extra), 'rule', 'info', ' · '.join(extra))
        elif val.get('total_qty'):
            value_sub = f"Cardmarket {metric_label.lower()} · {val.get('coverage_pct', 0):.0f}% of cards priced"
            if as_of:
                value_sub += f" · {as_of}"
            value_text = f"€{val.get('total_value', 0):,.2f}" if val.get('priced_qty') else 'Unknown'
            metric_card('Known Market Value', value_text, 'euro', 'secondary', value_sub)
        else:
            metric_card('Known Market Value', '€0.00', 'euro', 'secondary', 'No cards in collection')
        if val.get('fallback_enabled') and val.get('total_qty'):
            metric_card('Estimated Fallback Value', f"€{val.get('fallback_value', 0):,.2f}", 'calculate', 'info',
                        f"{val.get('fallback_qty', 0):,} unpriced cards × €{val.get('fallback_price') or 0:,.2f} · estimate, not a market price")
            metric_card('Combined Collection Value', f"€{val.get('combined_value', 0):,.2f}", 'functions', 'secondary',
                        'Market value + fallback estimate')

        # Row 2: Variant Focus
        metric_card('Unique Variants (Owned)', f"{stats['unique_variants_owned']:,}", 'style', 'primary')
        metric_card('Total DB Variants', f"{stats['total_db_variants']:,}", 'layers', 'primary')
        metric_card('Completion (Variants)', f"{stats['completion_variants_pct']:.1f}%", 'donut_large', 'info')
        metric_card('Total Quantity', f"{stats['total_qty']:,}", 'format_list_numbered', 'primary')

        # Row 3: Pricing transparency
        if val.get('total_qty'):
            parts = []
            if val.get('unmapped_qty'):
                parts.append(f"{val['unmapped_qty']:,} unknown")
            if val.get('ambiguous_qty'):
                parts.append(f"{val['ambiguous_qty']:,} ambiguous product")
            if val.get('no_price_qty'):
                parts.append(f"{val['no_price_qty']:,} without market data")
            metric_card('Unpriced Cards', f"{val.get('unpriced_qty', 0):,}", 'help_outline', 'info',
                        ' · '.join(parts) or 'Every card has a market price')
            stale_sub = f"€{val.get('stale_value', 0):,.2f} based on outdated prices" if val.get('stale_qty') else 'All prices are current'
            metric_card('Stale Prices', f"{val.get('stale_qty', 0):,}", 'schedule', 'info', stale_sub)
            if groups:
                printings = val.get('total_variants', 0) or 0
                verified_variants = groups.get('verified', {}).get('variants', 0) + groups.get('manual', {}).get('variants', 0)
                verified_copies = groups.get('verified', {}).get('qty', 0) + groups.get('manual', {}).get('qty', 0)
                metric_card('Verified Coverage', f"{(verified_copies / val['total_qty'] * 100):.1f}%", 'price_check', 'info',
                            f"copies {verified_copies:,}/{val['total_qty']:,} · printings {verified_variants:,}/{printings:,} "
                            f"({(verified_variants / printings * 100 if printings else 0):.1f}%) · without inferred, estimated or fallback")
            else:
                metric_card('Pricing Coverage', f"{val.get('coverage_pct', 0):.1f}%", 'price_check', 'info',
                            f"{val.get('priced_qty', 0):,} of {val.get('total_qty', 0):,} cards · reference prices, not per language/condition")

        spend = stats.get('spend')
        if spend and spend.get('orders'):
            amounts = " · ".join(f"{v['total']:,.2f} {cur}" for cur, v in sorted(spend['per_currency'].items()))
            this_month = datetime.now().strftime('%Y-%m')
            month = spend['per_month'].get(this_month, {})
            month_text = " · ".join(f"{v:,.2f} {cur}" for cur, v in sorted(month.items())) or "nothing"
            with ui.link(target='/purchases').classes('no-underline flex-1 flex'):
                metric_card('Purchases (Spend)', amounts, 'shopping_cart', 'secondary',
                            sub_text=f"{spend['orders']} order(s) · this month: {month_text}")

def value_history_option(series):
    """Line chart of daily valuation snapshots; coverage is plotted alongside the value
    so an incomplete valuation is never mistaken for the full market value."""
    return {
        'backgroundColor': 'transparent',
        'textStyle': {'fontFamily': 'Inter, sans-serif'},
        'title': {'text': 'Known Market Value History', 'left': 'center',
                  'textStyle': {'color': '#c9c1de', 'fontSize': 15, 'fontWeight': 600}},
        'tooltip': {'trigger': 'axis', 'confine': True},
        'legend': {'bottom': 0, 'textStyle': {'color': '#8f89a3', 'fontSize': 11}},
        'grid': {'left': 50, 'right': 50, 'top': 45, 'bottom': 40},
        'xAxis': {'type': 'category', 'data': [p['date'] for p in series], 'axisLabel': {'color': '#8f89a3'}},
        'yAxis': [
            {'type': 'value', 'name': '€', 'axisLabel': {'color': '#8f89a3'}},
            {'type': 'value', 'name': 'Coverage %', 'min': 0, 'max': 100, 'axisLabel': {'color': '#8f89a3'}},
        ],
        'series': [
            {'name': 'Known value (€)', 'type': 'line', 'smooth': True, 'data': [p.get('total_value') for p in series]},
            *([{'name': 'Incl. fallback estimate (€)', 'type': 'line', 'lineStyle': {'type': 'dotted'},
                'data': [p.get('combined_value') if p.get('fallback_enabled') else None for p in series]}]
              if any(p.get('fallback_enabled') for p in series) else []),
            {'name': 'Pricing coverage (%)', 'type': 'line', 'yAxisIndex': 1, 'lineStyle': {'type': 'dashed'},
             'data': [p.get('coverage_pct') for p in series]},
        ],
    }


@ui.refreshable
def render_value_history(filename):
    series = valuation_history.series(filename) if filename else []
    if not series:
        return
    with ui.card().classes('w-full bg-dark border border-gray-700 h-80 p-4'):
        ui.echart(value_history_option(series)).classes('w-full h-full')


MAX_PIE_SLICES = 8


def pie_data(distribution):
    """Largest slices first, with the long tail folded into a single 'Other'.

    A rarity spread runs to ~20 categories; drawn in full the slivers are invisible
    and the legend needs more room than the chart itself on a phone.
    """
    data = [{'value': v, 'name': k} for k, v in distribution.items()]
    data.sort(key=lambda x: x['value'], reverse=True)

    if len(data) <= MAX_PIE_SLICES + 1:
        return data

    head = data[:MAX_PIE_SLICES]
    tail = data[MAX_PIE_SLICES:]
    head.append({'value': sum(d['value'] for d in tail), 'name': f"Other ({len(tail)})"})
    return head


@ui.refreshable
def render_charts_area(stats):
    if not stats: return

    r_data = pie_data(stats['rarity_dist'])
    c_data = pie_data(stats['condition_dist'])
    l_data = pie_data(stats['language_dist'])

    def pie_option(title, data, color_palette=None):
        # The wrapped legend grows upwards from the bottom edge, so the more rows it
        # needs the higher and smaller the donut has to sit to stay clear of it.
        legend_rows = math.ceil(len(data) / 3) if data else 1
        center_y, outer_r = {1: (46, 62), 2: (43, 58), 3: (39, 54)}.get(legend_rows, (36, 50))
        inner_r = round(outer_r * 0.62)

        return {
            'backgroundColor': 'transparent',
            'color': color_palette or CHART_COLORS,
            'textStyle': {'fontFamily': 'Inter, sans-serif'},
            'title': {
                'text': title,
                'left': 'center',
                'textStyle': {
                    'color': '#c9c1de',
                    'fontFamily': "'Space Grotesk', Inter, sans-serif",
                    'fontWeight': 600,
                    'fontSize': 15,
                }
            },
            'tooltip': {
                'trigger': 'item',
                'formatter': '{b}: {c} ({d}%)',
                'confine': True
            },
            # A left-hand vertical legend has no room next to the donut on a phone:
            # long names ran straight across the chart. Wrap it along the bottom
            # instead -- a scrolling legend paged three-at-a-time and clipped names.
            'legend': {
                'type': 'plain',
                'orient': 'horizontal',
                'left': 'center',
                'bottom': 0,
                'itemWidth': 11,
                'itemHeight': 11,
                'itemGap': 10,
                'textStyle': {'color': '#8f89a3', 'fontSize': 11},
                ':formatter': "name => name.length > 14 ? name.slice(0, 13) + '…' : name"
            },
            'series': [
                {
                    'name': title,
                    'type': 'pie',
                    'radius': [f'{inner_r}%', f'{outer_r}%'],
                    'center': ['50%', f'{center_y}%'],
                    'avoidLabelOverlap': False,
                    'itemStyle': {
                        'borderRadius': 10,
                        'borderColor': '#12101a', # matches surface background
                        'borderWidth': 2
                    },
                    'label': {
                        'show': False,
                        'position': 'center'
                    },
                    'emphasis': {
                        'label': {
                            'show': True,
                            'fontSize': '20',
                            'fontWeight': 'bold',
                            'color': '#fff',
                            'formatter': '{d}%'
                        }
                    },
                    'labelLine': {
                        'show': False
                    },
                    'data': data
                }
            ]
        }

    # Use flex column on mobile, flex row on large screens
    with ui.element('div').classes('flex flex-col lg:flex-row w-full gap-6'):
        # Rarity
        with ui.card().classes('flex-1 bg-dark border border-gray-700 h-96 p-4 min-w-[250px] w-full'):
             if r_data:
                ui.echart(pie_option('Rarity Distribution', r_data)).classes('w-full h-full min-h-[250px]')
             else:
                 ui.label('No Rarity Data').classes('w-full h-full flex items-center justify-center text-grey')

        # Condition
        with ui.card().classes('flex-1 bg-dark border border-gray-700 h-96 p-4 min-w-[250px] w-full'):
            if c_data:
                ui.echart(pie_option('Condition Distribution', c_data)).classes('w-full h-full min-h-[250px]')
            else:
                 ui.label('No Condition Data').classes('w-full h-full flex items-center justify-center text-grey')

        # Language
        with ui.card().classes('flex-1 bg-dark border border-gray-700 h-96 p-4 min-w-[250px] w-full'):
            if l_data:
                ui.echart(pie_option('Language Distribution', l_data)).classes('w-full h-full min-h-[250px]')
            else:
                 ui.label('No Language Data').classes('w-full h-full flex items-center justify-center text-grey')


def dashboard_page():
    # Container
    content = ui.column().classes('w-full gap-8 p-4')

    async def build_content():
        with content:
            # Load Initial Data
            spinner = ui.spinner('dots').classes('self-center q-my-xl')
            stats, files, current_file = await load_dashboard_data()
            if content.is_deleted:
                return  # left while the data loaded (the first start loads the card database): nothing to build
            spinner.delete()

            if stats is None:
                ui.label('Failed to load dashboard data.').classes('text-negative')
                return

            # --- Header & Dropdown ---
            with ui.element('div').classes('flex flex-col md:flex-row w-full items-start md:items-center justify-between gap-4'):
                page_header('Dashboard', "Welcome back — here's your collection at a glance.")

                with ui.element('div').classes('flex flex-col sm:flex-row items-start sm:items-center gap-4 w-full md:w-auto'):
                    # Collection Dropdown
                    if files:
                        async def on_collection_change(e):
                            new_file = e.value
                            if new_file:
                                persistence.save_ui_state({'collection_selected_file': new_file})
                                # Reload Data
                                n = ui.notification('Loading...', spinner=True, timeout=None)
                                new_stats, _, _ = await load_dashboard_data(new_file)
                                render_metrics.refresh(new_stats)
                                render_charts_area.refresh(new_stats)
                                render_value_history.refresh(new_file)
                                n.dismiss()

                        ui.select(options=files, value=current_file, label='Selected Collection',
                                  on_change=on_collection_change).classes('w-full sm:w-64')

                    # Github Link
                    ui.link('GitHub Repo', 'https://github.com/NilsAIRepos/Yu-Gi-Oh-Card-Tracker', new_tab=True) \
                        .classes('text-gray-500 hover:text-white transition-colors text-sm flex items-center gap-2 mt-2 sm:mt-0') \
                        .props('icon=open_in_new')

            # --- Metrics ---
            render_metrics(stats)

            # Re-render metrics when prices or mappings change (no restart / reload needed).
            seen_generation = {'value': pricing_generation()}

            async def refresh_if_prices_changed():
                await run.io_bound(cardmarket_pricing.ensure_loaded)
                await run.io_bound(pricing_service.reload_if_changed)
                current = pricing_generation()
                if current != seen_generation['value']:
                    seen_generation['value'] = current
                    new_stats, _, _ = await load_dashboard_data(persistence.load_ui_state().get('collection_selected_file'))
                    if new_stats:
                        render_metrics.refresh(new_stats)

            page_timer(5.0, refresh_if_prices_changed)

            render_value_history(current_file)

            # --- Navigation (Middle) ---
            ui.separator().classes('bg-gray-800 q-my-sm')
            ui.label('Quick Navigation').classes('oy-display text-xl font-bold text-white')

            # Main Functions (2 Rows, 2 Cols responsive)
            with ui.element('div').classes('grid grid-cols-1 lg:grid-cols-2 w-full gap-6'):
                nav_card('Collection',
                         'Manage your inventory, view prices, and track your progress.',
                         'style', '/collection', 'text-blue-400', is_large=True)

                nav_card('Deck Builder',
                         'Create and edit decks using your collection or the full database.',
                         'construction', '/decks', 'text-yellow-500', is_large=True)

                nav_card('Browse Sets',
                         'Explore card sets, check rarity spread, and view completion.',
                         'library_books', '/sets', 'text-purple-400', is_large=True)

                nav_card('Bulk Add',
                         'Quickly add large numbers of cards via lists or drag-and-drop.',
                         'playlist_add', '/bulk_add', 'text-green-400', is_large=True)

            # Admin Functions (1 Row, 4 Cols responsive)
            with ui.element('div').classes('grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 w-full gap-6'):
                nav_card('Scan Cards',
                         'Use your webcam to scan physical cards and add them.',
                         'camera', '/scan', 'text-pink-400')

                nav_card('Import Tools',
                         'Import existing collections or merge data from other sources.',
                         'qr_code_scanner', '/import', 'text-orange-400')

                nav_card('Edit Card DB',
                         'Manually edit card database entries or fix issues.',
                         'edit', '/db_editor', 'text-red-400')

                nav_card('Documentation',
                         'View the Wiki for detailed guides and help.',
                         'menu_book', 'https://github.com/NilsAIRepos/Yu-Gi-Oh-Card-Tracker/tree/main/docs', 'text-cyan-400')

            # --- Charts (Bottom) ---
            ui.separator().classes('bg-gray-800 q-my-sm')
            ui.label('Analytics').classes('oy-display text-xl font-bold text-white')
            render_charts_area(stats)

    # Trigger load
    ui.timer(0.1, build_content, once=True)
