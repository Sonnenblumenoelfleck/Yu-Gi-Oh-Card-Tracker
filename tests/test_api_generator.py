"""Deck Generator on /api/v1/generator: settings reach the service, progress and proposals come back, a job stops."""

import asyncio
import os
from types import SimpleNamespace

import pytest

from tests.api_coverage_helpers import build_env, client, env  # noqa: F401

from src.services.generator import requests as generator

DECK = {"id": "gen-1", "name": "Goblin – Skull Archfiend", "main": [7622360, 12152769], "extra": [1861629], "side": [],
        "quality": {"quality": 91.2, "roles": {"starter": 12}, "probabilities": {"starter_5": 88.1}}, "explanation": {"cards": [{"card_id": 90711610, "copies": 3, "zone": "main", "reason": "starter"}]},
        "static_routes": [{"cards": [12152769, 24079759], "text": "A → B", "verified": False}],
        "missing": [{"card_id": 1861629, "missing": 1, "price": None}], "card_relevance": {1861629: "filler"}}


class FakeService:
    def __init__(self):
        self.jobs, self.started, self.cancelled = {}, [], []

    def start(self, op, settings):
        self.started.append((op, settings))
        job = SimpleNamespace(id=f"j{len(self.started)}", op=op, status="done", result={"decks": [dict(DECK)], "notes": ["n"], "settings": settings},
                              public=lambda: {"id": f"j{len(self.started)}", "op": op, "status": "done", "stage": "Ranking proposals",
                                              "fraction": 1.0, "message": "", "error": None, "elapsed": 1.0})
        self.jobs[job.id] = job
        return job

    async def cancel(self, job_id):
        self.cancelled.append(job_id)
        return job_id in self.jobs

    def own_job(self, job_id):  # one account in these tests: every job is its own
        return self.jobs.get(job_id)

    def revalidate(self, deck, settings):
        return {"collection_revision": 3, "fully_owned": False, "short": {7622360: 1}, "ineligible": [], "checked": "2026-12-24T10:00:00"}


@pytest.fixture
def service(monkeypatch):
    fake = FakeService()
    monkeypatch.setattr(generator, "_service", lambda: fake)
    monkeypatch.setattr(generator, "directory", lambda ids: {str(i): {"id": i, "name": f"Card {i}", "type": "", "image_id": i, "text": ""} for i in ids})
    monkeypatch.setattr(generator, "_engine_installed", lambda: False)
    return fake


def test_a_generation_starts_with_the_owners_defaults_and_its_proposals_name_their_cards(client, service):
    started = client.post("/api/v1/generator/jobs", json={"collections": ["main.json"], "ownership": "owned_suggest", "count": 3,
                                                           "mechanics": {"states": {"link": "forbidden"}, "extra_deck": "auto"}})
    assert started.status_code == 202 and started.json()["status"] == "done"
    op, settings = service.started[0]
    assert op == "generate" and settings["collections"] == ["main.json"] and settings["count"] == 3
    assert settings["ownership"] == "owned" and settings["mechanics"]["states"] == {"link": "forbidden"}
    assert settings["main_size"] == 40 and settings["engine_validation"] is False  # no engine installed
    assert settings["banlist"] == {} and settings["genesys"] is False
    body = client.get(f"/api/v1/generator/jobs/{started.json()['id']}").json()
    deck = body["result"]["decks"][0]
    assert deck["name"] == "Goblin – Skull Archfiend" and deck["card_relevance"] == {"1861629": "filler"}
    assert {"7622360", "12152769", "1861629", "90711610", "24079759"} <= set(body["cards"])
    assert "settings" not in body["result"]  # the job's settings hold prices; the page has them anyway


def test_missing_card_suggestions_are_an_upgrade_job_with_the_deck_and_prices(client, service, monkeypatch):
    monkeypatch.setattr(generator, "_prices", lambda: {"1861629": 0.5})
    client.post("/api/v1/generator/upgrades", json={"deck": {"main": [1, 2], "extra": [3]}, "deck_id": "gen-2", "budget": 10})
    op, settings = service.started[0]
    assert op == "upgrade" and settings["deck"] == {"main": [1, 2], "extra": [3]} and settings["deck_id"] == "gen-2"
    assert settings["prices"] == {"1861629": 0.5} and settings["budget"] == 10


def test_a_job_stops_and_an_unknown_one_is_said(client, service):
    started = client.post("/api/v1/generator/jobs", json={}).json()
    assert client.delete(f"/api/v1/generator/jobs/{started['id']}").status_code == 204
    assert client.delete("/api/v1/generator/jobs/nope").status_code == 404  # unknown, as another account's
    assert client.get("/api/v1/generator/jobs/nope").status_code == 404


