"""Budgets, the independent validator, engine-score objectives and the adoption rule of the
iterative optimisation (no engine needed)."""
import asyncio

import numpy as np

from src.services.generator import engine_lines
from src.services.generator.budgets import BUDGETS, budget_for, labels
from src.services.generator.validate import validate_deck


def test_budgets_and_custom_limits():
    assert set(labels()) == {"fast", "balanced", "advanced", "expert", "custom"}
    assert budget_for("deep")["name"] == "advanced"                    # old setting keeps working
    assert budget_for("fast")["lines"] is None and budget_for("expert")["rounds"] == 3
    c = budget_for("custom", {"time": 99999, "hands": 1, "beam": 9, "depth": 3, "rounds": 2})
    assert c["time"] == 1800 and c["lines"]["hands"] == 4 and c["lines"]["beam"] == 6 and c["rounds"] == 2
    assert BUDGETS["balanced"]["time"] <= 30 and BUDGETS["fast"]["time"] <= 10


class _Ix:
    """Tiny index stand-in: 1 Effect monster, 1 Synchro, 1 spell."""
    def __init__(self):
        from src.services.advisor import vocab as V
        self.ids = np.array([1, 2, 3])
        self.names = ["Mon", "Syn", "Spell"]
        self.kind = np.array([V.MONSTER | V.EFFECT, V.MONSTER | V.SYNCHRO | V.EFFECT, 0])

    def idx(self, cid):
        return {1: 0, 2: 1, 3: 2}.get(int(cid))


def test_independent_validator_catches_every_violation():
    ix = _Ix()
    ok = {"main": [1] * 3 + [3] * 3 + [1] * 0, "extra": [2]}
    ok["main"] = [1, 1, 1, 3, 3, 3] * 6 + [1, 3, 1, 3]
    req = {"owned": {"1": 30, "2": 3, "3": 30}, "eligible": None, "banlist": {}}
    probs = validate_deck(ix, {"main": [1, 1, 1, 3, 3, 3] + [1] * 34, "extra": [2]}, req)
    assert any("copies, banlist allows 3" in p for p in probs)
    probs = validate_deck(ix, {"main": [1] * 3 + [3] * 3 + [3] * 34, "extra": [2]},
                          {**req, "owned": {"1": 3, "2": 1, "3": 3}})
    assert any("owned" in p for p in probs)
    probs = validate_deck(ix, {"main": [1] * 3 + [3] * 3, "extra": [2]}, {**req, "eligible": [1, 3]})
    assert any("historical card pool" in p for p in probs)
    probs = validate_deck(ix, {"main": [2] * 3, "extra": [1]}, req)
    assert any("Extra Deck monster in the Main Deck" in p for p in probs) and any("not an Extra" in p for p in probs)
    probs = validate_deck(ix, {"main": [1] * 3, "extra": [2]},
                          {**req, "mechanics": {"states": {"synchro": "forbidden"}}})
    assert any("forbidden classification" in p for p in probs)
    probs = validate_deck(ix, {"main": [1] * 3, "extra": [2]}, {**req, "mechanics": {"extra_deck": "none"}})
    assert any("Extra Deck must be empty" in p for p in probs)
    probs = validate_deck(ix, {"main": [1] * 3, "extra": [2]}, {**req, "banlist": {"1": "Limited"}})
    assert any("banlist allows 1" in p for p in probs)


def _summary(boss, inter=0.5, dmg=0.0, hands=20, usage=None, level=None, jitter=0.3):
    p = {"hands": hands, "boss_rate": boss, "extra_avg": boss, "monsters_avg": 1.0, "interaction_avg": inter,
         "searched_avg": 0.5, "damage_avg": dmg}
    level = boss * 5 if level is None else level
    m = {"passive": p, "interrupt": dict(p, boss_rate=boss / 2), "recovery_boss_rate": boss / 2,
         "card_usage": usage or {},
         "hand_scores": {str(k): level + jitter * ((k * 7) % 5 - 2) / 2 for k in range(hands)}}
    return m


def test_goal_specific_engine_scores_and_dead_card_detection():
    combo, control = _summary(0.9, inter=0.1), _summary(0.2, inter=2.5)
    assert engine_lines.engine_score(combo, "combo") > engine_lines.engine_score(control, "combo")
    assert engine_lines.engine_score(control, "control") > engine_lines.engine_score(combo, "control")
    burn = _summary(0.1, dmg=2500)
    assert engine_lines.engine_score(burn, "burn") > engine_lines.engine_score(burn, "balanced")
    s = {"card_usage": {"5": {"drawn": 6, "used": 0}, "6": {"drawn": 6, "used": 2}, "7": {"drawn": 1, "used": 0},
                        "8": {"drawn": 5, "used": 0}}}
    assert engine_lines.dead_in_lines(s, interaction=[8]) == [5]      # held interaction is not dead


