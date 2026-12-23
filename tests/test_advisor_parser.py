"""Card-text analysis for the Deck Advisor (structured parsing, no execution)."""
import pytest

from src.services.advisor import vocab as V
from src.services.advisor.text_parser import SELF, kind_for_card, make_parser

NAMES = {"Emberling Scout": 1001, "Emberling Ashen": 1002, "Kindling Wisp": 1006, "Volcanic Thing": 2001,
         "Number 9: Colon Card": 2002}
ARCH = {"Emberling", "Volcanic", "Blaze Accelerator"}


@pytest.fixture()
def parser():
    return make_parser(NAMES, ARCH)


def codes(a):
    return [(x.code, x.part) for x in a.actions]


def test_archetype_vs_card_name(parser):
    a = parser.analyse(9, "X", 'Add 1 "Emberling" card from your Deck to your hand. Then add "Emberling Scout" '
                               'from your GY to your hand.', V.SPELL)
    search = [x for x in a.actions if x.code == V.A_SEARCH][0]
    assert search.pred[2] == ("Emberling",) and not search.pred[1]
    salvage = [x for x in a.actions if x.code == V.A_SALVAGE][0]
    assert salvage.pred[1] == (1001,)
    assert 1001 in a.mentions and "Emberling" in a.arch_refs


def test_cost_vs_trigger_is_directional(parser):
    outlet = parser.analyse(9, "Outlet", "You can discard 1 card; draw 1 card.", V.MONSTER | V.EFFECT)
    assert (V.A_DISCARD, V.P_COST) in codes(outlet)
    assert not any(x.code == V.E_DISCARDED for x in outlet.actions)
    payoff = parser.analyse(9, "Payoff", 'If this card is discarded: You can draw 1 card.', V.MONSTER | V.EFFECT)
    assert any(x.code == V.E_DISCARDED for x in payoff.actions)
    assert not any(x.code == V.A_DISCARD for x in payoff.actions)


def test_quoted_names_with_colons_do_not_break_condition_split(parser):
    a = parser.analyse(9, "Y", 'If you control "Number 9: Colon Card": You can add 1 "Volcanic" card from your Deck '
                               'to your hand.', V.SPELL)
    assert any(x.code == V.A_SEARCH and x.pred[2] == ("Volcanic",) for x in a.actions)
    assert 2002 in a.mentions


def test_restriction_scope_and_duration(parser):
    a = parser.analyse(9, "Lock", "Draw 2 cards. You cannot Special Summon monsters from the Extra Deck, except FIRE "
                                  "monsters, the turn you activate this card.", V.SPELL | V.S_NORMAL)
    assert len(a.restrictions) == 1
    r = a.restrictions[0]
    assert r.scope == V.S_SS_EXTRA and r.temporal == V.T_TURN and r.pred[4] == V.ATTRIBUTES["FIRE"]
    cont = parser.analyse(9, "Cont", "2 WATER monsters\nYou cannot Special Summon monsters, except WATER monsters.",
                          V.MONSTER | V.EFFECT | V.LINK)
    assert cont.restrictions[0].scope == V.S_SS_ALL and cont.restrictions[0].temporal == V.T_WHILE


def test_materials(parser):
    xyz = parser.analyse(9, "X", "2 Level 4 monsters\nYou can detach 1 material; draw 1 card.",
                         V.MONSTER | V.EFFECT | V.XYZ)
    assert xyz.materials[0].min == 2 and xyz.materials[0].pred[9:11] == (4, 4)
    syn = parser.analyse(9, "S", "1 Tuner + 1+ non-Tuner monsters\nDraw 1 card.", V.MONSTER | V.EFFECT | V.SYNCHRO)
    assert syn.materials[0].pred[7] & V.TUNER and syn.materials[1].pred[8] & V.TUNER and syn.materials[1].max == 0
    fus = parser.analyse(9, "F", '"Emberling Scout" + 1 FIRE monster\nDraw 1 card.', V.MONSTER | V.EFFECT | V.FUSION)
    assert fus.materials[0].pred[1] == (1001,) and fus.materials[1].pred[4] == V.ATTRIBUTES["FIRE"]


def test_target_pronoun_resolves_to_opponent_removal(parser):
    a = parser.analyse(9, "R", "You can target 1 card your opponent controls; destroy it.", V.MONSTER | V.EFFECT)
    assert any(x.code == V.R_DESTROY_OPP and x.opp for x in a.actions)
    b = parser.analyse(9, "B", "Target 1 monster in your opponent's GY; banish it.", V.SPELL | V.S_QUICK)
    assert any(x.code == V.R_BANISH_OPP for x in b.actions)


def test_hand_trap_and_negated_effect_bullets_are_not_actions(parser):
    a = parser.analyse(9, "H", "When a card or effect is activated that includes any of these effects (Quick Effect): "
                               "You can discard this card; negate that effect.\n● Add a card from the Deck to the "
                               "hand.\n● Special Summon from the Deck.", V.MONSTER | V.EFFECT | V.TUNER)
    found = {x.code for x in a.actions}
    assert V.R_HAND_TRAP in found and V.R_NEGATE in found and V.A_SELF_GY in found
    assert V.A_SEARCH not in found and V.A_RECRUIT not in found
    assert a.flags & V.F_HAND_TRAP


def test_stat_predicates_and_other_than(parser):
    a = parser.analyse(9, "S", "Add 1 Pyro monster with 1000 or less ATK from your Deck to your hand.", V.SPELL)
    p = [x for x in a.actions if x.code == V.A_SEARCH][0].pred
    assert p[5] == V.RACES["Pyro"] and p[14] == 1000
    b = parser.analyse(9, "O", 'If you control an "Emberling" monster other than "Emberling Scout": You can Special '
                               'Summon this card from your hand.', V.MONSTER | V.EFFECT)
    ctl = [x for x in b.actions if x.code == V.E_CONTROL][0].pred
    assert ctl[2] == ("Emberling",) and ctl[11] == (1001,)
    assert b.flags & V.F_SELF_SS_HAND


def test_no_requirement_from_negative_condition(parser):
    a = parser.analyse(9, "N", 'If you control no monsters: Add 1 "Emberling" card from your Deck to your hand.',
                       V.SPELL)
    assert not any(x.code == V.E_CONTROL for x in a.actions)


def test_self_reference_and_normal_monster(parser):
    a = parser.analyse(1001, "Emberling Scout", 'You can only use this effect of "Emberling Scout" once per turn.',
                       V.MONSTER | V.EFFECT)
    assert 1001 not in a.mentions
    n = parser.analyse(9, "Vanilla", '"A quiet dragon."', V.MONSTER | V.NORMAL)
    assert n.flags & V.F_NO_EFFECT and not n.actions


def test_kind_for_card():
    k = kind_for_card("Link Monster", "link", "Cyberse", ["Cyberse", "Link", "Effect"])
    assert k & V.LINK and k & V.EFFECT and k & V.MONSTER
    assert kind_for_card("Spell Card", "spell", "Field") & V.S_FIELD
    assert kind_for_card("Trap Card", "trap", "Counter") & V.T_COUNTER
    assert kind_for_card("Normal Monster", "normal", "Dragon") & V.NORMAL
    assert SELF == ("self",)
