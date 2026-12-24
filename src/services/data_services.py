"""Application-wide wiring of the multi-source data and pricing services.

Import ``data_services`` and call :func:`install` once at application start
(``main.py``). Tests construct the individual classes directly instead.
"""

from __future__ import annotations

import logging
from typing import Optional

from src.services import memory_budget
from src.core.config import config_manager
from src.core.persistence import persistence
from src.services.card_database_updater import CardDatabaseUpdater
from src.services.cardmarket.service import CardmarketPricing
from src.services.data_update_manager import DataUpdateManager
from src.services.pricing_service import pricing_service
from src.services.multisource.state import SourceStateStore, UpdateLock
import os

from src.services.valuation_service import ValuationHistory, ValuationService
from src.services.ygo_api import DATA_DIR, ygo_service

logger = logging.getLogger(__name__)


def _config_get(key, default=None):
    """config.json, with the current account's own pricing rule over it (multi-user, fork: src/services/personal_prices.py)."""
    from src.services.personal_prices import config_get

    return config_get(key, default)


def _card_lookup(card_id: int):
    language = config_manager.get_language()
    card = ygo_service.lookup_card_by_id_or_image(card_id, "en", fallback_languages=False)
    if card is None:
        card = ygo_service.lookup_card_by_id_or_image(card_id, language, fallback_languages=True)
    return card


state_store = SourceStateStore()
update_lock = UpdateLock()
card_db_updater = CardDatabaseUpdater(ygo_service, state_store, data_dir=DATA_DIR, config_getter=_config_get)
cardmarket_pricing = CardmarketPricing(state_store, data_dir=DATA_DIR, config_getter=_config_get)


def _price_book():
    from src.services import updates  # late: the update services import the persistence layer

    return updates.price_book


def _state_link(*args, **kwargs) -> None:
    from src.services import stated_links

    stated_links.state(_price_book(), *args, **kwargs)


def migrate_manual_mappings() -> dict:
    """Once per start, off the event loop: old manual mappings become stated links of the price book."""
    from src.services import stated_links

    return stated_links.migrate(_price_book(), cardmarket_pricing.load_overrides())


cardmarket_pricing.on_override = _state_link
valuation_service = ValuationService(cardmarket_pricing, lambda: pricing_service, _card_lookup, config_getter=_config_get,
                                     book_getter=_price_book)
valuation_history = ValuationHistory(os.path.join(DATA_DIR, "prices", "valuation_history.json"))
update_manager = DataUpdateManager(
    ygo_service,
    card_db_updater,
    cardmarket_pricing,
    valuation_service,
    state_store,
    lock=update_lock,
    config_getter=_config_get,
    legacy_pricing=pricing_service,
    persistence=persistence,
    history=valuation_history,
    use_worker=True,
)

_installed = False


def install(start_scheduler: Optional[bool] = None) -> None:
    """Install the YAML Yugi supplement hook and (optionally) start the scheduler."""
    global _installed
    if not _installed:
        ygo_service.set_post_merge_hook(card_db_updater.supplement)
        _installed = True
    if start_scheduler:
        update_manager.start_scheduler()


def warm_up() -> None:
    """Load persisted mapping and prices (blocking; run off the event loop)."""
    try:
        # The older mapping and its price table (about 50 MB) are only the fallback while the price book has no
        # values yet; the screens that need them (mapping dialog, data sources) load them themselves.
        if valuation_service.book() is None:
            cardmarket_pricing.ensure_loaded()
    except Exception as exc:
        logger.warning("Pricing warm-up skipped: %s", exc)
    try:  # the price index for lists and budgets, so that the first page that needs it does not wait for it
        valuation_service.cheapest_by_card()
    except Exception as exc:
        logger.warning("Price index warm-up skipped: %s", exc)
    # What was loaded lasts; what loading left is freed. The collector does not look at the catalogs again and again.
    memory_budget.release()
