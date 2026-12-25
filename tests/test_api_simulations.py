"""/api/v1/simulations: own decks only, own jobs only, read does not mean write (multi-user and scopes)."""

import asyncio

import pytest

from src.api import common
from src.core import persistence as persistence_module
from src.core import user_scope
from src.services.strategy import sim_jobs, simulation
from tests.api_coverage_helpers import CARDS
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)


@pytest.fixture
def two(server, tmp_path, monkeypatch, request):  # noqa: F811
    monkeypatch.chdir(tmp_path)
    user_scope.forget_instances()
    request.addfinalizer(user_scope.forget_instances)
    monkeypatch.setattr(common, "persistence", persistence_module.persistence)

    async def catalog(language: str = "en"):
        return CARDS

    monkeypatch.setattr(common.ygo_service, "load_card_database", catalog)
    monkeypatch.setattr(sim_jobs, "simulation_jobs", sim_jobs.SimulationJobs())
    from src.api import routes_simulations
    monkeypatch.setattr(routes_simulations, "simulation_jobs", sim_jobs.simulation_jobs)
    loaded = []

    def load(name):
        loaded.append((user_scope.current_user_id(), name))
        if name == "missing.ydk":
            raise sim_jobs.SimulationRefused(f"No such deck: {name}")
        return {"name": name, "main": [1] * 40, "extra": []}
    monkeypatch.setattr(sim_jobs, "_load_own_deck", load)

    async def fake(deck, opponents, **kw):
        await asyncio.sleep(0)
        return {"played": 2, "planned": 2, "stopped": False, "wins": 1, "losses": 1, "draws": 0, "errors": 0,
                "win_rate": 0.5, "interval": [0.09, 0.91], "opponents": [], "seconds": 0.1}
    monkeypatch.setattr(simulation, "simulate", fake)
    admin = server.browser()
    made = admin.post("/api/v1/users", json={"username": "alex", "password": "alex-password"}, headers=WEB).json()
    alex = server.browser(signed_in=False)
    assert alex.post("/api/v1/session", json={"username": "alex", "password": "alex-password"}, headers=WEB).status_code == 200
    return admin, alex, made["id"], loaded


def start(client, **more):
    return client.post("/api/v1/simulations", json={"deck": "Mine.ydk", "opponents": ["Theirs.ydk"], **more}, headers=WEB)


def test_a_simulation_is_seen_only_by_its_account_even_by_an_administrator(two):
    admin, alex, alex_id, loaded = two
    answer = start(alex)
    assert answer.status_code == 202
    job = answer.json()
    assert loaded == [(alex_id, "Mine.ydk"), (alex_id, "Theirs.ydk")]  # its own library, nobody else's
    assert alex.get(f"/api/v1/simulations/{job['id']}").status_code == 200
    for client in (admin,):
        assert client.get(f"/api/v1/simulations/{job['id']}").status_code == 404
        assert client.get("/api/v1/simulations").json() == []
        assert client.delete(f"/api/v1/simulations/{job['id']}", headers=WEB).status_code == 404
    never = admin.get("/api/v1/simulations/0123456789abcdef").json()
    assert admin.get(f"/api/v1/simulations/{job['id']}").json() == never  # the same answer as for an id that never was


def test_read_may_look_but_not_start(server, two):  # noqa: F811
    admin, *_ = two
    read = server.bearer("read")
    assert server.browser(signed_in=False).post("/api/v1/simulations", json={"deck": "Mine.ydk", "opponents": ["T.ydk"]},
                                                 headers=read).status_code == 403
    assert server.browser(signed_in=False).get("/api/v1/simulations", headers=read).status_code == 200
    assert server.browser(signed_in=False).post("/api/v1/simulations", json={"deck": "Mine.ydk", "opponents": ["T.ydk"]},
                                                 headers=server.bearer("write")).status_code == 202


def test_wrong_requests_are_refused(two):
    admin, alex, *_ = two
    assert start(alex, opponents=["missing.ydk"]).status_code == 400
    assert start(alex, seeds=0).status_code == 422 and start(alex, level="godlike").status_code == 422
    assert start(alex, opponents=[f"d{i}.ydk" for i in range(6)]).status_code == 422
    assert alex.post("/api/v1/simulations", json={"deck": "Mine.ydk", "opponents": ["T.ydk"], "owner": "someone"},
                     headers=WEB).status_code == 422  # nobody names the account: it is the request's
