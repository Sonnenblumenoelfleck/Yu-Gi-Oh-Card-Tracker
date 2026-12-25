"""Built-in computer opponents.

These players only see what a human in their seat would see: they decide from the
redacted view and their own prompt, never from hidden engine state.

* ``PassiveOpponent`` – for solo practice: never takes actions, passes priority,
  answers mandatory selections with the first legal option.
* ``BasicAI`` – a simple, generic heuristic player (summon the strongest monster,
  use available effects, attack when favourable). It is *not* a deck-specific
  strategy engine; see docs/DuelEngine.md for the WindBot Ignite status.
"""
from __future__ import annotations

import random
from typing import Any, Callable, Dict, List, Optional

POS_FACEUP_ATTACK, POS_FACEDOWN_ATTACK, POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE = 1, 2, 4, 8
TYPE_MONSTER, TYPE_SPELL, TYPE_TRAP = 1, 2, 4
LOCATION_HAND = 0x02

CardInfo = Callable[[int], Optional[Any]]


def _sum_split(param: int):
    lo, hi = param & 0xFFFF, param >> 16
    return (lo, hi) if hi else (lo,)


def sum_ok(params: List[int], acc: int, exact: bool) -> bool:
    if not params:
        return False
    if exact:
        totals = {0}
        for p in params:
            totals = {t + v for t in totals for v in _sum_split(p)}
        return acc in totals
    tmin = tmax = 0
    smallest = None
    for p in params:
        lo, hi = p & 0xFFFF, p >> 16
        mn = hi if (hi and hi < lo) else lo
        tmin += mn
        tmax += max(lo, hi)
        smallest = mn if smallest is None else min(smallest, mn)
    return tmax >= acc and tmin - (smallest or 0) < acc


def solve_sum(must: List[int], params: List[int], acc: int, exact: bool, min_count: int = 0,
              max_count: int = 0) -> Optional[List[int]]:
    """Pick card indices so that the select_sum rules hold. Polynomial (DP / greedy), never exponential."""
    n = len(params)
    if exact:
        base = {0}
        for p in must:
            base = {t + v for t in base for v in _sum_split(p) if t + v <= acc}
        hi = max_count if max_count else n
        # dp[(count, total)] = chosen indices
        dp: Dict[tuple, List[int]] = {(0, t): [] for t in base}
        for i, p in enumerate(params):
            for (cnt, tot), chosen in list(dp.items()):
                if cnt >= hi:
                    continue
                for v in _sum_split(p):
                    key = (cnt + 1, tot + v)
                    if tot + v <= acc and key not in dp:
                        dp[key] = chosen + [i]
        for cnt in range(max(min_count, 0), hi + 1):
            if (cnt, acc) in dp and (cnt > 0 or must):
                return dp[(cnt, acc)]
        return None
    order = sorted(range(n), key=lambda i: -max(_sum_split(params[i])))
    chosen: List[int] = []
    for i in order:
        if sum_ok(must + [params[j] for j in chosen], acc, False):
            break
        chosen.append(i)
    return chosen if sum_ok(must + [params[j] for j in chosen], acc, False) else None


def leave_idle(prompt: Dict[str, Any]) -> Dict[str, Any]:
    """Advance from an idle prompt: end the turn, else enter battle, else the first legal action."""
    if prompt["can_end"]:
        return {"action": "end"}
    if prompt["can_battle"]:
        return {"action": "battle"}
    for key, action in (("activatable", "activate"), ("summonable", "summon"), ("spsummonable", "spsummon"),
                        ("msetable", "mset"), ("ssetable", "sset"), ("repositionable", "repos")):
        if prompt[key]:
            return {"action": action, "index": 0}
    return {"action": "end"}


def leave_battle(prompt: Dict[str, Any]) -> Dict[str, Any]:
    """Advance from a battle prompt: end, else Main Phase 2, else the forced attack/activation."""
    if prompt["can_end"]:
        return {"action": "end"}
    if prompt["can_main2"]:
        return {"action": "main2"}
    if prompt["attackable"]:
        return {"action": "attack", "index": 0}
    return {"action": "activate", "index": 0}


