# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Real native-engine tests: card effects execute through Project Ignis CardScripts."""
import pytest

from duel_service import constants as K
from tests.duel_scenario import (
    ASH,
    BEUD,
    BEWD,
    BLACK_LUSTER_RITUAL,
    BLACK_LUSTER_SOLDIER,
    BLACK_ROSE_DRAGON,
    BOMB_TOKEN,
    BREAKER,
    DARK_HOLE,
    ELF,
    GIANT_SOLDIER,
    HEATLEO,
    IMPERMANENCE,
    JUNK_SYNCHRON,
    MIRROR_FORCE,
    MONSTER_REBORN,
    MST,
    POLYMERIZATION,
    POT_OF_GREED,
    RAGING_PHOENIX,
    RAIGEKI,
    RING,
    SALAMANGREAT_FIRE,
    SALAMANGREAT_GAZELLE,
    SOLEMN,
    STARGAZER,
    SUMMONED_SKULL,
    TIMEGAZER,
    UTOPIA,
    VOLCANIC_EMPEROR,
    VOLCANIC_SHELL,
    VOLCANIC_TROOPER,
    Scenario,
    requires_engine,
)

pytestmark = requires_engine


@pytest.fixture
def scen():
    made = []

    def make(**kw):
        s = Scenario(**kw)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def test_pot_of_greed_draws_two(scen):
    s = scen(hand0=[POT_OF_GREED], deck0=[ELF] * 10)
    s.idle("activate", POT_OF_GREED)
    s.auto()
    assert s.codes(0, "hand") == [ELF, ELF]
    assert POT_OF_GREED in s.codes(0, "grave")
    assert s.snap()["players"][0]["deck_count"] == 8


def test_monster_reborn_targets_and_special_summons(scen):
    s = scen(hand0=[MONSTER_REBORN], grave1=[BEWD])
    s.idle("activate", MONSTER_REBORN)
    s.plan_cards([BEWD])
    s.auto()
    assert BEWD in s.codes(0, "mzone")
    assert s.codes(1, "grave") == []
    assert "spsummoning" in s.event_types()


def test_raigeki_destroys_all_opponent_monsters(scen):
    s = scen(hand0=[RAIGEKI], field1=[BEWD, ELF])
    s.idle("activate", RAIGEKI)
    s.auto()
    assert s.codes(1, "mzone") == []
    assert sorted(s.codes(1, "grave")) == sorted([BEWD, ELF])


def test_mystical_space_typhoon_destroys_targeted_set_card(scen):
    s = scen(hand0=[MST], set_st1=[MIRROR_FORCE])
    s.idle("activate", MST)
    s.plan_cards([0])  # the set card is hidden from player 0 (code 0)
    s.auto()
    assert s.codes(1, "szone") == []
    assert MIRROR_FORCE in s.codes(1, "grave")


def test_set_card_identity_hidden_in_selection(scen):
    s = scen(hand0=[MST], set_st1=[MIRROR_FORCE])
    s.idle("activate", MST)
    s.auto(until=lambda p: p["type"] == "select_card")
    assert s.prompt["type"] == "select_card"
    assert all(c["code"] == 0 for c in s.prompt["cards"] if c["con"] == 1)


def test_ash_blossom_negates_search_in_chain(scen):
    s = scen(hand0=[VOLCANIC_TROOPER], hand1=[ASH], deck0=[VOLCANIC_SHELL] + [ELF] * 10)
    s.chain_plan[1] = [ASH]
    s.plan_cards([VOLCANIC_SHELL])
    s.idle("summon", VOLCANIC_TROOPER)
    s.auto()
    assert ASH in s.codes(1, "grave")
    assert VOLCANIC_SHELL not in s.codes(0, "hand")
    types = s.event_types()
    assert types.count("chaining") >= 2 and "chain_disabled" in types


def test_trigger_search_resolves_without_ash(scen):
    s = scen(hand0=[VOLCANIC_TROOPER], deck0=[VOLCANIC_SHELL] + [ELF] * 10)
    s.plan_cards([VOLCANIC_SHELL])
    s.idle("summon", VOLCANIC_TROOPER)
    s.auto()
    assert VOLCANIC_SHELL in s.codes(0, "hand")


def test_infinite_impermanence_from_hand_negates_monster_effect(scen):
    s = scen(hand0=[VOLCANIC_TROOPER], hand1=[IMPERMANENCE], deck0=[VOLCANIC_SHELL] + [ELF] * 10)
    s.chain_plan[1] = [IMPERMANENCE]
    s.plan_cards([VOLCANIC_SHELL])
    s.idle("summon", VOLCANIC_TROOPER)
    s.auto()
    assert IMPERMANENCE in s.codes(1, "grave")
    assert VOLCANIC_SHELL not in s.codes(0, "hand")


