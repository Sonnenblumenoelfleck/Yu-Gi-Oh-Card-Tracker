"""Engine duels on /api/v1/engine-duels: setup, seats by token, the board in upstream's shape, decisions, history.
The engine part needs a duel resource bundle and is skipped without one (see tests/duel_scenario.py)."""

import asyncio
import os

import pytest

from tests.api_coverage_helpers import build_env, client, env  # noqa: F401
from tests.duel_scenario import ELF, POT_OF_GREED, engine_bundle, requires_engine

from src.api.models_engine_duels import EngineDuelView
from src.services.duel import requests as duels


def test_without_the_engine_the_setup_says_so_and_nothing_starts(client, monkeypatch):
    monkeypatch.setattr(duels, "current_bundle", lambda: None)
    body = client.get("/api/v1/engine-duels/setup").json()
    assert body["installed"] is False and {"tcg", "unrestricted"} <= {f["key"] for f in body["formats"]}
    assert [m["key"] for m in body["modes"]] == ["auto", "solo", "ai"]
    answer = client.post("/api/v1/engine-duels", json={"mode": "solo", "deck": "A.ydk", "deck2": "B.ydk"})
    assert answer.status_code == 400 and "not installed" in answer.json()["detail"]


def test_wrong_requests_are_refused(client):
    for wrong in ({"mode": "online", "deck": "A.ydk", "deck2": "B.ydk"}, {"mode": "solo", "deck": "A.ydk"},
                  {"mode": "solo", "deck": "A.ydk", "deck2": "B.ydk", "first": "never"}):
        assert client.post("/api/v1/engine-duels", json=wrong).status_code == 422, wrong
    assert client.get("/api/v1/engine-duels/nope", params={"token": "x" * 10}).status_code == 404
    assert client.post("/api/v1/engine-duels/nope/choice", json={"token": "x" * 10, "seq": 1, "choice": {"bogus": 1}}).status_code == 422


def test_a_deck_outside_the_decks_is_refused(client, monkeypatch):
    monkeypatch.setattr(duels, "current_bundle", lambda: "/bundle")
    for wrong in ("../config.json", "x/../../y.ydk", "notes.txt"):
        answer = client.post("/api/v1/engine-duels/check", json={"format": "tcg", "decks": [wrong]})
        assert answer.status_code == 400 and "Not a deck" in answer.json()["detail"], wrong


@pytest.fixture
def engine(env, tmp_path, monkeypatch):
    if not engine_bundle():
        pytest.skip("no duel resource bundle")
    monkeypatch.setenv("OPENYUGI_DUEL_HISTORY_DIR", str(tmp_path / "duels"))
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(engine_bundle())))
    monkeypatch.setattr("src.core.persistence.persistence", env.pm)  # the duel engine reads saved decks there
    from src.core.models import Deck

    env.pm.save_deck(Deck(name="Pots", main=[POT_OF_GREED] * 40), "Pots.ydk")
    env.pm.save_deck(Deck(name="Elves", main=[ELF] * 40), "Elves.ydk")
    return env


def _wait(client, path, token, until, tries=200):
    for _ in range(tries):
        view = client.get(path, params={"token": token}).json()
        if until(view):
            return view
        asyncio.run(asyncio.sleep(0.05))
    raise AssertionError(f"not reached: {view['panel']}")


@requires_engine
def test_a_solo_duel_is_played_through_the_api(client, engine):
    started = client.post("/api/v1/engine-duels", json={"mode": "solo", "format": "unrestricted", "deck": "Pots.ydk", "deck2": "Elves.ydk", "first": "me", "seed": "7"})
    assert started.status_code == 201, started.text
    duel, token = started.json()["id"], started.json()["token"]
    path = f"/api/v1/engine-duels/{duel}"
    try:
        view = _wait(client, path, token, lambda v: (v["panel"]["prompt"] or {}).get("type") == "idle")
        EngineDuelView(**view)
        assert view["board"]["p1"]["lp"] == 8000 and len(view["board"]["p1"]["hand"]) == 5
        assert all(card["kind"] == "hidden" for card in view["board"]["p2"]["hand"])  # the other hand stays hidden
        prompt = view["panel"]["prompt"]
        assert any(a["label"] == "End Turn" for a in prompt["actions"])
        pot = next(a for a in prompt["actions"] if a["label"].startswith("Activate: Pot of Greed"))
        assert client.post(f"{path}/choice", json={"token": token, "seq": prompt["seq"], "choice": pot["choice"]}).status_code == 204

        def next_idle(v):
            current = v["panel"]["prompt"]
            if current and current["type"] != "idle":  # a chain window or a zone: the first offer
                pick = next((a for a in current["actions"] if a["choice"].get("pass")), current["actions"][0] if current["actions"] else None)
                if pick:
                    client.post(f"{path}/choice", json={"token": token, "seq": current["seq"], "choice": pick["choice"]})
                return False
            return bool(current) and current["seq"] != prompt["seq"]

        view = _wait(client, path, token, next_idle)
        assert len(view["board"]["p1"]["hand"]) == 6  # drew two; the Pot itself left the hand
        assert any("Pot of Greed" in line["text"] for line in view["log"])
        assert client.post(f"{path}/choice", json={"token": token, "seq": prompt["seq"], "choice": {"action": "end"}}).status_code == 400  # stale
        assert client.get(path, params={"token": "someone-elses-token"}).status_code == 403
        assert client.post(f"{path}/surrender", json={"token": token}).status_code == 204
        view = _wait(client, path, token, lambda v: v["panel"]["status"] == "finished")
        assert view["panel"]["result"]["winner"] == "Dummy"
        rows = client.get("/api/v1/engine-duels/history").json()["duels"]
        assert rows and rows[0]["id"] == duel
    finally:
        client.post(f"{path}/surrender", json={"token": token})