def test_iterative_optimisation_keeps_better_variants_only_and_explains_changes(monkeypatch):
    from src.services.generator.service import GeneratorService, Job

    class Adv:
        _index = None

    svc = GeneratorService(sync=None, advisor_service=Adv(), edition_service=None, config_get=lambda k, d=None: d)
    orig = {"id": "gen-1", "name": "A", "strategy_key": "arch:A", "main": [1] * 3 + [3] * 37, "extra": [2],
            "quality": {"quality": 70}, "card_relevance": {"1": "core", "3": "support"},
            "explanation": {"cards": []}}
    orig["engine"] = {"lines": dict(_summary(0.3, usage={"3": {"drawn": 8, "used": 0}}), engine_score=1.0)}
    better = dict(orig, main=[1] * 3 + [4] * 37, explanation={"cards": [{"card_id": 4, "reason": "searched by Mon"}]})
    worse = dict(orig, main=[1] * 3 + [5] * 37)
    calls = {"n": 0}

    async def fake_worker(job, req, timeout):
        calls["n"] += 1
        assert req["only_strategy"] == "arch:A" and 3 in req["avoid"] and 1 not in req["avoid"]   # core 1 kept
        return {"decks": [better if calls["n"] == 1 else worse]}

    async def fake_lines(d, lines, seed, deadline):
        is_better = d["main"] == better["main"]
        usage = {"4": {"drawn": 8, "used": 0}} if is_better else {}
        summ = dict(_summary(0.6 if is_better else 0.2, usage=usage), engine_score=1.3 if is_better else 0.8)
        d.setdefault("engine", {})["lines"] = summ
        seen_seeds.add(seed)
        return summ
    seen_seeds = set()

    svc._worker, svc._lines = fake_worker, fake_lines
    svc._roles = lambda d: {"starter": set(), "interaction": set(), "payoff": {2}}
    svc._diff = GeneratorService._diff.__get__(svc)
    import src.services.generator.service as S
    monkeypatch.setattr(S, "validate_deck", lambda ix, d, req: [])
    svc.advisor._index = type("I", (), {"idx": staticmethod(lambda c: None), "names": []})()
    res = {"decks": [orig]}
    job = Job("j", "generate", {})
    asyncio.run(svc._improve(job, {"seed": 1, "time_budget": 10, "avoid": []}, res,
                             {"lines": {"hands": 20, "beam": 3, "depth": 6, "decks": 1}, "rounds": 2},
                             deadline=1e18))
    final = res["decks"][0]
    assert final is better and final["id"] == "gen-1"
    o = final["optimization"]
    assert o["original"]["main"] == orig["main"] and o["optimized"]["main"] == better["main"]
    assert o["improvement"]["engine_score"] > 0 and o["confidence"] in ("high", "moderate", "low")
    removed = [c for c in o["changes"] if c["card_id"] == 3][0]
    assert removed["from"] == 37 and removed["to"] == 0 and "used by none" in removed["reason"]
    added = [c for c in o["changes"] if c["card_id"] == 4][0]
    assert added["reason"] == "searched by Mon"
    # round 2 produced a worse variant: it was measured and rejected
    assert [e["accepted"] for e in res["optimization_log"]] == [True, False]
    # adoption needed a paired advantage on the optimisation hands and a confirmation on independent hands
    first = res["optimization_log"][0]
    assert first["paired"]["t"] >= 1.5 and first["confirmation"]["gain"] > 0
    assert len(seen_seeds) >= 2 and o["confirmation"]["note"].startswith("independent")


def test_noise_level_gains_are_not_adopted(monkeypatch):
    """A variant that is better only by noise on the optimisation hands is rejected."""
    from src.services.generator.service import GeneratorService, Job

    class Adv:
        _index = None
    svc = GeneratorService(sync=None, advisor_service=Adv(), edition_service=None, config_get=lambda k, d=None: d)
    orig = {"id": "gen-1", "name": "A", "strategy_key": "arch:A", "main": [1] * 40, "extra": [], "quality": {"quality": 70},
            "card_relevance": {}, "explanation": {"cards": []}}
    orig["engine"] = {"lines": dict(_summary(0.3, usage={"1": {"drawn": 8, "used": 0}}, level=1.0, jitter=2.0),
                                    engine_score=1.0)}
    noisy = dict(orig, main=[2] * 40)

    async def fake_worker(job, req, timeout):
        return {"decks": [noisy]}

    async def fake_lines(d, lines, seed, deadline):
        # +0.05 average with large per-hand noise in the opposite direction on half the hands
        s = _summary(0.32, level=1.05, jitter=4.0)
        d.setdefault("engine", {})["lines"] = dict(s, engine_score=1.05)
        return d["engine"]["lines"]
    svc._worker, svc._lines = fake_worker, fake_lines
    svc._roles = lambda d: {"starter": set(), "interaction": set(), "payoff": set()}
    import src.services.generator.service as S
    monkeypatch.setattr(S, "validate_deck", lambda ix, d, req: [])
    svc.advisor._index = type("I", (), {"idx": staticmethod(lambda c: None), "names": []})()
    res = {"decks": [orig]}
    asyncio.run(svc._improve(Job("j", "generate", {}), {"seed": 1, "time_budget": 10, "avoid": []}, res,
                             {"lines": {"hands": 20, "beam": 3, "depth": 6, "decks": 1}, "rounds": 1}, deadline=1e18))
    assert res["decks"][0] is orig and not res["optimization_log"][0]["accepted"]
