"""The information firewall of the strategic opponent: a plan is made from what the seat may see, nothing else."""

import copy
import json

from src.services.duel.visibility import redact_snapshot
from src.services.strategy.knowledge import knowledge_from_view

ME, OPP = 0, 1
HAND, MZONE, SZONE, GRAVE, EXTRA = 0x02, 0x04, 0x08, 0x10, 0x40


def card(code, con, loc, seq=0, pos=0x1, **more):
    return {"code": code, "con": con, "loc": loc, "seq": seq, "pos": pos, **more}


def snapshot(opp_hand, opp_set_monster, opp_set_trap, opp_extra):
    mz_opp = [None] * 7
    mz_opp[2] = card(opp_set_monster, OPP, MZONE, 2, 0x8, atk=1800, **{"def": 1000})
    mz_opp[3] = card(1111, OPP, MZONE, 3, 0x1, atk=1500, **{"def": 1200})
    sz_opp = [None] * 8
    sz_opp[1] = card(opp_set_trap, OPP, SZONE, 1, 0xA)
    mz_me = [None] * 7
    mz_me[0] = card(2222, ME, MZONE, 0, 0x1, atk=2000, **{"def": 0})
    return {"turn": 3, "turn_player": ME, "phase": 0x04, "chain": [], "players": [
        {"lp": 7000, "deck_count": 30, "hand": [card(3333, ME, HAND, 0), card(4444, ME, HAND, 1)], "mzone": mz_me,
         "szone": [None] * 8, "grave": [card(5555, ME, GRAVE)], "removed": [], "extra": [card(6666, ME, EXTRA, 0, 0xA)]},
        {"lp": 6500, "deck_count": 28, "hand": [card(c, OPP, HAND, i) for i, c in enumerate(opp_hand)], "mzone": mz_opp,
         "szone": sz_opp, "grave": [card(7777, OPP, GRAVE)], "removed": [], "extra": [card(c, OPP, EXTRA, i, 0xA) for i, c in enumerate(opp_extra)]},
    ]}


def view(raw):
    return {"engine_player": ME, "state": redact_snapshot(raw, ME)}


DECK = {"main": [2222, 3333, 4444, 5555] + [9000 + i for i in range(36)], "extra": [6666]}


def test_two_duels_that_differ_only_in_hidden_cards_give_the_same_knowledge():
    a = knowledge_from_view(view(snapshot([14558127, 97268402, 12345], 8888, 44095762, [1, 2, 3])), DECK)
    b = knowledge_from_view(view(snapshot([1000, 1001, 1002], 9999, 83555666, [4, 5, 6])), DECK)
    assert a == b
    text = json.dumps(a)
    for secret in (14558127, 97268402, 8888, 44095762, 9999, 83555666):
        assert str(secret) not in text


def test_what_is_public_and_what_is_own_is_known():
    k = knowledge_from_view(view(snapshot([1, 2, 3], 8888, 44095762, [4])), DECK)
    assert k["me"]["hand"] == [3333, 4444] and k["me"]["grave"] == [5555] and k["me"]["extra"] == [6666]
    assert k["opp"]["hand_count"] == 3 and k["opp"]["extra_count"] == 1 and k["opp"]["lp"] == 6500
    assert k["opp"]["mzone"][2] == {"code": 0, "pos": 0x8} and k["opp"]["mzone"][3]["code"] == 1111
    assert k["opp"]["szone"][1]["code"] == 0 and k["opp"]["grave"] == [7777]
    # The own Deck: what may be in it (the list minus what is elsewhere) and how many it holds, never its order.
    assert sorted(k["me"]["deck"]) == sorted(9000 + i for i in range(36)) and k["me"]["deck_count"] == 30


def test_the_real_view_of_a_seat_is_not_changed():
    raw = snapshot([1, 2, 3], 8888, 44095762, [4])
    v = view(raw)
    before = copy.deepcopy(v)
    knowledge_from_view(v, DECK)
    assert v == before


def test_a_view_without_a_seat_is_refused():
    import pytest
    with pytest.raises(ValueError):
        knowledge_from_view({"engine_player": None, "state": {}}, DECK)
