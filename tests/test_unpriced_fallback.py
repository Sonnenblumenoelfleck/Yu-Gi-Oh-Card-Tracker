"""Optional fallback price for unpriced cards (off by default, never a market price)."""

import json
import math
import os
import time

import pytest

from src.core.config import ConfigManager
from src.core.models import Collection
from src.services.collection_editor import CollectionEditor
from src.services.valuation_service import (
    ValuationHistory,
    ValuationService,
    fallback_settings,
    parse_fallback_price,
)
from tests.multisource_fixtures import TROOPER_ID, api_card, api_set
from tests.test_pricing_valuation import Env, _entry


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    e.write_prices([_entry(725364, 1.43), _entry(725365, 0.01)])
    e.valuation = ValuationService(e.pricing, lambda: e.legacy, e.by_id.get,
                                   config_getter=lambda k, d=None: e.config.get(k, d))
    return e


def collection(env, trooper=1, unknown=0, cheap=0, ambiguous=0):
    col = Collection(name="t")
    if trooper:
        CollectionEditor.apply_change(col, env.cards[0], "LD10-DE019", "Ultra Rare", "DE", trooper, "Near Mint", False, TROOPER_ID, mode="ADD")
    if unknown:
        card = api_card(5, "Unknown", [api_set(5, "ZZZ-EN001", "Common", "Z")])
        CollectionEditor.apply_change(col, card, "ZZZ-EN001", "Common", "EN", unknown, "Near Mint", False, 5, mode="ADD")
    if cheap:  # mapped printing whose market price (0.01) is below the fallback
        CollectionEditor.apply_change(col, env.cards[1], "LD10-EN001", "Common", "EN", cheap, "Near Mint", False, env.cards[1].id, mode="ADD")
    if ambiguous:  # mapped card, other rarity -> no product
        CollectionEditor.apply_change(col, env.cards[0], "LD10-DE019", "Secret Rare", "DE", ambiguous, "Near Mint", False, TROOPER_ID, mode="ADD")
    return col


def test_disabled_by_default(env):
    result = env.valuation.value_collection(collection(env, unknown=3))
    assert result.fallback_enabled is False and result.fallback_value == 0.0
    assert result.total_value == 1.43 and result.combined_value == 1.43


def test_enabled_default_price_quantity_based_and_coverage_unchanged(env):
    col = collection(env, trooper=2, unknown=3)
    before = env.valuation.value_collection(col)
    env.config["use_unpriced_card_fallback"] = True  # default price 0.02
    after = env.valuation.value_collection(col)
    assert after.fallback_price == 0.02 and after.fallback_qty == 3 and after.fallback_value == 0.06
    assert after.total_value == before.total_value == 2.86  # known value unchanged
    assert after.combined_value == 2.92
    assert after.unpriced_qty == before.unpriced_qty == 3  # still unpriced
    assert after.coverage_pct == before.coverage_pct  # coverage not inflated


def test_custom_price_missing_and_unresolved_mappings(env):
    env.config.update(use_unpriced_card_fallback=True, unpriced_card_fallback_price=0.5)
    result = env.valuation.value_collection(collection(env, trooper=1, unknown=2, ambiguous=4))
    assert result.fallback_qty == 6 and result.fallback_value == 3.0
    assert result.unmapped_qty == 6 and result.priced_qty == 1  # classification unchanged


def test_known_prices_below_fallback_are_not_overridden(env):
    env.config.update(use_unpriced_card_fallback=True, unpriced_card_fallback_price=0.25)
    result = env.valuation.value_collection(collection(env, trooper=0, cheap=4))
    assert result.total_value == 0.04 and result.fallback_qty == 0 and result.combined_value == 0.04


def test_real_prices_replace_fallback_automatically_and_are_never_written(env):
    env.config.update(use_unpriced_card_fallback=True)
    col = collection(env, trooper=0, cheap=0, ambiguous=0, unknown=0)
    CollectionEditor.apply_change(col, env.cards[2], "LD10-EN002", "Common", "EN", 2, "Near Mint", False, env.cards[2].id, mode="ADD")
    first = env.valuation.value_collection(col)
    assert first.fallback_qty == 2 and first.total_value == 0  # product 725366 has no price yet
    guide_before = open(env.pricing.price_guide_path).read()
    assert "0.02" not in guide_before  # fallback never stored as a market price
    time.sleep(0.01)
    env.write_prices([_entry(725364, 1.43), _entry(725366, 0.7)])
    second = env.valuation.value_collection(col)
    assert second.fallback_qty == 0 and second.total_value == 1.4 and second.priced_qty == 2


def test_snapshots_store_fallback_separately_and_are_not_rewritten(env, tmp_path):
    history = ValuationHistory(str(tmp_path / "h.json"))
    col = collection(env, trooper=1, unknown=5)
    env.config.update(use_unpriced_card_fallback=True, unpriced_card_fallback_price=0.1)
    history.record("c.json", env.valuation.value_collection(col), "2026-12-16")
    env.config.update(unpriced_card_fallback_price=1.0)
    history.record("c.json", env.valuation.value_collection(col), "2026-12-17")
    old, new = history.series("c.json")
    assert (old["total_value"], old["fallback_value"], old["fallback_price"], old["combined_value"]) == (1.43, 0.5, 0.1, 1.93)
    assert (new["fallback_value"], new["fallback_price"]) == (5.0, 1.0)
    # snapshots written before this feature (no fallback fields) still load
    data = json.load(open(tmp_path / "h.json"))
    data["c.json"]["2026-12-15"] = {"total_value": 1.0, "coverage_pct": 50.0}
    json.dump(data, open(tmp_path / "h.json", "w"))
    assert [p["date"] for p in history.series("c.json")] == ["2026-12-15", "2026-12-16", "2026-12-17"]


@pytest.mark.parametrize("value", [-0.01, "abc", float("nan"), float("inf"), None, True, "1e400"])
def test_invalid_fallback_prices_are_rejected(value):
    with pytest.raises(ValueError):
        parse_fallback_price(value)


def test_valid_prices_and_invalid_stored_config_disables_fallback():
    assert parse_fallback_price("0,05") == 0.05 and parse_fallback_price(0) == 0.0
    assert fallback_settings(lambda k, d=None: {"use_unpriced_card_fallback": True}.get(k, d)) == (True, 0.02)
    bad = {"use_unpriced_card_fallback": True, "unpriced_card_fallback_price": -3}
    assert fallback_settings(lambda k, d=None: bad.get(k, d)) == (False, None)
    assert math.isfinite(parse_fallback_price("1.234567"))


def test_settings_persist_across_restart(tmp_path):
    path = str(tmp_path / "config.json")
    cfg = ConfigManager(path)
    assert cfg.get_value("use_unpriced_card_fallback", False) is False
    cfg.set_values({"use_unpriced_card_fallback": True, "unpriced_card_fallback_price": 0.07})
    reloaded = ConfigManager(path)  # simulated server restart
    assert fallback_settings(reloaded.get_value) == (True, 0.07)
    assert os.path.exists(path)


def test_dashboard_generation_changes_with_fallback_settings(monkeypatch):
    from src.core.config import config_manager
    from src.ui import dashboard

    monkeypatch.setitem(config_manager.config, "use_unpriced_card_fallback", False)
    before = dashboard.pricing_generation()
    monkeypatch.setitem(config_manager.config, "use_unpriced_card_fallback", True)
    monkeypatch.setitem(config_manager.config, "unpriced_card_fallback_price", 0.3)
    assert dashboard.pricing_generation() != before  # triggers the live recalculation timer
