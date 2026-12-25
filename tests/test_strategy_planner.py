# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""The engine's planner: legal lines only, within its budget, from the player's knowledge (needs the engine)."""

import random
import time

from duel_service.strategy.determinize import LP_OFFSET, ME, OPP, Placeholders, build
from duel_service.strategy.planner import Search, plan
from src.services.strategy.profile import weights_for
from tests.duel_scenario import BEWD, ELF, GIANT_SOLDIER, MIRROR_FORCE, MONSTER_REBORN, RAIGEKI, requires_engine, shared_engine

BUDGET = {"beam": 3, "depth": 10, "branch": 10, "sub": 2, "worlds": 2, "seconds": 3.0, "nodes": 400, "caution": 0.0}


def knowledge(hand, grave=(), my_monsters=(), opp_monsters=(), opp_sets=0, opp_lp=8000, phase="main1", opp_hand=3):
    mz = [None] * 7
    for seq, code in my_monsters:
        mz[seq] = {"code": code, "pos": 1}
    omz = [None] * 7
    for seq, code, pos in opp_monsters:
        omz[seq] = {"code": code, "pos": pos}
    osz = [None] * 8
    for seq in range(opp_sets):
        osz[seq] = {"code": 0, "pos": 0xA}
    return {"phase": phase, "turn": 3,
            "me": {"lp": 8000, "hand": list(hand), "mzone": mz, "szone": [None] * 8, "grave": list(grave), "removed": [],
                   "deck": [ELF] * 10, "deck_count": 10, "extra": [], "normal_summon_used": False},
            "opp": {"lp": opp_lp, "mzone": omz, "szone": osz, "grave": [], "removed": [], "hand_count": opp_hand,
                    "deck_count": 30, "extra_count": 0, "extra_faceup": [], "seen": []}}


def run(k, budget=BUDGET, profile="beatdown", seed=1):
    e = shared_engine()
    return plan(e["lib"], e["cards"], e["scripts"], e["strings"],
                {"knowledge": k, "budget": budget, "weights": weights_for(profile), "roles": {}, "seed": seed})


def main_actions(line):
    return [(s["action"], s.get("card", [None, None, None])[2]) for s in line if s["type"] in ("idle", "battle")]


@requires_engine
def test_it_finds_the_line_that_clears_the_field_revives_and_attacks():
    k = knowledge([RAIGEKI, MONSTER_REBORN], grave=[BEWD], my_monsters=[(2, GIANT_SOLDIER)], opp_monsters=[(1, ELF, 1), (3, 0, 8)])
    res = run(k)
    assert res["found"]
    acts = main_actions(res["line"])
    assert ("activate", RAIGEKI) in acts and ("activate", MONSTER_REBORN) in acts
    assert sum(1 for a, _ in acts if a == "attack") == 2  # Blue-Eyes and the Giant Soldier, directly


@requires_engine
def test_it_does_not_attack_into_a_stronger_monster():
    k = knowledge([], my_monsters=[(2, ELF)], opp_monsters=[(1, BEWD, 1)])
    res = run(k)
    assert res["found"]
    assert not any(a == "attack" for a, _ in main_actions(res["line"]))


@requires_engine
def test_it_takes_lethal_when_there_is_one():
    k = knowledge([], my_monsters=[(0, BEWD)], opp_lp=2500, opp_hand=0)
    res = run(k)
    assert res["found"] and res["value"] >= 999  # the duel won


@requires_engine
def test_the_budget_ends_the_search():
    k = knowledge([RAIGEKI, MONSTER_REBORN], grave=[BEWD], my_monsters=[(2, GIANT_SOLDIER)], opp_monsters=[(1, ELF, 1)])
    small = dict(BUDGET, nodes=15, seconds=0.5, worlds=1)
    t0 = time.perf_counter()
    res = run(k, small)
    assert time.perf_counter() - t0 < 2.0 and res["nodes"] <= 15 + 12  # a node's leaves finish after the limit is reached


@requires_engine
def test_it_plans_from_the_battle_phase_when_the_real_duel_is_there():
    k = knowledge([RAIGEKI], my_monsters=[(2, GIANT_SOLDIER)], phase="battle")
    res = run(k)
    assert res["found"] and res["first"]["type"] == "battle"


@requires_engine
def test_unknown_opponent_cards_become_placeholders_and_known_ones_stay():
    e = shared_engine()
    holder = Placeholders(e["cards"])
    k = knowledge([RAIGEKI], my_monsters=[(2, GIANT_SOLDIER)], opp_monsters=[(1, ELF, 1), (3, 0, 8)], opp_sets=2, opp_hand=4)
    config, planted = build(k, holder, e["cards"], random.Random(3), 1.0)
    setup = config["setup"]
    mine = sorted((s["location"], s["code"]) for s in setup if s["player"] == ME)
    assert mine == [("hand", RAIGEKI), ("mzone", GIANT_SOLDIER)]
    theirs = [s for s in setup if s["player"] == OPP]
    assert {"player": OPP, "code": ELF, "location": "mzone", "seq": 1, "pos": 1} in theirs
    hidden_monster = next(s for s in theirs if s["location"] == "mzone" and s["seq"] == 3)
    assert hidden_monster["code"] in holder.vanilla.values() and hidden_monster["pos"] == 8
    assert len([s for s in theirs if s["location"] == "hand"]) == 4
    assert planted <= holder.planted() and planted  # with full caution, risks are planted (traps, hand traps)
    assert config["lps"] == [8000 + LP_OFFSET, 8000 + LP_OFFSET] and config["hand"] == 0 and config["draw"] == 0


