"""Whole simulated duels as one shared service: results with their uncertainty, progress, stopping, limits."""

import asyncio

from src.services.strategy import simulation

DECK = {"name": "Mine", "main": [1] * 40, "extra": []}
OPPONENTS = [{"name": "One", "main": [2] * 40}, {"name": "Two", "main": [3] * 40}]


def fake(results):
    calls = []

    async def play(deck_a, deck_b, kind_a, kind_b, seed, first, **kw):
        calls.append((deck_b["name"], seed, first, kind_a, kind_b, kw.get("owner")))
        await asyncio.sleep(0)
        return {"winner": results(deck_b["name"], seed, first), "turns": 10 + seed, "stopped": False}
    return play, calls


def test_every_seed_is_played_from_both_sides_and_reported_with_its_interval():
    play, calls = fake(lambda name, seed, first: 0 if name == "One" else (1 if first else None))
    report = asyncio.run(simulation.simulate(DECK, OPPONENTS, seeds=3, level="easy", owner="a" * 32, play_fn=play))
    assert report["planned"] == report["played"] == 12 and len(calls) == 12
    assert {(c[1], c[2]) for c in calls if c[0] == "One"} == {(s, f) for s in (1, 2, 3) for f in (0, 1)}
    one, two = report["opponents"]
    assert (one["wins"], one["losses"], one["draws"]) == (6, 0, 0) and one["win_rate"] == 1.0
    assert (two["wins"], two["losses"], two["draws"]) == (0, 3, 3)
    assert one["interval"][0] < 1.0 and one["interval"][1] == 1.0  # six duels are no certainty
    assert all(c[3] == c[4] == "strategic-easy" and c[5] == "a" * 32 for c in calls)


def test_a_stopped_simulation_returns_what_it_measured():
    seen = []
    play, calls = fake(lambda *a: 0)
    report = asyncio.run(simulation.simulate(DECK, OPPONENTS, seeds=5, play_fn=play, on_progress=seen.append,
                                             stop=lambda: len(seen) >= 3))
    assert report["stopped"] and report["played"] == 3 and report["wins"] == 3
    assert seen[-1] == {"played": 3, "planned": 20}


def test_a_failing_duel_is_counted_and_the_rest_goes_on():
    async def play(deck_a, deck_b, *a, **kw):
        if deck_b["name"] == "One":
            raise RuntimeError("engine gone")
        return {"winner": 0, "turns": 5, "stopped": False}
    report = asyncio.run(simulation.simulate(DECK, OPPONENTS, seeds=1, play_fn=play))
    assert report["errors"] == 2 and report["opponents"][1]["wins"] == 2


def test_too_many_duels_are_refused():
    import pytest
    with pytest.raises(ValueError):
        asyncio.run(simulation.simulate(DECK, OPPONENTS * 50, seeds=3, play_fn=fake(lambda *a: 0)[0]))


def test_wilson_intervals():
    assert simulation.wilson(0, 0) == [0.0, 1.0]
    low, high = simulation.wilson(50, 100)
    assert 0.39 < low < 0.41 and 0.59 < high < 0.61
