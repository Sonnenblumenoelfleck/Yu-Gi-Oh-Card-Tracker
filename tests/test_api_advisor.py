"""Deck Advisor on /api/v1/advisor: what is asked reaches the service, answers keep their shape, scopes hold."""

import os

import pytest

from tests.api_coverage_helpers import build_env, client, env  # noqa: F401

from src.services.advisor import requests as advisor

REC = {"card_id": 34767865, "score": 45.2, "criteria": {"direct": 0.6, "explicit": 0.632},
       "evidence": [{"criterion": "explicit", "strength": 1.0, "confidence": "direct",
                     "text": [{"card": 64865}, " in your deck names this card."], "deck_cards": [64865], "direction": "deck->card"}],
       "warnings": [{"kind": "enabler", "severity": 0.3, "text": ["Needs a Ritual Spell."], "deck_cards": [], "temporal": ""}],
       "category": "engine", "placement": "main", "quality": "direct", "in_deck": 0, "max_copies": 3, "suggested_copies": 1,
       "banlist": "", "owned": 0, "buy": 1, "price": None, "price_metric": "", "price_as_of": None, "cost": None}
CONTEXT = {"history": None, "history_errors": [], "owned_known": True, "excluded": [], "genesys": False}
CARDS = {"64865": {"id": 64865, "name": "Cynet Ritual", "type": "Spell Card", "image_id": 64865}}


@pytest.fixture
def asked(monkeypatch):
    seen = []

    async def recommend(ask):
        seen.append(ask)
        return {"ok": True, "recommendations": [REC], "candidates": 3353, "scored": 400, "hidden": {"price": 216},
                "cost": {"known_total": 2.55, "known_cards": 40, "unknown_cards": 0, "note": "Sum of known prices."},
                "profile": {"archetypes": [{"name": "Performapal", "share": 8, "cards": 3, "main": False}]},
                "weights": {"direct": 1.0}, "context": CONTEXT, "cards": CARDS, "elapsed_ms": 4.0, "cached": False,
                "computed_ms": 3.0}

    async def analyse(ask):
        seen.append(ask)
        return {"ok": True, "sizes": {"main": 40, "extra": 0, "side": 0},
                "notes": [{"level": "error", "text": ["Main Deck has 30 cards."]}],
                "distribution": {"monsters": 20}, "archetypes": [{"name": "Performapal", "share": 7, "cards": 2}],
                "roles": {"starter": {"label": "Starters", "copies": 5, "cards": [483]}},
                "probabilities": {"starter_5": 62.7, "starters": 5, "note": "Exact hypergeometric probabilities."},
                "problems": [{"kind": "no_targets", "card": 483, "text": [{"card": 483}, " has no targets."]}],
                "strategies": None, "contributions": {"483": 0.0},
                "swaps": [{"remove": 483, "remove_score": 3.0, "add": 64865, "add_score": 45.0, "copies": 1,
                           "text": [{"card": 483}, " shows little synergy."]}], "context": CONTEXT, "cards": CARDS}

    monkeypatch.setattr(advisor, "recommend", recommend)
    monkeypatch.setattr(advisor, "analyse", analyse)
    return seen


def test_a_recommendation_comes_back_with_its_reasons_and_the_cards_it_names(client, asked):
    body = client.post("/api/v1/advisor/recommend", json={"main": [483, 64865], "collection": "*", "ownership": "owned",
                                                           "banlist": "TCG", "max_price": 1.5, "limit": 5, "rarity": "Super Rare",
                                                           "editions": ["Legend of Blue Eyes White Dragon"], "prefer_cheap": True}).json()
    assert body["ok"] and body["recommendations"][0]["evidence"][0]["text"] == [{"card": 64865}, " in your deck names this card."]
    assert body["cards"]["64865"]["name"] == "Cynet Ritual" and body["hidden"] == {"price": 216}
    assert "computed_ms" not in body  # only what the model says
    ask = asked[0]
    assert (ask.main, ask.collection, ask.ownership, ask.banlist, ask.max_price, ask.limit) == ([483, 64865], "*", "owned", "TCG", 1.5, 5)
    assert (ask.rarity, ask.editions, ask.prefer_cheap) == ("Super Rare", ["Legend of Blue Eyes White Dragon"], True)


def test_the_analysis_keeps_roles_probabilities_problems_and_swaps(client, asked):
    body = client.post("/api/v1/advisor/analysis", json={"main": [483]}).json()
    assert body["roles"]["starter"]["cards"] == [483] and body["probabilities"]["starter_5"] == 62.7
    assert body["swaps"][0]["add"] == 64865 and body["problems"][0]["text"][0] == {"card": 483}


def test_wrong_questions_are_refused_before_the_service_is_asked(client, asked):
    for wrong in ({"main": [1], "ownership": "maybe"}, {"main": [1], "limit": 0}, {"main": [1], "max_price": -1},
                  {"main": list(range(201))}, {"main": [1], "unknown": True}, {"main": [1], "placement": "hand"}):
        assert client.post("/api/v1/advisor/recommend", json=wrong).status_code == 422, wrong
    assert asked == []