@requires_engine
def test_a_planted_trap_makes_it_careful_with_its_attackers():
    """With a likely Mirror Force on the other side the plan counts the risk; with none it just attacks."""
    k = knowledge([], my_monsters=[(0, GIANT_SOLDIER), (1, ELF)], opp_sets=1, opp_lp=8000, opp_hand=0)
    careless = run(k, dict(BUDGET, caution=0.0))
    careful = run(k, dict(BUDGET, caution=0.5, worlds=3))
    assert careless["found"] and careful["found"]
    assert careful["value"] <= careless["value"]


@requires_engine
def test_every_first_decision_is_legal_in_the_built_duel():
    e = shared_engine()
    holder = Placeholders(e["cards"])
    rng = random.Random(7)
    for seed in range(4):
        k = knowledge([RAIGEKI, MONSTER_REBORN, MIRROR_FORCE], grave=[BEWD], my_monsters=[(2, GIANT_SOLDIER)],
                      opp_monsters=[(1, ELF, 1)], opp_sets=1)
        res = run(k, seed=seed)
        config, planted = build(k, holder, e["cards"], rng, 0.0)
        s = Search((e["lib"], e["cards"], e["scripts"], e["strings"]), config, planted, weights_for("beatdown"), {}, BUDGET,
                   time.perf_counter() + 5, False, planted)
        runner, status = s.to_start()
        p = runner.prompt
        offered = [(a, c.get("code")) for key, a in (("activatable", "activate"), ("summonable", "summon"),
                                                       ("spsummonable", "spsummon"), ("ssetable", "sset"), ("msetable", "mset"))
                   for c in p.get(key) or []]
        first = res["first"]
        runner.close()
        assert first["action"] in ("battle", "end") or (first["action"], first["card"][2]) in offered


@requires_engine
def test_damage_of_phases_already_over_in_the_real_duel_does_not_end_the_plan():
    """Lava Golem burns its controller in each standby phase. The built duel goes through one the real duel has
    already had; with 500 LP that used to end it before the first decision (seen with the burn deck)."""
    e = shared_engine()
    golem = next(r.code for r in e["cards"].iter_all() if r.name == "Lava Golem" and not r.alias)
    k = knowledge([], my_monsters=[(0, golem)], opp_lp=1000, opp_hand=0)
    k["me"]["lp"] = 500
    res = run(k)
    assert res["found"] and res["value"] >= 999  # Lava Golem (3000) attacks directly: the duel is won


@requires_engine
def test_with_the_reply_turn_a_monster_that_would_be_attacked_goes_into_defense():
    """Giant Soldier of Stone (1300/2000) against Vorse Raider (1900): judged at the end of its own turn, attack
    position counts more (1300 against half of 2000); with the opponent's turn played, Vorse Raider attacks, and
    in defense the Soldier survives while the attacker takes the damage."""
    vorse = next(r.code for r in shared_engine()["cards"].iter_all() if r.name == "Vorse Raider" and not r.alias)
    k = knowledge([], my_monsters=[(2, GIANT_SOLDIER)], opp_monsters=[(1, vorse, 1)], opp_hand=0)
    without = main_actions(run(k, dict(BUDGET, reply=False, worlds=1))["line"])
    with_reply = main_actions(run(k, dict(BUDGET, reply=True, worlds=1))["line"])
    assert not any(a == "repos" for a, _ in without), without
    assert any(a == "repos" for a, _ in with_reply), with_reply


def test_a_harmful_selection_names_the_opponents_cards_first():
    from duel_service.strategy.planner import default_choice
    cards = [{"code": 1, "con": 1, "loc": 4, "seq": 0, "atk": 1000}, {"code": 2, "con": 0, "loc": 4, "seq": 1, "atk": 2500},
             {"code": 3, "con": 1, "loc": 4, "seq": 2, "atk": 1800}]
    harm = {"type": "select_card", "player": 1, "min": 1, "max": 1, "cards": cards, "hint_text": "Select the card to destroy"}
    keep = dict(harm, hint_text="Select the card to add to your hand")
    assert default_choice(harm) == {"indices": [1]}   # the opponent's (player 0) strongest
    assert default_choice(keep) == {"indices": [0]}   # the player's own first, in the prompt's order


@requires_engine
def test_a_whole_simulation_runs_through_the_apps_duel_sessions(tmp_path, monkeypatch):
    import asyncio
    import os
    from src.services.duel.planning import planner_pool
    from src.services.strategy import simulation
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(shared_engine()["bundle"])))
    monkeypatch.chdir(tmp_path)  # the duels' history goes here
    deck = {"name": "Normals", "main": [BEWD] * 3 + [ELF] * 20 + [GIANT_SOLDIER] * 17, "extra": []}

    async def run_it():
        try:
            return await simulation.simulate(deck, [dict(deck, name="Mirror")], seeds=1, level="easy", max_turns=6)
        finally:
            await planner_pool.close()
    report = asyncio.run(run_it())
    assert report["played"] == 2 and report["errors"] == 0
    assert report["wins"] + report["losses"] + report["draws"] == 2


def test_materials_by_a_sum_of_levels_are_tried_in_other_valid_combinations():
    from duel_service.strategy.planner import alternatives
    from duel_service.responses import sum_ok
    cards = [{"code": 10 + i, "con": 1, "loc": 4, "seq": i, "param": level} for i, level in enumerate((1, 3, 4, 2, 4))]
    p = {"type": "select_sum", "player": 1, "cards": cards, "must": [{"param": 3}], "acc": 8, "exact": True, "min": 1, "max": 4}
    alts = alternatives(p, 3, 1, in_battle=False)
    assert len(alts) == 3
    for alt in alts:  # every one is valid
        assert sum_ok([3] + [cards[i]["param"] for i in alt["indices"]], 8, True)
    assert len({tuple(sorted(cards[i]["code"] for i in a["indices"])) for a in alts}) == 3
