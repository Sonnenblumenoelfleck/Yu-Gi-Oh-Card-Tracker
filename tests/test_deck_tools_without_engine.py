"""The Deck Advisor and the Deck Generator work without the optional duel engine package."""

import asyncio
import importlib.util

import pytest

from src.services import deck_prices
from src.services.generator import engine_lines


def _duel_installed() -> bool:
    try:
        return importlib.util.find_spec("src.services.duel.engine_client") is not None
    except ModuleNotFoundError:  # not even the package is there
        return False


@pytest.mark.skipif(_duel_installed(), reason="the duel package is installed")
def test_engine_features_say_the_engine_is_missing():
    from src.services.advisor.service import advisor_service

    measured = asyncio.run(advisor_service.simulate({"main": [1], "extra": []}))
    assert measured["ok"] is False and "not part of this installation" in measured["error"]
    lines = asyncio.run(engine_lines.explore({"main": [1], "extra": []}, hands=1, beam=1, depth=1))
    assert lines["ok"] is False and "not part of this installation" in lines["error"]
    assert advisor_service._duel_bundle_installed() is False


def test_prices_for_budgets_come_from_the_values_of_the_day(monkeypatch):
    document = {"version": "v1", "price_date": "2026-12-22",
                "printings": {"card_id": [1, 1, 2, 3], "value": [250, 120, None, 999]}}
    monkeypatch.setattr(deck_prices, "_book", lambda: type("Book", (), {"current": staticmethod(lambda: document)})())
    monkeypatch.setattr(deck_prices, "_cache", None)
    assert deck_prices.cheapest_by_card() == {1: (1.2, "2026-12-22"), 3: (9.99, "2026-12-22")}
    assert deck_prices.price_lookup(type("Card", (), {"id": 2})()) == (None, "", None)  # unknown is not 0
    assert deck_prices.signature() == "v1"
