"""Fork additions to the prices through the API: the pricing mode, how sure a printing's price is, and the review."""

import json

import pytest

from src.core.config import ConfigManager
from src.services import value_rule
from src.services.market_values import CardRef, certainty
from tests.test_market_values import run, world  # noqa: F401  (fixture)
from tests.test_price_evidence_values import mine, with_cross_reference


@pytest.fixture(autouse=True)
def _config(tmp_path, monkeypatch):
    monkeypatch.setattr(value_rule, "config_manager", ConfigManager(str(tmp_path / "config.json")))


def test_the_pricing_mode_and_the_fallback_are_settings(world):  # noqa: F811
    body = world.api.get("/api/v1/settings/pricing").json()
    assert body == {"mode": "balanced", "fallback_enabled": False, "fallback_price": 0.02, "counted": ["verified", "manual", "inferred"]}
    body = world.api.patch("/api/v1/settings/pricing", json={"mode": "strict", "fallback_enabled": True, "fallback_price": 0.05}).json()
    assert body["mode"] == "strict" and body["counted"] == ["verified", "manual"] and body["fallback_price"] == 0.05
    assert value_rule.fallback_cents() == 5 and value_rule.stamp() == ("strict", True, 0.05)
    assert world.api.patch("/api/v1/settings/pricing", json={"mode": "generous"}).status_code == 422
    assert world.api.patch("/api/v1/settings/pricing", json={"fallback_price": -1}).status_code == 422


def test_a_printing_says_how_sure_its_price_is_and_every_figure(world):  # noqa: F811
    run(world)
    world.files.save_collection(mine((3, "plain3", "PLN-EN003", "Ultra Rare", 1)), "mine.json")
    body = world.api.get("/api/v1/prices/certainty", params={"item": "card:3/plain3"}).json()
    assert body["certainty"] == "verified" and body["method"] == "exact" and body["counted"] is True
    assert body["cardmarket"]["1003"]["trend"] == 30.0 and body["tcgplayer"]["Unlimited"]["market"] == 36.0 and body["rate"] == 1.2
    assert world.api.get("/api/v1/prices/certainty", params={"item": "sealed:cm-9001"}).status_code == 400


def test_the_review_lists_unverified_owned_printings_and_its_decisions_count(world):  # noqa: F811
    with_cross_reference(world)
    run(world)
    world.files.save_collection(mine((3, "secret3", "MIX-EN003", "Secret Rare", 1), (3, "super3", "MIX-EN003", "Super Rare", 1),
                                     (5, "secret5", "MIX-EN005", "Secret Rare", 4), (6, "none", "NOT-EN006", "Rare", 1)), "mine.json")
    body = world.api.get("/api/v1/prices/review").json()
    assert [(r["set_code"], r["rarity"], r["certainty"]) for r in body["rows"]] == [
        ("MIX-EN005", "Secret Rare", "estimated"), ("MIX-EN003", "Super Rare", "inferred"), ("NOT-EN006", "Rare", "unknown")]
    assert body["rows"][0]["candidates"] == [{"product": 2005, "value": 2.0}, {"product": 3005, "value": 50.0}] and body["at_stake"] >= 200
    assert [r["certainty"] for r in world.api.get("/api/v1/prices/review", params={"kinds": ["unknown"]}).json()["rows"]] == ["unknown"]
    printing = lambda r: {k: r[k] for k in ("card_id", "set_code", "rarity", "variant_id", "image_id")}  # noqa: E731
    many = world.api.post("/api/v1/prices/review/confirm-many", json={"printings": [printing(r) for r in body["rows"]]}).json()
    assert many == {"done": 1, "skipped": 2}  # only the inferred one had a single product
    estimated = printing(body["rows"][0])
    assert world.api.post("/api/v1/prices/review/confirm", json={**estimated, "product": 999999}).status_code == 404  # not a product of it
    assert world.api.post("/api/v1/prices/review/confirm", json={**estimated, "product": 3005}).json()["done"] == 1
    assert world.book.values([CardRef(5, "MIX-EN005", "Secret Rare")])[0].price.value == 50.0
    inferred = printing(body["rows"][1])
    assert world.api.post("/api/v1/prices/review/block", json=inferred).json()["done"] == 1
    assert certainty(world.book.values([CardRef(3, "MIX-EN003", "Super Rare")])[0]) == "unknown"
    assert world.api.post("/api/v1/prices/review/take-back", json=inferred).json()["done"] == 1
    assert world.api.post("/api/v1/prices/review/confirm", json={**estimated, "product": 3005, "extra": 1}).status_code == 422


def test_the_prices_for_the_browser_carry_certainty_and_the_rule(world, monkeypatch):  # noqa: F811
    from src.services import app_data, shown_price

    with_cross_reference(world)
    run(world)
    pricing = type("P", (), {"market_price_info": lambda self, *a: None, "history": type("H", (), {"path": str(world.tmp / "none.json")})()})()
    shown = shown_price.ShownPrices(pricing, world.book)
    refs = [CardRef(3, "PLN-EN003", "Ultra Rare"), CardRef(3, "MIX-EN003", "Super Rare"), CardRef(5, "MIX-EN005", "Secret Rare")]
    catalog = type("C", (), {"version": "v1", "card_prices": {}, "printing_refs": refs})()
    value_rule.change(mode="strict", fallback_enabled=True, fallback_price=0.10)
    body = json.loads(app_data.build_prices(catalog, shown).body)
    names = [body["certainties"][i] for i in body["certainty"]]
    assert names == ["verified", "inferred", "estimated"]
    assert body["mode"] == "strict" and body["counted"] == ["verified", "manual"] and body["fallback"] == 10