def test_cards_set_aside_for_a_deck_are_kept_and_taken_back(client, monkeypatch, tmp_path):
    from src.services.advisor.service import advisor_service

    monkeypatch.setattr(advisor_service, "dir", str(tmp_path))
    assert client.get("/api/v1/advisor/set-aside", params={"deck": "main/Fire"}).json() == {"deck": "main/Fire", "cards": [], "named": {}}
    assert client.put("/api/v1/advisor/set-aside", json={"deck": "main/Fire", "cards": [3, 1, 3]}).json()["cards"] == [1, 3]
    assert client.get("/api/v1/advisor/set-aside", params={"deck": "main/Fire"}).json()["cards"] == [1, 3]
    assert client.put("/api/v1/advisor/set-aside", json={"deck": "main/Fire", "cards": []}).json()["cards"] == []


def test_the_choices_name_every_mode_criterion_and_filter_with_the_defaults(client):
    body = client.get("/api/v1/advisor/choices").json()
    assert {"balanced", "archetype", "combo", "consistency"} <= {m["key"] for m in body["modes"]}
    assert {"direct", "archetype", "search"} <= {c["key"] for c in body["criteria"]}
    assert [o["key"] for o in body["ownership"]] == ["all", "owned", "not_owned", "sufficient"]
    assert body["defaults"]["mode"] == "balanced" and body["defaults"]["limit"] == 30


def test_an_empty_deck_can_start_from_an_archetype_with_enough_cards(client, monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    from src.services.advisor.service import advisor_service

    index = SimpleNamespace(arch_names=["Volcanic", "Lone", "Salamangreat"],
                            arch_members=[np.arange(12), np.arange(2), np.arange(5)])

    async def loaded():
        return index

    monkeypatch.setattr(advisor_service, "index", loaded)
    assert client.get("/api/v1/advisor/archetypes").json() == {"archetypes": ["Salamangreat", "Volcanic"]}


def test_the_filters_of_the_service_get_rarity_and_editions(monkeypatch):
    monkeypatch.setattr(advisor, "_rule", lambda spec: (None, None))
    monkeypatch.setattr(advisor, "_owned", lambda ask, spec, rule: {})
    _options, filters, _context = advisor._setup(advisor.Ask(main=[1], rarity=" Ultra Rare ", editions=["Set A", " ", "Set B"]))
    assert (filters.rarity, filters.editions) == ("Ultra Rare", ["Set A", "Set B"])


def test_the_status_says_whether_the_index_is_there(client):
    body = client.get("/api/v1/advisor/status").json()
    assert set(body) >= {"enabled", "present", "building", "stale", "cards", "revision"}


def test_a_ban_list_becomes_the_advisors_statuses(monkeypatch):
    from src.services import deck_rules

    limits = deck_rules.BanList(name="tcg-2026-12", family="TCG", kind="limits", limits={1: 0, 2: 1, 3: 2, 4: 3})
    points = deck_rules.BanList(name="genesys", family="Genesys", kind="points", points={1: 100})
    monkeypatch.setattr(deck_rules.ban_lists, "all", lambda: [limits, points])
    assert advisor._ban_list("tcg-2026-12") == ({"1": "Forbidden", "2": "Limited", "3": "Semi-Limited"}, False)
    assert advisor._ban_list("genesys") == ({}, True)
    assert advisor._ban_list("unknown") == ({}, False) and advisor._ban_list("") == ({}, False)


DATA = os.environ.get("OPENYUGI_ADVISOR_TEST_DATA") or ""


@pytest.mark.skipif(not os.path.isfile(os.path.join(DATA, "advisor", "index.json.gz")), reason="no advisor index (OPENYUGI_ADVISOR_TEST_DATA)")
def test_a_real_deck_gets_named_and_priced_recommendations(monkeypatch):
    """With a real catalog and index: the answer of the service fits the model of the API."""
    import asyncio

    from src.api.models_advisor import Analysis, Recommendations
    from src.services.advisor.service import advisor_service
    from src.services.ygo_api import ygo_service

    import src.services.ygo_api as ygo_api

    monkeypatch.setattr(ygo_api, "DB_DIR", os.path.join(DATA, "db"))  # fixed when the module was loaded
    monkeypatch.setattr(advisor_service, "data_dir", DATA)
    monkeypatch.setattr(advisor_service, "dir", os.path.join(DATA, "advisor"))
    ygo_service._cards_cache.pop("en", None)
    advisor_service.unload()

    async def go():
        await ygo_service.load_card_database("en")
        index = await advisor_service.index()
        deck = [int(i) for i in index.ids[:40]]
        return (await advisor.recommend(advisor.Ask(main=deck, limit=5)), await advisor.analyse(advisor.Ask(main=deck)))

    found, analysed = asyncio.run(go())
    recs = Recommendations(**found)
    assert recs.ok and len(recs.recommendations) == 5
    assert all(str(r.card_id) in recs.cards for r in recs.recommendations)
    assert Analysis(**analysed).ok
