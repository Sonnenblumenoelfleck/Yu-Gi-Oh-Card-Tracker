"""Personal price decisions (multi-user, fork): two accounts choose different pricing modes, fallback prices and own
prices for the same card; neither changes the other's sums (src/services/personal_prices.py)."""

import json

from src.core.actor_context import Actor, acting_as
from src.services import value_rule
from src.services.market_values import OWN_PRICE, CardRef, references
from tests.api_coverage_helpers import CARDS
from tests.test_user_isolation import two  # noqa: F401  (fixture)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

API = "/api/v1"


def _prices(client):
    version = client.get(f"{API}/app/manifest", headers=WEB).json()["prices"]["version"]
    return version, client.get(f"{API}/app/prices/{version}", headers=WEB).json()


def _place(ref):
    return next(place for place, one in enumerate(references(CARDS)) if one == ref)


def test_two_accounts_price_the_same_card_each_in_its_own_way(two):  # noqa: F811
    admin, alex, alex_id = two
    ref = next(iter(references(CARDS)))
    key = f"card/{ref.card_id}/{ref.variant_id}"
    # Each chooses a mode and a fallback; alex also an own price for the card.
    assert admin.patch(f"{API}/prices/rule", json={"mode": "strict", "fallback_enabled": True, "fallback_price": 0.05}, headers=WEB).status_code == 200
    mine = alex.patch(f"{API}/prices/rule", json={"mode": "estimated", "fallback_enabled": True, "fallback_price": 0.25}, headers=WEB).json()
    assert (mine["mode"], mine["fallback_price"], sorted(mine["own"])) == ("estimated", 0.25, ["fallback_enabled", "fallback_price", "mode"])
    assert alex.put(f"{API}/prices/own/{key}", json={"price": 12.5, "note": "what I would pay"}, headers=WEB).status_code == 200
    # Each reads its own rule and its own prices only.
    assert admin.get(f"{API}/prices/rule", headers=WEB).json()["mode"] == "strict"
    assert admin.get(f"{API}/prices/own", headers=WEB).json() == {"prices": []}
    assert [one["key"] for one in alex.get(f"{API}/prices/own", headers=WEB).json()["prices"]] == [key]
    # The prices for the pages: each account's mode, fallback and own price; the market's table is the same.
    admin_version, theirs = _prices(admin)
    alex_version, own = _prices(alex)
    assert admin_version != alex_version
    assert (theirs["mode"], theirs["fallback"], own["mode"], own["fallback"]) == ("strict", 5, "estimated", 25)
    place = _place(ref)
    assert own["cents"][place] == 1250 and own["certainties"][own["certainty"][place]] == "manual"
    assert theirs["cents"][place] != 1250
    # The other account cannot fetch this account's prices by their version.
    assert admin.get(f"{API}/app/prices/{alex_version}", headers=WEB).status_code != 200
    # On the server: every sum asks the price book, which knows each account's own prices.
    from src.services.updates import price_book

    with acting_as(Actor(kind="user", name="alex", user_id=alex_id)):
        (value,) = price_book.values([ref])
        assert (value.price.value, OWN_PRICE in value.marks) == (12.5, True)
        assert value_rule.settings()["mode"] == "estimated"
    with acting_as(Actor(kind="user", name="admin", user_id=None)):
        (value,) = price_book.values([ref])
        assert OWN_PRICE not in value.marks and value.price.value != 12.5
        assert value_rule.settings()["mode"] == "strict"
    # The server's settings are what an account follows without a choice of its own, and stay as they were.
    assert admin.get(f"{API}/settings/pricing", headers=WEB).json()["mode"] == "balanced"
    assert alex.delete(f"{API}/prices/rule", headers=WEB).json()["mode"] == "balanced"
    assert admin.get(f"{API}/prices/rule", headers=WEB).json()["mode"] == "strict"


def test_an_own_price_cannot_be_set_or_removed_for_another_account(two):  # noqa: F811
    admin, alex, _alex_id = two
    ref = next(iter(references(CARDS)))
    key = f"card/{ref.card_id}/{ref.variant_id}"
    admin.put(f"{API}/prices/own/{key}", json={"price": 3.0}, headers=WEB)
    assert alex.delete(f"{API}/prices/own/{key}", headers=WEB).status_code == 404  # alex has none: the admin's stays
    assert [one["price"] for one in admin.get(f"{API}/prices/own", headers=WEB).json()["prices"]] == [3.0]
    assert alex.put(f"{API}/prices/own/somewhere/else", json={"price": 1.0}, headers=WEB).status_code == 400
    assert alex.put(f"{API}/prices/own/{key}", json={"price": 0}, headers=WEB).status_code == 422
    # Changing the server's settings stays with administrators.
    assert alex.patch(f"{API}/settings/pricing", json={"mode": "strict"}, headers=WEB).status_code == 403


def test_own_decisions_are_in_the_history_of_their_account_only(two):  # noqa: F811
    admin, alex, _alex_id = two
    alex.patch(f"{API}/prices/rule", json={"mode": "strict"}, headers=WEB)
    mine = json.dumps(alex.get(f"{API}/history", headers=WEB).json())
    theirs = json.dumps(admin.get(f"{API}/history", headers=WEB).json())
    assert "Own pricing rule changed" in mine and "Own pricing rule changed" not in theirs


def test_card_ref_key_matches_the_own_price_key():
    ref = CardRef(5, "AAA-EN001", "Common", 5, "v5")
    assert f"card/{ref.card_id}/{ref.variant_id}" == "card/5/v5"


def test_budgets_use_the_accounts_own_price_of_a_printing(two, monkeypatch):  # noqa: F811
    """cheapest_by_card (deck budgets, missing cards) takes an own price instead of the market's value of that printing."""
    from src.services.data_services import valuation_service

    _admin, alex, alex_id = two
    card = CARDS[0]
    printing = card.card_sets[0]
    index = {"exact": {(card.id, printing.set_code, printing.set_rarity): (8.0, "verified")}, "price_date": "2026-12-01"}
    monkeypatch.setattr(valuation_service, "book", lambda: type("B", (), {"current_index": lambda self: index})())
    monkeypatch.setattr(valuation_service, "_card_lookup", lambda card_id: card if card_id == card.id else None)
    monkeypatch.setattr(valuation_service, "_cheapest", None)
    alex.put(f"{API}/prices/own/card/{card.id}/{printing.variant_id}", json={"price": 2.5}, headers=WEB)
    with acting_as(Actor(kind="user", name="alex", user_id=alex_id)):
        assert valuation_service.cheapest_by_card()[card.id][0] == 2.5
    with acting_as(Actor(kind="user", name="admin", user_id=None)):
        assert valuation_service.cheapest_by_card()[card.id][0] == 8.0