def test_cards_of_existing_decks_are_kept_back_and_a_path_cannot_leave_the_decks(client, service):
    client.post("/api/v1/generator/jobs", json={"reserve_decks": ["Fire.ydk", "Old/2020/Water.ydk"]})
    assert service.started[0][1]["reserve_decks"] == ["Fire.ydk", "Old/2020/Water.ydk"]
    for wrong in (["../config.json"], ["/etc/passwd.ydk"], ["Old/../../x.ydk"], ["notes.txt"]):
        assert client.post("/api/v1/generator/jobs", json={"reserve_decks": wrong}).status_code == 400, wrong
    assert len(service.started) == 1


def test_the_ownership_check_names_missing_copies(client, service):
    body = client.post("/api/v1/generator/check", json={"deck": {"main": [7622360]}}).json()
    assert body == {"collection_revision": 3, "fully_owned": False, "short": {"7622360": 1}, "ineligible": [], "checked": "2026-12-24T10:00:00"}


def test_wrong_settings_are_refused_before_anything_starts(client, service):
    for wrong in ({"main_size": 30}, {"count": 0}, {"effort": "forever"}, {"mechanics": {"states": {"link": "maybe"}}},
                  {"budget": -1}, {"unknown": 1}):
        assert client.post("/api/v1/generator/jobs", json=wrong).status_code == 422, wrong
    assert service.started == []


def test_the_choices_name_goals_efforts_mechanics_and_defaults(client):
    body = client.get("/api/v1/generator/choices").json()
    assert {"balanced", "synergy", "consistency"} <= {g["key"] for g in body["goals"]}
    assert [e["key"] for e in body["efforts"]] == ["fast", "balanced", "advanced", "expert"]
    assert {m["key"] for m in body["mechanics"] if m["can_require"]} == {"ritual", "fusion", "synchro", "xyz", "pendulum", "link"}
    assert body["defaults"]["main_size"] == 40 and body["defaults"]["count"] == 5


DATA = os.environ.get("OPENYUGI_ADVISOR_TEST_DATA") or ""


@pytest.mark.skipif(not os.path.isfile(os.path.join(DATA, "advisor", "index.json.gz")), reason="no advisor index (OPENYUGI_ADVISOR_TEST_DATA)")
def test_a_real_generation(monkeypatch):
    """With a real catalog and index: a fast generation runs in its worker and its answer fits the model of the API.
    (The API's test client brings a catalog of its own, so the service is asked directly.)"""
    import src.services.ygo_api as ygo_api
    from src.api.models_generator import GeneratorJob
    from src.services.advisor.runtime import index_sync
    from src.services.advisor.service import advisor_service

    monkeypatch.setattr(ygo_api, "DB_DIR", os.path.join(DATA, "db"))
    monkeypatch.setattr(advisor_service, "data_dir", DATA)
    monkeypatch.setattr(advisor_service, "dir", os.path.join(DATA, "advisor"))
    monkeypatch.setattr(generator, "_engine_installed", lambda: False)
    monkeypatch.setattr(index_sync, "ensure_collections_current", lambda: None, raising=False)
    ygo_api.ygo_service._cards_cache.pop("en", None)
    advisor_service.unload()

    async def go():
        await ygo_api.ygo_service.load_card_database("en")
        started = await generator.start({"ownership": "any", "count": 1, "effort": "fast", "time_budget": 20})
        for _ in range(240):
            found = await generator.job(started["id"])
            if found["status"] not in ("queued", "running"):
                return found
            await asyncio.sleep(0.5)
        return found

    body = GeneratorJob(**asyncio.run(go())).model_dump()
    assert body["status"] == "done", body
    deck = body["result"]["decks"][0]
    missing = [c for c in deck["main"] if str(c) not in body["cards"]]
    assert 40 <= len(deck["main"]) <= 60 and not missing, missing


@pytest.mark.skipif(not os.path.isfile(os.path.join(DATA, "advisor", "index.json.gz")), reason="no advisor index (OPENYUGI_ADVISOR_TEST_DATA)")
def test_a_proposal_tested_with_the_engine_gets_its_first_turns(monkeypatch):
    """With a real index and the duel engine: 200 opening hands and explored first turns, in the model of the API."""
    from tests.duel_scenario import engine_bundle

    if not engine_bundle():
        pytest.skip("no duel resource bundle")
    import src.services.ygo_api as ygo_api
    from src.api.models_generator import GeneratorHands
    from src.services.advisor.service import advisor_service

    monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(engine_bundle())))
    monkeypatch.setattr(ygo_api, "DB_DIR", os.path.join(DATA, "db"))
    monkeypatch.setattr(advisor_service, "data_dir", DATA)
    monkeypatch.setattr(advisor_service, "dir", os.path.join(DATA, "advisor"))
    advisor_service.unload()
    from tests.test_api_engine_hands import DECK

    body = GeneratorHands(**asyncio.run(generator.opening_hands({"main": DECK, "extra": []}, "balanced"))).model_dump()
    assert body["ok"] and body["hands"]["hands"] + body["hands"]["undetermined"] == 200, body
    assert body["lines_error"] is None, body["lines_error"]
    assert body["lines"]["passive"]["hands"] > 0 and body["lines"]["scope"].startswith("first turn")
