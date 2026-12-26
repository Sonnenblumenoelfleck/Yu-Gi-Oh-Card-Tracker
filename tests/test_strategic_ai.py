"""The strategic opponent in the app: what it sends to the planner, and how it follows a plan in the real duel."""

import asyncio
import json
from types import SimpleNamespace

from src.services.duel.strategic_ai import STRATEGIC_KINDS, StrategicAI, card_key, choice_for
from src.services.duel.visibility import redact_snapshot

HAND, MZONE, SZONE, GRAVE, DECK = 0x02, 0x04, 0x08, 0x10, 0x01
SECRET_HAND = [14558127, 97268402]


class FakePlanner:
    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []

    async def plan(self, request, *, account, timeout):
        self.requests.append((json.loads(json.dumps(request)), account))
        return self.answers.pop(0) if self.answers else None


def info(code):
    return SimpleNamespace(code=code, type=0x21, atk=1800, defense=1000, desc="A monster.", level=4)


def raw_state(phase=0x04):
    mz = [None] * 7
    return {"turn": 3, "turn_player": 0, "phase": phase, "chain": [], "players": [
        {"lp": 8000, "deck_count": 30, "hand": [{"code": 100, "con": 0, "loc": HAND, "seq": 0, "pos": 0},
                                                 {"code": 200, "con": 0, "loc": HAND, "seq": 1, "pos": 0}],
         "mzone": list(mz), "szone": [None] * 8, "grave": [], "removed": [], "extra": []},
        {"lp": 8000, "deck_count": 30, "hand": [{"code": c, "con": 1, "loc": HAND, "seq": i, "pos": 0} for i, c in enumerate(SECRET_HAND)],
         "mzone": list(mz), "szone": [None] * 8, "grave": [], "removed": [], "extra": []}]}


def view():
    return {"engine_player": 0, "state": redact_snapshot(raw_state(), 0)}


IDLE = {"type": "idle", "player": 0, "seq": 1, "summonable": [{"code": 200, "con": 0, "loc": HAND, "seq": 1}],
        "spsummonable": [], "repositionable": [], "msetable": [{"code": 200, "con": 0, "loc": HAND, "seq": 1}], "ssetable": [],
        "activatable": [{"code": 100, "con": 0, "loc": HAND, "seq": 0, "desc": 1600}], "can_battle": False, "can_end": True}
PLAN = {"found": True, "first": {"type": "idle", "action": "activate", "card": ["m", HAND, 100], "desc": 1600},
        "line": [{"type": "idle", "action": "activate", "card": ["m", HAND, 100], "desc": 1600},
                 {"type": "select_card", "cards": [["m", DECK, 300]]},
                 {"type": "idle", "action": "summon", "card": ["m", HAND, 200]}], "ms": 12.0}


def ai(planner):
    a = STRATEGIC_KINDS["strategic-normal"](card_info=info, planner=planner)
    a.set_deck({"main": [100, 200, 300] * 13 + [100], "extra": []})
    a.account = "a" * 32
    return a


def test_it_plans_from_the_redacted_view_and_names_the_account():
    planner = FakePlanner([PLAN])
    choice = asyncio.run(ai(planner).decide(IDLE, view()))
    assert choice == {"action": "activate", "index": 0}
    request, account = planner.requests[0]
    assert account == "a" * 32
    assert request["knowledge"]["opp"]["hand_count"] == 2
    text = json.dumps(request)
    assert all(str(code) not in text for code in SECRET_HAND)  # the opponent's hand never leaves the app
    assert request["budget"]["level"] == "normal" and request["budget"]["seconds"] <= 4.0


def test_it_follows_its_plan_and_only_plans_again_when_the_duel_goes_otherwise():
    planner = FakePlanner([PLAN, None])
    a = ai(planner)
    asyncio.run(a.decide(IDLE, view()))
    search = {"type": "select_card", "player": 0, "seq": 2, "min": 1, "max": 1,
              "cards": [{"code": 400, "con": 0, "loc": DECK, "seq": 0}, {"code": 300, "con": 0, "loc": DECK, "seq": 1}]}
    assert asyncio.run(a.decide(search, view())) == {"indices": [1]}  # the planned search target, not the first card
    idle2 = dict(IDLE, seq=3, activatable=[])
    assert asyncio.run(a.decide(idle2, view())) == {"action": "summon", "index": 0}
    assert len(planner.requests) == 1 and a.stats["followed"] == 2 and a.normal_used
    # A position the plan did not foresee: it plans again; without an answer it plays as the Basic AI.
    idle3 = dict(IDLE, seq=4, activatable=[], summonable=[])
    choice = asyncio.run(a.decide(idle3, view()))
    assert len(planner.requests) == 2 and choice["action"] in ("end", "mset", "battle")


def test_a_planned_step_that_the_real_prompt_does_not_offer_is_not_taken():
    assert choice_for(IDLE, {"type": "idle", "action": "activate", "card": ["m", HAND, 999], "desc": 0}, 0) is None
    assert choice_for(IDLE, {"type": "battle", "action": "end"}, 0) is None
    assert choice_for({"type": "select_position", "positions": 0x5}, {"type": "select_position", "position": 0x8}, 0) is None
    assert card_key({"code": 5, "con": 1, "loc": HAND, "seq": 3}, 0) == ["o", HAND, 0]  # an opponent's hand card is never named


def test_on_the_opponents_turn_it_interrupts_only_what_the_opponent_does():
    negate = SimpleNamespace(code=7, type=0x4, desc="When a monster effect is activated: Negate the activation.", atk=0, defense=0)
    a = StrategicAI(card_info=lambda c: negate if c == 7 else info(c), planner=FakePlanner([]))
    state = raw_state()
    state["turn_player"] = 1
    prompt = {"type": "select_chain", "player": 0, "seq": 9, "forced": False, "chains": [{"code": 7, "con": 0, "loc": SZONE, "seq": 1, "desc": 0}]}
    quiet = {"engine_player": 0, "state": redact_snapshot(state, 0)}
    assert asyncio.run(a.decide(prompt, quiet)) == {"pass": True}
    state["chain"] = [{"code": 555, "con": 1}]
    busy = {"engine_player": 0, "state": redact_snapshot(state, 0)}
    assert asyncio.run(a.decide(dict(prompt, seq=10), busy)) == {"index": 0}
