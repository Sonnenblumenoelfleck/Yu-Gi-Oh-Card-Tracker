"""The Deck Generator's simulated duels (roadmap phase C): measured, bounded, never a claim beyond the measurement."""

import asyncio
import time
from types import SimpleNamespace

from src.services.generator import service as generator_service
from src.services.generator.budgets import budget_for
from src.services.strategy import simulation


def deck(n, name):
    return {"id": name, "name": name, "main": [n] * 40, "extra": [], "strategy_key": "s"}


def job(**more):
    return SimpleNamespace(status="running", owner="a" * 32, settings=more.get("settings", {}), stage="", message="")


def service():
    return generator_service.GeneratorService.__new__(generator_service.GeneratorService)


def test_only_expert_and_custom_budgets_play_duels():
    assert budget_for("fast").get("duels") is None and budget_for("advanced").get("duels") is None
    assert budget_for("expert")["duels"]["level"] == "easy" and budget_for("expert")["duels"]["head_to_head"] > 0
    custom = budget_for("custom", {"duel_seeds": 99, "head_to_head": 2})
    assert custom["duels"]["seeds"] == 10 and custom["duels"]["head_to_head"] == 2  # clamped
    assert budget_for("custom", {}).get("duels") is None


def test_the_proposals_play_each_other_and_their_results_carry_the_interval(monkeypatch):
    calls = []

    async def fake(d, opponents, **kw):
        calls.append((d["name"], [o["name"] for o in opponents], kw["level"], kw["owner"]))
        return {"played": 4, "planned": 4, "stopped": False, "wins": 3, "losses": 1, "draws": 0, "win_rate": 0.75,
                "interval": simulation.wilson(3, 4), "level": kw["level"], "opponents": [], "seconds": 1.0}
    monkeypatch.setattr(simulation, "simulate", fake)
    res = {"decks": [deck(1, "A"), deck(2, "B"), deck(3, "C")]}
    asyncio.run(service()._duels(job(), res, {"seeds": 1, "decks": 2, "opponents": 2, "level": "easy"}, 1, time.time() + 60))
    assert calls == [("A", ["B", "C"], "easy", "a" * 32), ("B", ["A", "C"], "easy", "a" * 32)]
    measured = res["decks"][0]["engine"]["duels"]
    assert measured["win_rate"] == 0.75 and measured["interval"][0] < 0.5  # four duels prove little, and it says so
    assert "duels" not in res["decks"][2].get("engine", {})


def test_a_cancelled_job_stops_its_duels(monkeypatch):
    seen = []

    async def fake(d, opponents, **kw):
        seen.append(kw["stop"]())
        return {"played": 0, "planned": 4, "stopped": True}
    monkeypatch.setattr(simulation, "simulate", fake)
    j = job()
    j.status = "cancelled"
    res = {"decks": [deck(1, "A"), deck(2, "B")]}
    asyncio.run(service()._duels(j, res, {"seeds": 1, "decks": 2, "opponents": 1}, 1, time.time() + 60))
    assert seen == []  # nothing started once the job was cancelled


def test_the_direct_comparison_reports_what_it_measured(monkeypatch):
    async def fake(d, opponents, **kw):
        assert d["name"] == "candidate" and opponents[0]["name"] == "current" and kw["seeds"] == 3
        return {"played": 6, "planned": 6, "stopped": False, "wins": 2, "losses": 4, "draws": 0, "win_rate": 0.333,
                "interval": simulation.wilson(2, 6)}
    monkeypatch.setattr(simulation, "simulate", fake)
    out = asyncio.run(service()._head_to_head(job(), deck(1, "cand"), deck(2, "best"), 3, 1, time.time() + 60))
    assert out["wins"] == 2 and out["losses"] == 4  # the caller keeps the current deck: it lost


def test_the_users_own_decks_come_first_in_the_gauntlet(monkeypatch):
    from src.services.duel import decks as duel_decks
    loaded = []

    def load(name, group="main"):
        loaded.append(name)
        if name == "gone.ydk":
            raise FileNotFoundError(name)
        return SimpleNamespace(name="Mine", main=[9] * 40, extra=[])
    monkeypatch.setattr(duel_decks, "load_saved_deck", load)
    a, b = deck(1, "A"), deck(2, "B")
    out = service()._gauntlet({"gauntlet": ["mine.ydk", "gone.ydk"]}, a, [a, b], 3)
    assert [o["name"] for o in out] == ["Mine", "B"] and loaded == ["mine.ydk", "gone.ydk"]