def test_solemn_judgment_pays_half_lp_and_negates_spell(scen):
    s = scen(hand0=[POT_OF_GREED], set_st1=[SOLEMN], deck0=[ELF] * 10)
    s.chain_plan[1] = [SOLEMN]
    s.idle("activate", POT_OF_GREED)
    s.auto()
    assert s.lp(1) == 4000
    assert s.codes(0, "hand") == []
    assert POT_OF_GREED in s.codes(0, "grave")
    assert "chain_negated" in s.event_types()


def test_solemn_judgment_negates_summon(scen):
    s = scen(hand0=[ELF], set_st1=[SOLEMN])
    s.chain_plan[1] = [SOLEMN]
    s.idle("summon", ELF)
    s.auto()
    assert s.codes(0, "mzone") == []
    assert ELF in s.codes(0, "grave")
    assert s.lp(1) == 4000


def test_ring_of_destruction_damages_both_players(scen):
    s = scen(field0=[BEWD], set_st1=[RING])
    s.chain_plan[1] = [RING]
    s.plan_cards([BEWD])
    # "During your opponent's turn": player 1 activates it at a priority window of player 0's turn
    s.end_turn()
    assert BEWD in s.codes(0, "grave")
    assert s.lp(0) == 5000 and s.lp(1) == 5000


def test_mirror_force_destroys_attackers(scen):
    s = scen(field0=[BEWD, (ELF, 1)], set_st1=[MIRROR_FORCE], first_turn_attack=True)
    s.chain_plan[1] = [MIRROR_FORCE]
    s.idle("battle")
    s.auto()
    s.battle("attack", BEWD)
    s.auto()
    assert BEWD in s.codes(0, "grave") and ELF in s.codes(0, "grave")
    assert s.lp(1) == 8000


def test_direct_attack_battle_damage_and_win_by_lp(scen):
    s = scen(field0=[BEWD], first_turn_attack=True, lp=3000)
    s.idle("battle")
    s.auto()
    s.battle("attack", BEWD)
    s.auto()
    assert s.runner.result == {"winner": 0, "reason": 1, "reason_text": "life points reached 0", "turns": 1}
    assert any(e["type"] == "damage" and e["amount"] == 3000 for e in s.events)


def test_battle_between_monsters_destroys_weaker(scen):
    s = scen(field0=[BEWD], field1=[GIANT_SOLDIER], first_turn_attack=True)
    s.idle("battle")
    s.auto()
    s.battle("attack", BEWD)
    s.plan_cards([GIANT_SOLDIER])
    s.auto()
    assert GIANT_SOLDIER in s.codes(1, "grave")
    assert s.lp(1) == 8000 - (3000 - 1300)
    br = [e for e in s.events if e["type"] == "battle_result"]
    assert br and br[0]["attacker_atk"] == 3000 and br[0]["target_atk"] == 1300


def test_tribute_summon(scen):
    s = scen(hand0=[SUMMONED_SKULL], field0=[ELF])
    s.idle("summon", SUMMONED_SKULL)
    s.plan_cards([ELF])
    s.auto()
    assert s.codes(0, "mzone") == [SUMMONED_SKULL]
    assert ELF in s.codes(0, "grave")


def test_polymerization_fusion_summon(scen):
    s = scen(hand0=[POLYMERIZATION, BEWD, BEWD, BEWD], extra0=[BEUD])
    s.idle("activate", POLYMERIZATION)
    s.plan_cards([BEUD])
    s.plan_cards([BEWD, BEWD, BEWD])
    s.auto()
    assert BEUD in s.codes(0, "mzone")
    assert s.codes(0, "grave").count(BEWD) == 3


def test_ritual_summon_uses_level_sum(scen):
    s = scen(hand0=[BLACK_LUSTER_RITUAL, BLACK_LUSTER_SOLDIER, BEWD])
    s.idle("activate", BLACK_LUSTER_RITUAL)

    def ritual(p):
        if p["type"] == "select_sum":
            return {"indices": [i for i, c in enumerate(p["cards"]) if c["code"] == BEWD][:1]}, True
        return None, False
    s.plan_cards([BLACK_LUSTER_SOLDIER])
    s.card_plan.append(ritual)
    s.auto()
    assert BLACK_LUSTER_SOLDIER in s.codes(0, "mzone")
    assert BEWD in s.codes(0, "grave")


