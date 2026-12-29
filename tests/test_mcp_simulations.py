"""deck_simulate: the four simulation routes as one MCP tool (the tool list is read by every assistant session)."""

import asyncio

import pytest

from src.api import routes_simulations
from src.services.strategy import sim_jobs, simulation
from tests.test_mcp_server import _call, _data, _error, app_env, run  # noqa: F401  (fixture)


@pytest.fixture
def sims(app_env, monkeypatch):  # noqa: F811
    jobs = sim_jobs.SimulationJobs()
    monkeypatch.setattr(sim_jobs, "simulation_jobs", jobs)
    monkeypatch.setattr(routes_simulations, "simulation_jobs", jobs)
    loaded = []

    def load(name):
        loaded.append(name)
        if name == "missing.ydk":
            raise sim_jobs.SimulationRefused(f"No such deck: {name}")
        return {"name": name, "main": [1] * 40, "extra": []}

    monkeypatch.setattr(sim_jobs, "_load_own_deck", load)

    async def slow(deck, opponents, **kw):  # runs until stopped, so that status and stop can be seen
        while True:
            await asyncio.sleep(0.01)

    monkeypatch.setattr(simulation, "simulate", slow)
    app_env.loaded = loaded
    return app_env


def test_start_status_and_stop_through_one_tool(sims):
    async def story():
        started = _data(await _call(sims.api("write"), "deck_simulate", {
            "action": "start", "deck": "Mine.ydk", "opponents": ["Theirs.ydk"], "seeds": 3, "level": "normal"}))
        job = started["simulation"]
        assert started["ok"] and job["id"] in started["changed"] and "deck_simulate stop" in started["undo"]
        assert (job["deck"], job["opponents"], job["seeds"], job["level"]) == ("Mine.ydk", ["Theirs.ydk"], 3, "normal")
        assert sims.loaded == ["Mine.ydk", "Theirs.ydk"]
        one = _data(await _call(sims.api("read"), "deck_simulate", {"action": "status", "id": job["id"]}))
        assert one["id"] == job["id"] and one["status"] in ("queued", "running")
        listed = _data(await _call(sims.api("read"), "deck_simulate", {"action": "status"}))
        assert [j["id"] for j in listed] == [job["id"]]
        stopped = _data(await _call(sims.api("write"), "deck_simulate", {"action": "stop", "id": job["id"]}))
        assert stopped["ok"] and "result so far stays" in stopped["changed"]

    run(story())


def test_what_is_missing_or_refused_is_said(sims):
    async def story():
        write = sims.api("write")
        assert "start needs deck and opponents" in _error(await _call(write, "deck_simulate", {"action": "start", "deck": "Mine.ydk"}))
        assert "stop needs id" in _error(await _call(write, "deck_simulate", {"action": "stop"}))
        assert "No such deck: missing.ydk" in _error(await _call(write, "deck_simulate", {
            "action": "start", "deck": "missing.ydk", "opponents": ["Theirs.ydk"]}))
        assert "No such simulation" in _error(await _call(sims.api("read"), "deck_simulate", {"action": "status", "id": "0123456789abcdef"}))
        # A read key may look, but starting costs the server time: it needs write.
        assert "write" in _error(await _call(sims.api("read"), "deck_simulate", {
            "action": "start", "deck": "Mine.ydk", "opponents": ["Theirs.ydk"]}))

    run(story())
