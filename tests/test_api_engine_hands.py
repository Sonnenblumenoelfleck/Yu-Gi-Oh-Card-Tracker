"""Opening hands measured with the rules engine, for the Deck Advisor and the Deck Generator."""

import os

import pytest

from src.services.advisor.service import advisor_service
from src.services.duel import engine_cards
from tests.api_coverage_helpers import build_env, client, env  # noqa: F401
from tests.duel_scenario import (ASH, BEWD, BLACK_LUSTER_SOLDIER, ELF, GIANT_SOLDIER, IMPERMANENCE, MIRROR_FORCE, MST, POLYMERIZATION,
                                 POT_OF_GREED, RING, SALAMANGREAT_GAZELLE, SOLEMN, SUMMONED_SKULL, VOLCANIC_SHELL, engine_bundle,
                                 requires_engine)

DECK = [code for code in (BEWD, ELF, GIANT_SOLDIER, SUMMONED_SKULL, BLACK_LUSTER_SOLDIER, MST, IMPERMANENCE, SOLEMN, RING, MIRROR_FORCE,
                          POLYMERIZATION, ASH, VOLCANIC_SHELL, SALAMANGREAT_GAZELLE) for _ in range(3)][:40]


def test_without_the_engine_the_answer_says_so(client, monkeypatch):
    monkeypatch.setattr(engine_cards, "current_bundle", lambda *a: None)
    for route in ("/api/v1/advisor/opening-hands", "/api/v1/generator/opening-hands"):
        body = client.post(route, json={"main": DECK, "extra": []}).json()
        assert body["ok"] is False and "not installed" in body["error"], route


def test_a_deck_of_the_wrong_size_is_not_measured(client):
    body = client.post("/api/v1/advisor/opening-hands", json={"main": DECK[:30], "extra": []}).json()
    assert body["ok"] is False and "40 to 60" in body["error"]
    assert client.post("/api/v1/advisor/opening-hands", json={"main": DECK, "hands": 5000}).status_code == 422


@pytest.fixture
def engine(monkeypatch):
    if not engine_bundle():
        pytest.skip("no duel resource bundle")
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(engine_bundle())))
    monkeypatch.setattr(advisor_service, "_index", None)
    monkeypatch.setattr(advisor_service, "_load", lambda: None)  # no advisor index: measured all the same, without starters


@requires_engine
def test_opening_hands_are_measured_with_the_engine_before_and_after(client, engine):
    swapped = [POT_OF_GREED if code == SOLEMN else code for code in DECK]
    body = client.post("/api/v1/advisor/opening-hands", json={"main": DECK, "extra": [], "after": {"main": swapped}, "hands": 40}).json()
    assert body["ok"], body
    for side in ("before", "after"):
        metrics = body[side]
        assert metrics["hands"] + metrics["undetermined"] == 40
        assert 0 <= metrics["no_legal_play"] <= 100 and 0 < metrics["any_legal_play"] <= 100
    assert body["before"]["starter_legal_play"] == 0  # without the index no card counts as a starter


@requires_engine
def test_a_proposal_without_the_advisor_index_gets_its_hands_and_is_told_why_no_lines(client, engine):
    body = client.post("/api/v1/generator/opening-hands", json={"main": DECK, "extra": [], "goal": "combo"}).json()
    assert body["ok"] and body["hands"]["hands"] > 0
    assert body["lines"] is None and "index" in body["lines_error"]