def test_synchro_summon(scen):
    s = scen(field0=[JUNK_SYNCHRON, (ELF, 1)], extra0=[BLACK_ROSE_DRAGON])
    s.yes_no = False  # do not use Black Rose Dragon's board wipe
    s.idle("spsummon", BLACK_ROSE_DRAGON)
    s.plan_cards([JUNK_SYNCHRON, ELF])
    s.auto()
    assert BLACK_ROSE_DRAGON in s.codes(0, "mzone")
    assert sorted(s.codes(0, "grave")) == sorted([JUNK_SYNCHRON, ELF])


def test_xyz_summon_attaches_materials(scen):
    s = scen(field0=[ELF, (ELF, 1)], extra0=[UTOPIA])
    s.idle("spsummon", UTOPIA)
    s.plan_cards([ELF, ELF])
    s.auto()
    utopia = [c for c in s.snap()["players"][0]["mzone"] if c and c["code"] == UTOPIA]
    assert utopia and utopia[0]["overlay"] == [ELF, ELF]


def test_pendulum_scales_and_pendulum_summon(scen):
    s = scen(hand0=[STARGAZER, TIMEGAZER, ELF, GIANT_SOLDIER])
    s.idle("activate", STARGAZER)
    s.auto()
    s.idle("activate", TIMEGAZER)
    s.auto()
    pend = [c["code"] for c in s.prompt["spsummonable"]]
    assert pend, "pendulum summon should be offered with scales 1 and 8"
    s.respond({"action": "spsummon", "index": 0})
    s.plan_cards([ELF, GIANT_SOLDIER])
    s.auto()
    assert sorted(s.codes(0, "mzone")) == sorted([ELF, GIANT_SOLDIER])


def test_link_summon_to_extra_monster_zone_and_heatleo_trigger(scen):
    # Salamangreat Heatleo is LINK-3: three FIRE Effect monsters
    s = scen(field0=[VOLCANIC_TROOPER, (SALAMANGREAT_GAZELLE, 1), (SALAMANGREAT_FIRE, 2)], extra0=[HEATLEO],
             set_st1=[MIRROR_FORCE])
    s.idle("spsummon", HEATLEO)
    s.plan_cards([VOLCANIC_TROOPER, SALAMANGREAT_GAZELLE, SALAMANGREAT_FIRE])
    s.plan_cards([0])  # Heatleo trigger targets the hidden set card
    s.auto()
    mz = s.snap()["players"][0]["mzone"]
    heatleo = [c for c in mz if c and c["code"] == HEATLEO]
    assert heatleo and heatleo[0]["seq"] in (5, 6), "Link monster from the Extra Deck goes to an Extra Monster Zone"
    assert heatleo[0]["link_marker"] and heatleo[0]["link"] == 3
    assert s.codes(1, "szone") == []  # Mirror Force shuffled into the Deck
    assert s.snap()["players"][1]["deck_count"] == 21


def test_link_material_count_enforced(scen):
    # only two FIRE Effect monsters: a LINK-3 monster cannot be summoned
    s = scen(field0=[VOLCANIC_TROOPER, (SALAMANGREAT_GAZELLE, 1)], extra0=[HEATLEO])
    assert not s.offers("spsummon", HEATLEO)


def test_raging_phoenix_revive_limit_and_revival(scen):
    # A Link monster that was never properly summoned cannot be revived (revive limit).
    s = scen(hand0=[DARK_HOLE], field0=[VOLCANIC_TROOPER], grave0=[RAGING_PHOENIX])
    s.idle("activate", DARK_HOLE)
    s.auto()
    assert RAGING_PHOENIX not in s.codes(0, "mzone")


