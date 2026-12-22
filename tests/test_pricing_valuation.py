"""Price guide import, quotes, collection valuation, cache invalidation, history."""

import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

from src.core.models import Collection, CollectionCard, CollectionEntry, CollectionVariant
from src.core.utils import generate_variant_id
from src.services.cardmarket.catalog import parse_price_guide, validate_price_guide_payload
from src.services.cardmarket.mapping import CardmarketMapper, card_identity, slot_key
from src.services.cardmarket.service import CardmarketPricing
from src.services.collection_editor import CollectionEditor
from src.services.multisource.downloader import atomic_write_json
from src.services.multisource.state import SourceStateStore
from src.services.valuation_service import ValuationHistory, ValuationService
from tests.multisource_fixtures import TROOPER_ID, api_card, api_set, product
from tests.test_cardmarket_mapping import ld10_cards, ld10_products


def _guide(entries, created=None):
    created = created or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    return {"version": 1, "createdAt": created, "priceGuides": entries}


def _entry(pid, trend=None, **kw):
    base = {"idProduct": pid, "idCategory": 5, "avg": None, "low": None, "trend": trend, "avg1": None, "avg7": None, "avg30": None}
    base.update(kw)
    return base


class Env:
    def __init__(self, tmp_path, config=None):
        self.tmp = tmp_path
        self.config = {"pricing_metric": "trend", "pricing_stale_days": 3}
        self.config.update(config or {})
        self.pricing = CardmarketPricing(SourceStateStore(str(tmp_path / "state.json")), data_dir=str(tmp_path),
                                         config_getter=lambda k, d=None: self.config.get(k, d))
        self.cards = ld10_cards()
        self.by_id = {c.id: c for c in self.cards}
        mapping = CardmarketMapper().build(ld10_products(), self.cards)
        atomic_write_json(self.pricing.mapping_path, mapping.to_dict())
        self.legacy = type("Legacy", (), {"daily_pricing": {}})()
        self.valuation = ValuationService(self.pricing, lambda: self.legacy, self.by_id.get)

    def write_prices(self, entries, created=None):
        atomic_write_json(self.pricing.price_guide_path, _guide(entries, created))
        # make sure mtime changes even on coarse file systems
        st = os.stat(self.pricing.price_guide_path)
        os.utime(self.pricing.price_guide_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


def collection_with(qty=1, set_code="LD10-DE019", language="DE"):
    col = Collection(name="t")
    card = ld10_cards()[0]
    CollectionEditor.apply_change(col, card, set_code, "Ultra Rare", language, qty, "Near Mint", False, TROOPER_ID, mode="ADD")
    return col, card


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    e.write_prices([_entry(725364, 1.43, low=0.99, avg30=2.27), _entry(725365, None, avg=0.5)])
    return e


def test_price_guide_parsing_treats_zero_as_missing():
    prices, created = parse_price_guide(_guide([_entry(1, 0, low=0.0, avg=2.5)], "2026-12-17T02:44:56+0100"))
    assert prices[1][0] is None and prices[1][1] is None and prices[1][2] == 2.5
    assert created.startswith("2026-12-17")
    with pytest.raises(ValueError):
        validate_price_guide_payload({"priceGuides": [{"idProduct": 1}] * 10}, min_entries=100)


def test_trend_quote_for_ld10_de019(env):
    quote = env.valuation.quote_variant(TROOPER_ID, "LD10-DE019", "Ultra Rare")
    assert (quote.status, quote.price, quote.metric, quote.product_id) == ("known", 1.43, "trend", 725364)


def test_configurable_metric_and_fallback(env):
    env.config["pricing_metric"] = "avg30"
    assert env.valuation.quote_variant(TROOPER_ID, "LD10-DE019", "Ultra Rare").price == 2.27
    card = env.cards[1]
    # product 725365 has no trend price: unpriced unless fallback is enabled
    assert env.valuation.quote_variant(card.id, "LD10-EN001", "Common").status == "no_price"
    env.config["pricing_metric"] = "trend"
    env.config["pricing_metric_fallback"] = True
    quote = env.valuation.quote_variant(card.id, "LD10-EN001", "Common")
    assert quote.price == 0.5 and quote.metric == "avg"


def test_collection_value_follows_add_remove_quantity_and_variant_changes(env):
    col, card = collection_with(1)
    assert env.valuation.value_collection(col).total_value == 1.43
    CollectionEditor.apply_change(col, card, "LD10-DE019", "Ultra Rare", "DE", 1, "Near Mint", False, TROOPER_ID, mode="ADD")
    assert env.valuation.value_collection(col).total_value == 2.86
    CollectionEditor.apply_change(col, card, "LD10-DE019", "Ultra Rare", "DE", -1, "Near Mint", False, TROOPER_ID, mode="ADD")
    assert env.valuation.value_collection(col).total_value == 1.43
    CollectionEditor.apply_change(col, card, "LD10-DE019", "Ultra Rare", "DE", 5, "Near Mint", False, TROOPER_ID, mode="SET")
    assert env.valuation.value_collection(col).total_value == 7.15
    # change of variant: move copies to a printing without market data
    CollectionEditor.apply_change(col, card, "LD10-DE019", "Ultra Rare", "DE", -5, "Near Mint", False, TROOPER_ID, mode="ADD")
    CollectionEditor.apply_change(col, card, "LD10-DE019", "Secret Rare", "DE", 5, "Near Mint", False, TROOPER_ID, mode="ADD")
    result = env.valuation.value_collection(col)
    assert result.total_value == 0.0 and result.priced_qty == 0 and result.unmapped_qty == 5


def test_missing_prices_are_reported_not_counted_as_zero_value(env):
    col, card = collection_with(2)
    other = Collection(name="x")
    CollectionEditor.apply_change(other, api_card(5, "Unknown", [api_set(5, "ZZZ-EN001", "Common", "Z")]),
                                  "ZZZ-EN001", "Common", "EN", 3, "Near Mint", False, 5, mode="ADD")
    col.cards.extend(other.cards)
    result = env.valuation.value_collection(col)
    assert result.total_value == 2.86 and result.total_qty == 5 and result.priced_qty == 2
    assert result.unpriced_qty == 3 and round(result.coverage_pct, 1) == 40.0


def test_new_prices_are_picked_up_without_restart(env):
    col, _ = collection_with(1)
    assert env.valuation.value_collection(col).total_value == 1.43
    generation = env.pricing.generation
    time.sleep(0.01)
    env.write_prices([_entry(725364, 2.0)])
    assert env.valuation.value_collection(col).total_value == 2.0
    assert env.pricing.generation > generation  # dependent caches can invalidate


def test_stale_prices_are_flagged(env):
    old = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%S%z")
    env.write_prices([_entry(725364, 1.43)], created=old)
    col, _ = collection_with(1)
    result = env.valuation.value_collection(col)
    assert result.stale_qty == 1 and result.stale_value == 1.43 and result.known_value == 0


def test_manual_mapping_correction_updates_value_and_persists(env):
    col, card = collection_with(1)
    env.write_prices([_entry(725364, 1.43), _entry(888, 9.5)])
    env.pricing.set_override(card, "LD10-EN019", "Ultra Rare", 888)
    assert env.valuation.value_collection(col).total_value == 9.5
    fresh = CardmarketPricing(SourceStateStore(str(env.tmp / "s2.json")), data_dir=str(env.tmp))
    assert fresh.quote(TROOPER_ID, "LD10-DE019", "Ultra Rare", card=card).product_id == 888
    stored = json.load(open(env.pricing.overrides_path))
    entry = stored[slot_key(card_identity(card), "LD10-EN019", "Ultra Rare")]
    assert entry["product_id"] == 888 and entry["source"] == "user" and entry["verified_at"]
    env.pricing.set_override(card, "LD10-EN019", "Ultra Rare", None, block=True)
    assert env.valuation.value_collection(col).total_value == 0.0
    env.pricing.set_override(card, "LD10-EN019", "Ultra Rare", None)  # remove -> automatic again
    assert env.valuation.value_collection(col).total_value == 1.43


def test_manual_mapping_survives_mapping_rebuild(env, tmp_path):
    card = env.cards[0]
    env.pricing.set_override(card, "LD10-EN019", "Ultra Rare", 4242)
    atomic_write_json(env.pricing.catalog_path, {"version": 1, "products": [
        {"idProduct": p.id_product, "name": p.name, "idCategory": 5, "idExpansion": p.id_expansion,
         "idMetacard": p.id_metacard, "dateAdded": p.date_added} for p in ld10_products()
    ]})
    import src.services.cardmarket.catalog as catalog
    original = catalog.MIN_PRODUCTS
    try:
        catalog.MIN_PRODUCTS = 1
        env.pricing.rebuild_mapping(env.cards)
    finally:
        catalog.MIN_PRODUCTS = original
    assert env.pricing.quote(TROOPER_ID, "LD10-EN019", "Ultra Rare", card=card).product_id == 4242


def test_legacy_imported_price_is_used_only_for_exact_variant(env):
    card = env.cards[1]
    variant = generate_variant_id(card.id, "ZZ-EN001", "Common", card.id)
    env.legacy.daily_pricing = {str(card.id): {variant: {"cardmarket": {datetime.now().strftime("%Y-%m-%d"): 3.0}}}}
    assert env.valuation.quote_variant(card.id, "ZZ-EN001", "Common", variant).price == 3.0
    assert env.valuation.quote_variant(card.id, "ZZ-EN001", "Common", "other-variant").status == "unmapped"


def test_valuation_history_records_coverage(tmp_path, env):
    col, _ = collection_with(1)
    history = ValuationHistory(str(tmp_path / "h.json"))
    history.record("main.json", env.valuation.value_collection(col), "2026-12-17")
    history.record("main.json", env.valuation.value_collection(col), "2026-12-17")  # same day overwritten
    series = history.series("main.json")
    assert len(series) == 1 and series[0]["coverage_pct"] == 100.0 and series[0]["total_value"] == 1.43


def test_dashboard_has_no_fake_default_price():
    source = open(os.path.join(os.path.dirname(__file__), "..", "src", "ui", "dashboard.py")).read()
    assert "0.02" not in source
    assert product


def test_binary_price_cache_roundtrip_and_invalidation(env):
    env.pricing.ensure_loaded()
    assert os.path.exists(env.pricing.price_cache_path)
    fresh = CardmarketPricing(SourceStateStore(str(env.tmp / "s3.json")), data_dir=str(env.tmp))
    fresh.ensure_loaded()  # served from the binary cache
    assert fresh.prices.get(725364)[0] == 1.43 and fresh.prices.get(725365) == (None, None, 0.5, None, None, None)
    time.sleep(0.01)
    env.write_prices([_entry(725364, 3.0)])  # new guide -> cache signature mismatch -> reparse
    fresh.ensure_loaded()
    assert fresh.prices.get(725364)[0] == 3.0 and 725365 not in fresh.prices


def test_manual_mapping_backups_and_restore(env):
    card = env.cards[0]
    env.pricing.set_override(card, "LD10-EN019", "Ultra Rare", 111)
    env.pricing.set_override(card, "LD10-EN019", "Ultra Rare", 222)  # backup of the 111 state is taken
    assert env.pricing.quote(TROOPER_ID, "LD10-EN019", "Ultra Rare", card=card).product_id == 222
    restored = env.pricing.restore_overrides()
    assert restored == 1
    assert env.pricing.quote(TROOPER_ID, "LD10-EN019", "Ultra Rare", card=card).product_id == 111