def generic_choice(prompt: Dict[str, Any], prefer_minimal: bool = True,
                   rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """A always-legal answer for non-strategic prompts."""
    rng = rng or random.Random(0)
    t = prompt["type"]
    if t in ("effect_yn", "yes_no"):
        return {"yes": False if prefer_minimal else True}
    if t == "option":
        return {"index": 0}
    if t in ("select_card", "select_tribute"):
        n = max(1, prompt["min"]) if t == "select_card" else 0
        if t == "select_tribute":
            total, idx = 0, []
            for i, c in enumerate(prompt["cards"]):
                if total >= prompt["min"]:
                    break
                idx.append(i)
                total += max(1, c.get("release_param", 1))
            return {"indices": idx}
        return {"indices": list(range(min(n, len(prompt["cards"]))))}
    if t == "select_chain":
        return {"index": 0} if prompt["forced"] else {"pass": True}
    if t in ("select_place", "select_disfield"):
        own = [p for p in prompt["places"] if p[0] == prompt["player"]] or prompt["places"]
        return {"places": own[: max(1, prompt["count"])]}
    if t == "select_position":
        for pos in (POS_FACEUP_ATTACK, POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE, POS_FACEDOWN_ATTACK):
            if prompt["positions"] & pos:
                return {"position": pos}
    if t in ("sort_chain", "sort_card"):
        return {"default": True}
    if t == "select_counter":
        left, counts = prompt["count"], []
        for c in prompt["cards"]:
            take = min(left, c["counters"])
            counts.append(take)
            left -= take
        return {"counts": counts}
    if t == "select_sum":
        picked = solve_sum([m["param"] for m in prompt["must"]], [c["param"] for c in prompt["cards"]],
                           prompt["acc"], prompt["exact"], prompt["min"], prompt["max"])
        return {"indices": picked or []}
    if t == "select_unselect":
        if prompt["finishable"]:
            return {"finish": True}
        if prompt["cards"]:
            return {"index": 0}
        return {"cancel": True} if prompt["cancelable"] else {"index": 0}
    if t in ("announce_race", "announce_attrib"):
        bits = [1 << b for b in range(64) if prompt["available"] & (1 << b)][: prompt["count"]]
        return {"value": sum(bits)}
    if t == "announce_card":
        return {"code": 14558127}
    if t == "announce_number":
        return {"index": 0}
    if t == "rps":
        return {"value": rng.choice((1, 2, 3))}
    if t == "idle":
        return leave_idle(prompt)
    if t == "battle":
        return leave_battle(prompt)
    raise ValueError(f"no generic answer for {t}")


class PassiveOpponent:
    kind = "passive"
    label = "Passive opponent (does nothing)"

    def __init__(self, card_info: Optional[CardInfo] = None):
        self.card_info = card_info

    def decide(self, prompt: Dict[str, Any], view: Dict[str, Any]) -> Dict[str, Any]:
        t = prompt["type"]
        if t == "idle":
            return leave_idle(prompt)
        if t == "battle":
            return leave_battle(prompt)
        if t == "select_position":
            for pos in (POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE, POS_FACEUP_ATTACK, POS_FACEDOWN_ATTACK):
                if prompt["positions"] & pos:
                    return {"position": pos}
        return generic_choice(prompt, prefer_minimal=True)


class BasicAI:
    kind = "basic"
    label = "Basic AI (generic heuristics)"
    MAX_ACTIONS_PER_TURN = 40

    def __init__(self, card_info: Optional[CardInfo] = None, seed: int = 0):
        self.card_info = card_info or (lambda code: None)
        self.rng = random.Random(seed)
        self.turn = -1
        self.actions = 0
        self.tried: Dict[tuple, int] = {}

    def _atk(self, code: int) -> int:
        c = self.card_info(code) if code else None
        return int(getattr(c, "atk", 0) or 0) if c else 0

    def _type(self, code: int) -> int:
        c = self.card_info(code) if code else None
        return int(getattr(c, "type", 0) or 0) if c else 0

    def _new_turn(self, view: Dict[str, Any]) -> None:
        turn = (view.get("state") or {}).get("turn", 0)
        if turn != self.turn:
            self.turn, self.actions, self.tried = turn, 0, {}

    def _once(self, key: tuple, limit: int = 1) -> bool:
        n = self.tried.get(key, 0)
        if n >= limit:
            return False
        self.tried[key] = n + 1
        return True

    def decide(self, prompt: Dict[str, Any], view: Dict[str, Any]) -> Dict[str, Any]:
        self._new_turn(view)
        self.actions += 1
        t = prompt["type"]
        me = prompt.get("player", 0)
        state = view.get("state") or {}
        players = state.get("players") or [{}, {}]
        opp = players[1 - me] if len(players) == 2 else {}
        if t == "idle":
            if self.actions > self.MAX_ACTIONS_PER_TURN:
                return leave_idle(prompt)
            for i, c in sorted(enumerate(prompt["spsummonable"]), key=lambda x: -self._atk(x[1]["code"])):
                if self._once(("sp", c["code"], c["loc"], c["seq"])):
                    return {"action": "spsummon", "index": i}
            if prompt["summonable"]:
                i, c = max(enumerate(prompt["summonable"]), key=lambda x: self._atk(x[1]["code"]))
                if self._once(("ns", self.turn)):
                    return {"action": "summon", "index": i}
            for i, c in enumerate(prompt["activatable"]):
                if self._once(("act", c["code"], c.get("desc", 0)), 1):
                    return {"action": "activate", "index": i}
            for i, c in enumerate(prompt["ssetable"]):
                if self._type(c["code"]) & TYPE_TRAP and self._once(("set", c["code"], c["seq"])):
                    return {"action": "sset", "index": i}
            if prompt["msetable"] and not prompt["summonable"] and self._once(("mset", self.turn)):
                return {"action": "mset", "index": 0}
            if prompt["can_battle"] and self._once(("bp", self.turn)):
                return {"action": "battle"}
            return leave_idle(prompt)
        if t == "battle":
            opp_monsters = [c for c in (opp.get("mzone") or []) if c]
            for i, c in sorted(enumerate(prompt["attackable"]), key=lambda x: -self._atk(x[1]["code"])):
                atk = self._atk(c["code"])
                key = ("atk", c["code"], c["seq"])
                if c.get("direct") or not opp_monsters:
                    if self._once(key):
                        return {"action": "attack", "index": i}
                    continue
                beatable = [m for m in opp_monsters if not m.get("hidden") and
                            (m.get("atk", 0) < atk if m.get("pos", 1) & 1 else m.get("def", 0) < atk)]
                if beatable and self._once(key):
                    return {"action": "attack", "index": i}
            return {"action": "main2"} if prompt["can_main2"] else leave_battle(prompt)
        if t == "select_chain":
            if prompt["forced"]:
                return {"index": 0}
            for i, c in enumerate(prompt["chains"]):
                if self._once(("chain", c["code"], c.get("desc", 0), self.actions // 8), 1):
                    return {"index": i}
            return {"pass": True}
        if t in ("effect_yn", "yes_no"):
            return {"yes": True}
        if t in ("select_card",):
            hint = (prompt.get("hint_text") or "").lower()
            hostile = any(w in hint for w in ("destroy", "banish", "negate", "return", "target", "send", "attack"))
            cards = list(enumerate(prompt["cards"]))
            if hostile:
                cards.sort(key=lambda x: (x[1]["con"] == me, -self._atk(x[1]["code"])))
            else:
                cards.sort(key=lambda x: (x[1]["con"] != me, -self._atk(x[1]["code"])))
            n = max(1, prompt["min"])
            return {"indices": [i for i, _ in cards[:n]]}
        if t == "select_tribute":
            cards = sorted(enumerate(prompt["cards"]), key=lambda x: self._atk(x[1]["code"]))
            total, idx = 0, []
            for i, c in cards:
                if total >= prompt["min"]:
                    break
                idx.append(i)
                total += max(1, c.get("release_param", 1))
            return {"indices": idx}
        if t == "select_position":
            code = prompt.get("code", 0)
            prefs = (POS_FACEUP_ATTACK, POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE) if self._atk(code) >= 1500 else \
                (POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE, POS_FACEUP_ATTACK)
            for pos in prefs + (POS_FACEDOWN_ATTACK,):
                if prompt["positions"] & pos:
                    return {"position": pos}
        return generic_choice(prompt, prefer_minimal=False, rng=self.rng)


AI_KINDS = {"passive": PassiveOpponent, "basic": BasicAI}


# The strategic opponents register themselves (src/services/duel/strategic_ai.py imports this module); loading them
# here makes them known wherever the duel package is used.
import src.services.duel.strategic_ai  # noqa: E402,F401