def test_raging_phoenix_revives_when_fire_monster_destroyed(scen):
    fire4 = [VOLCANIC_TROOPER, (SALAMANGREAT_GAZELLE, 1), (SALAMANGREAT_FIRE, 2), (VOLCANIC_SHELL, 3)]
    s = scen(field0=fire4, extra0=[RAGING_PHOENIX], field1=[BEUD], hand0=[VOLCANIC_TROOPER, DARK_HOLE],
             first_turn_attack=True)
    s.idle("spsummon", RAGING_PHOENIX)
    s.plan_cards([VOLCANIC_TROOPER, SALAMANGREAT_GAZELLE, SALAMANGREAT_FIRE, VOLCANIC_SHELL])
    s.yes_no = False
    s.auto()
    assert RAGING_PHOENIX in s.codes(0, "mzone")
    # Phoenix (2800) attacks Blue-Eyes Ultimate Dragon (4500) and is destroyed by battle
    s.idle("battle")
    s.auto()
    s.battle("attack", RAGING_PHOENIX)
    s.plan_cards([BEUD])
    s.auto()
    assert RAGING_PHOENIX in s.codes(0, "grave")
    s.battle("main2")
    s.auto()
    s.idle("summon", VOLCANIC_TROOPER)
    s.auto()
    s.yes_no = True
    s.chain_plan[0] = [RAGING_PHOENIX]
    s.plan_cards([VOLCANIC_TROOPER])
    s.idle("activate", DARK_HOLE)
    s.auto()
    phoenix = [c for c in s.snap()["players"][0]["mzone"] if c and c["code"] == RAGING_PHOENIX]
    assert phoenix and phoenix[0]["atk"] == 2800 + 1000


def test_salamangreat_of_fire_searches_on_summon(scen):
    s = scen(hand0=[SALAMANGREAT_FIRE], deck0=[SALAMANGREAT_GAZELLE] + [ELF] * 10)
    s.plan_cards([SALAMANGREAT_GAZELLE])
    s.idle("summon", SALAMANGREAT_FIRE)
    s.auto()
    assert SALAMANGREAT_GAZELLE in s.codes(0, "hand")


def test_volcanic_trooper_token_and_once_per_turn(scen):
    s = scen(field0=[VOLCANIC_TROOPER], hand0=[ELF, GIANT_SOLDIER])
    s.idle("activate", VOLCANIC_TROOPER)
    s.plan_cards([ELF])  # discard cost
    s.auto()
    assert ELF in s.codes(0, "grave")
    assert BOMB_TOKEN in s.codes(1, "mzone")
    # hard once per turn: the effect is no longer offered
    assert not s.offers("activate", VOLCANIC_TROOPER)


def test_bomb_token_destruction_burns_controller(scen):
    s = scen(field0=[VOLCANIC_TROOPER], hand0=[ELF, RAIGEKI])
    s.idle("activate", VOLCANIC_TROOPER)
    s.plan_cards([ELF])
    s.auto()
    s.idle("activate", RAIGEKI)
    s.auto()
    assert BOMB_TOKEN not in s.codes(1, "mzone")
    assert s.lp(1) == 7500


def test_volcanic_emperor_special_summon_banishing_pyros_and_burn(scen):
    s = scen(hand0=[VOLCANIC_EMPEROR], grave0=[VOLCANIC_SHELL, VOLCANIC_SHELL, VOLCANIC_TROOPER])
    s.idle("spsummon", VOLCANIC_EMPEROR)
    s.plan_cards([VOLCANIC_SHELL, VOLCANIC_SHELL, VOLCANIC_TROOPER])
    s.yes_no = True
    s.auto()
    assert VOLCANIC_EMPEROR in s.codes(0, "mzone")
    assert len(s.codes(0, "removed")) == 3
    assert s.lp(1) == 8000 - 1500


def test_counters_are_reported(scen):
    s = scen(hand0=[BREAKER])
    s.idle("summon", BREAKER)
    s.auto()
    breaker = [c for c in s.snap()["players"][0]["mzone"] if c and c["code"] == BREAKER][0]
    assert sum(breaker.get("counters", {}).values()) == 1
    assert any(e["type"] == "add_counter" for e in s.events)


def test_deck_out_loses_at_draw(scen):
    s = scen(deck0=[ELF] * 3, deck1=[])
    s.end_turn()  # player 1 must draw from an empty deck
    assert s.runner.result["winner"] == 0 and s.runner.result["reason"] == 2


def test_position_change_next_turn(scen):
    s = scen(hand0=[ELF], deck0=[ELF] * 10, deck1=[ELF] * 10)
    s.idle("summon", ELF)
    s.auto()
    assert not s.offers("repos", ELF)
    s.end_turn()
    s.end_turn()   # player 1 passes
    assert s.offers("repos", ELF)
    s.idle("repos", ELF)
    s.auto()
    elf = [c for c in s.snap()["players"][0]["mzone"] if c][0]
    assert elf["pos"] & K.POS_DEFENSE


def test_negative_life_points_are_reported_signed(scen):
    s = scen(field0=[BEWD], first_turn_attack=True, lp=1000)
    s.idle("battle")
    s.auto()
    s.battle("attack", BEWD)
    s.auto()
    assert s.runner.result["winner"] == 0
    assert s.lp(1) == 1000 - 3000
