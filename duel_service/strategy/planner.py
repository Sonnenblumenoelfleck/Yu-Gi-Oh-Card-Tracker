# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Bounded search of one player's turn, in duels built from that player's knowledge.

Lines are kept as the list of raw responses that lead to them and replayed from the start when they are extended
(the engine cannot copy a duel). A line's main decisions (activate, summon, set, attack, change phase) are searched
in a beam; the choices inside an action (targets, materials, tributes, position, yes or no) branch with a few
alternatives. The opponent answers only with the cards planted for unknown ones (duel_service/strategy/determinize.py)
and otherwise passes. Every limit (time, nodes, beam, depth, branches) ends the search; the best line so far is used.

The result names the first decision by a signature that does not depend on the order of cards in the hand
(``card_key``), so that the app can find the same decision in the real prompt.
"""
from __future__ import annotations

import random
import time
from itertools import combinations
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .. import constants as K
from ..duel import DuelError, DuelRunner
from ..responses import sum_ok
from .determinize import ME, Placeholders, build
from .evaluate import WIN, evaluate

MAJOR = ("idle", "battle")
MAX_STEPS = 300          # prompts answered while settling one decision (a loop guard)
MAX_LEAVES = 6           # lines one main decision may split into through its inner choices


def card_key(card: Dict[str, Any], me: int, hidden: Set[int] = frozenset()) -> List[Any]:
    """A card as both the planner and the app can name it: side, place, and zone or code."""
    side = "m" if card.get("con") == me else "o"
    loc = int(card.get("loc", 0))
    if loc & (K.LOCATION_MZONE | K.LOCATION_SZONE):
        return [side, loc, int(card.get("seq", 0))]
    code = int(card.get("code", 0))
    return [side, loc, 0 if side == "o" and (code in hidden or loc & (K.LOCATION_HAND | K.LOCATION_DECK)) else code]


def signature(prompt: Dict[str, Any], choice: Dict[str, Any], me: int, hidden: Set[int]) -> Dict[str, Any]:
    t = prompt["type"]
    if t in MAJOR:
        action = choice.get("action")
        lists = {"activate": "activatable", "summon": "summonable", "spsummon": "spsummonable", "mset": "msetable",
                 "sset": "ssetable", "attack": "attackable", "repos": "repositionable"}
        out: Dict[str, Any] = {"type": t, "action": action}
        if action in lists:
            card = prompt[lists[action]][choice["index"]]
            out["card"] = card_key(card, me, hidden)
            if action == "activate":
                out["desc"] = int(card.get("desc", 0))
        return out
    if t in ("select_card", "select_tribute", "select_sum"):
        cards = prompt["cards"]
        return {"type": t, "cards": sorted(card_key(cards[i], me, hidden) for i in choice.get("indices", []))}
    if t == "select_unselect":
        if choice.get("finish") or choice.get("cancel"):
            return {"type": t, "finish": True}
        return {"type": t, "cards": [card_key(prompt["cards"][choice["index"]], me, hidden)]}
    if t == "select_chain":
        if choice.get("pass"):
            return {"type": t, "pass": True}
        c = prompt["chains"][choice["index"]]
        return {"type": t, "card": card_key(c, me, hidden), "desc": int(c.get("desc", 0))}
    if t in ("effect_yn", "yes_no"):
        return {"type": t, "yes": bool(choice.get("yes"))}
    if t == "select_position":
        return {"type": t, "position": int(choice.get("position", 0))}
    if t == "option":
        return {"type": t, "option": int(prompt["options"][choice["index"]])}
    return {"type": t, "default": True}


HOSTILE = ("destroy", "banish", "return", "negate", "send", "attack", "change", "take control", "shuffle")


def card_order(p: Dict[str, Any]) -> List[int]:
    """The cards of a selection in the order worth trying: the opponent's strongest first when the hint says the
    effect harms (destroy, banish, return...), else the player's own first (as the Basic AI chooses)."""
    me = p.get("player", 0)
    cards = p.get("cards") or []
    hint = str(p.get("hint_text") or "").lower()
    hostile = any(word in hint for word in HOSTILE)
    return sorted(range(len(cards)), key=lambda i: ((cards[i].get("con") == me) == hostile,
                                                    -int(cards[i].get("atk", 0) or 0) if hostile else 0, i))


def default_choice(p: Dict[str, Any]) -> Dict[str, Any]:
    """An always-legal answer for decisions that do not branch."""
    t = p["type"]
    if t in ("select_place", "select_disfield"):
        return {"places": p["places"][:max(1, p["count"])]}
    if t == "select_position":
        return {"position": next(b for b in (1, 4, 8, 2) if p["positions"] & b)}
    if t in ("effect_yn", "yes_no"):
        return {"yes": True}
    if t == "select_chain":
        return {"index": 0} if p.get("forced") else {"pass": True}
    if t == "select_card":
        return {"indices": sorted(card_order(p)[:max(1, p.get("min", 1))])}
    if t == "select_tribute":
        total, idx = 0, []
        for i, c in sorted(enumerate(p["cards"]), key=lambda x: int(x[1].get("atk", 0) or 0)):
            if total >= p["min"]:
                break
            idx.append(i)
            total += max(1, c.get("release_param", 1))
        return {"indices": idx}
    if t == "select_sum":
        must = [m["param"] for m in p.get("must", [])]
        cards = p["cards"]
        for k in range(1, len(cards) + 1):  # the shortest prefix that reaches the total (as analysis.py)...
            if sum_ok(must + [c["param"] for c in cards[:k]], p["acc"], p["exact"]):
                return {"indices": list(range(k))}
        for size in range(1, min(len(cards), 6) + 1):  # ...else any combination that does
            for combo in combinations(range(len(cards)), size):
                if sum_ok(must + [cards[i]["param"] for i in combo], p["acc"], p["exact"]):
                    return {"indices": list(combo)}
        return {"indices": list(range(len(cards)))}
    if t == "select_unselect":
        return {"finish": True} if p.get("finishable") else {"index": 0}
    if t in ("sort_chain", "sort_card"):
        return {"default": True}
    if t == "select_counter":
        counts, need = [], p["count"]
        for c in p["cards"]:
            take = min(c["counters"], need)
            counts.append(take)
            need -= take
        return {"counts": counts}
    if t in ("option", "announce_number"):
        return {"index": 0}
    if t in ("announce_race", "announce_attrib"):
        bits = [1 << b for b in range(64) if p["available"] & (1 << b)][: p["count"]]
        return {"value": sum(bits)}
    if t == "announce_card":
        return {"code": 14558127}
    if t == "rps":
        return {"value": 1}
    if t == "battle":
        return {"action": "end"}
    if t == "idle":
        return {"action": "end"}
    return {"index": 0}


def alternatives(p: Dict[str, Any], k: int, me: int, in_battle: bool) -> List[Dict[str, Any]]:
    """Up to ``k`` different answers for a choice inside an action (the default first)."""
    first = default_choice(p)
    out = [first]
    t = p["type"]
    if k <= 1 and not (t == "select_card" and in_battle):
        return out
    if t == "select_card":
        n = max(1, p.get("min", 1))
        cards = p["cards"]
        k = max(k, min(4, len(cards))) if in_battle else k
        seen = {tuple(map(tuple, sorted(card_key(cards[i], me) for i in first["indices"])))}
        for combo in combinations(card_order(p), n):
            combo = tuple(sorted(combo))
            sig = tuple(map(tuple, sorted(card_key(cards[i], me) for i in combo)))
            codes = tuple(sorted(int(cards[i].get("code", 0)) for i in combo))
            if sig in seen or (codes, cards[combo[0]].get("loc")) in seen:
                continue
            seen.add(sig)
            seen.add((codes, cards[combo[0]].get("loc")))
            out.append({"indices": list(combo)})
            if len(out) >= k:
                break
    elif t == "select_tribute":
        cards = p["cards"]
        order = sorted(range(len(cards)), key=lambda i: -int(cards[i].get("atk", 0) or 0))
        for start in range(1, len(cards)):
            total, idx = 0, []
            for i in order[start:] + order[:start]:
                if total >= p["min"]:
                    break
                idx.append(i)
                total += max(1, cards[i].get("release_param", 1))
            if total >= p["min"] and sorted(idx) not in [sorted(o["indices"]) for o in out]:
                out.append({"indices": idx})
            if len(out) >= k:
                break
    elif t == "select_sum":
        # Materials by a sum of levels (Synchro, Ritual): other combinations that are valid, by different cards.
        must = [m["param"] for m in p.get("must", [])]
        cards = p["cards"]
        seen = {tuple(sorted(int(cards[i].get("code", 0)) for i in first["indices"]))}
        lo, hi = max(0, p.get("min", 0)), p.get("max", 0) or len(cards)
        for size in range(max(1, lo), min(hi, 4, len(cards)) + 1):
            for combo in combinations(range(len(cards)), size):
                codes = tuple(sorted(int(cards[i].get("code", 0)) for i in combo))
                if codes in seen or not sum_ok(must + [cards[i]["param"] for i in combo], p["acc"], p["exact"]):
                    continue
                seen.add(codes)
                out.append({"indices": list(combo)})
                if len(out) >= k:
                    break
            if len(out) >= k:
                break
    elif t in ("effect_yn", "yes_no"):
        out.append({"yes": False})
    elif t == "select_position":
        for pos in (1, 4, 8):
            if p["positions"] & pos and pos != first["position"]:
                out.append({"position": pos})
    elif t == "option":
        out += [{"index": i} for i in range(1, len(p["options"]))]
    elif t == "select_chain" and not p.get("forced") and p.get("chains"):
        out = [{"index": 0}, {"pass": True}] + [{"index": i} for i in range(1, len(p["chains"]))]
    elif t == "select_unselect" and p.get("cards"):
        out += [{"index": i} for i in range(len(p["cards"])) if {"index": i} != first]
    return out[:max(1, k if t != "select_card" or not in_battle else max(k, 4))]


def major_options(p: Dict[str, Any], branch: int, normal_used: bool) -> List[Dict[str, Any]]:
    if p["type"] == "battle":
        acts: List[Dict[str, Any]] = []
        seen = set()
        for i, c in enumerate(p.get("attackable") or []):
            if (c.get("code"), c.get("seq")) not in seen:
                seen.add((c.get("code"), c.get("seq")))
                acts.append({"action": "attack", "index": i})
        for i, c in enumerate(p.get("activatable") or []):
            acts.append({"action": "activate", "index": i})
        if p.get("can_main2"):
            acts.append({"action": "main2"})
        acts.append({"action": "end"})
        return acts[:branch] if len(acts) <= branch else acts[:branch - 1] + [{"action": "end"}]
    acts = []
    for key, action in (("activatable", "activate"), ("spsummonable", "spsummon"), ("summonable", "summon"),
                        ("msetable", "mset"), ("ssetable", "sset"), ("repositionable", "repos")):
        if normal_used and action in ("summon", "mset"):
            continue
        seen = set()
        for i, c in enumerate(p.get(key) or []):
            sig = (c.get("code"), c.get("desc"), c.get("loc"))
            if sig in seen:
                continue
            seen.add(sig)
            acts.append({"action": action, "index": i})
    tail = []
    if p.get("can_battle"):
        tail.append({"action": "battle"})
    tail.append({"action": "end"})
    return acts[:max(0, branch - len(tail))] + tail


class Search:
    """One search in one built duel."""

    def __init__(self, engine, config: Dict[str, Any], hidden: Set[int], weights, roles, budget: Dict[str, Any],
                 deadline: float, normal_used: bool, planted: Set[int]):
        self.lib, self.cards, self.scripts, self.strings = engine
        self.config, self.hidden, self.weights, self.roles = config, hidden, weights, roles
        self.budget, self.deadline, self.normal_used, self.planted = budget, deadline, normal_used, planted
        self.nodes = 0
        self.root_turn = 2
        self.phase = "main1"
        self.lp_shift = (0, 0)
        self.real_lp = (0, 0)
        self._reply_used: Set[Tuple[int, int]] = set()

    def out_of_budget(self) -> bool:
        return time.perf_counter() > self.deadline or self.nodes >= int(self.budget["nodes"])

    def replay(self, responses: Sequence[str]) -> DuelRunner:
        runner = DuelRunner(self.lib, self.cards, self.scripts, self.config, self.strings)
        runner.advance()
        for data in responses:
            if runner.prompt is None:
                break
            runner.respond_raw(bytes.fromhex(data))
        self.nodes += 1
        return runner

    def _opponent(self, runner: DuelRunner, used: Set[Tuple[int, int]]) -> Dict[str, Any]:
        p = runner.prompt
        if p["type"] == "select_chain":
            for i, c in enumerate(p.get("chains") or []):
                key = (int(c.get("code", 0)), int(c.get("seq", 0)))
                if int(c.get("code", 0)) in self.planted and key not in used:
                    used.add(key)
                    return {"index": i}
            return {"index": 0} if p.get("forced") else {"pass": True}
        if p["type"] == "idle":
            return {"action": "end"}
        return default_choice(p)

    def settle(self, runner: DuelRunner) -> str:
        """Answers the opponent and stops at the player's next decision: "major", "choice", "over" (the turn or the
        duel ended) or "stuck"."""
        used: Set[Tuple[int, int]] = set()
        for _ in range(MAX_STEPS):
            p = runner.prompt
            if runner.result is not None or p is None:
                return "over"
            if runner.turn > self.root_turn or runner.turn_player != ME:
                return "over"
            if p.get("player") == ME:
                return "major" if p["type"] in MAJOR else "choice"
            choice = self._opponent(runner, used)
            try:
                runner.respond(p["seq"], choice)
            except DuelError:
                return "stuck"
        return "stuck"

    def _attack_of(self, code: int) -> int:
        rec = self.cards.get(code)
        return int(getattr(rec, "attack", 0) or 0) if rec is not None else 0

    def _role(self, code: int, role: str) -> bool:
        return role in (self.roles.get(str(int(code))) or ())

    def reply(self, runner: DuelRunner) -> None:
        """The opponent's next turn, played by a simple model, until the player's next turn begins: it summons its
        strongest monster that it can, attacks with everything that can attack (directly, or the weakest monster),
        and uses the risks planted for its unknown cards; the player answers with its interruptions, as in the real
        duel. Ends after ``MAX_STEPS`` answers whatever happens."""
        summoned = False
        for _ in range(MAX_STEPS):
            p = runner.prompt
            if runner.result is not None or p is None:
                return
            if runner.turn > self.root_turn + 1 or (runner.turn == self.root_turn + 1 and runner.turn_player == ME):
                return
            mine = p.get("player") == ME
            t = p["type"]
            if mine:
                if t == "select_chain" and p.get("chains") and not p.get("forced"):
                    pick = next((i for i, c in enumerate(p["chains"]) if self._role(c.get("code", 0), "interrupt")), None)
                    choice = {"index": pick} if pick is not None else {"pass": True}
                elif t in MAJOR:  # the player's own turn has begun: stop there
                    return
                else:
                    choice = default_choice(p)
            elif t == "idle":
                monsters = p.get("summonable") or []
                # "reply_summon": whether the model also summons from the hand (a stand-in of the unknown cards);
                # without it only the monsters the opponent really has attack.
                if monsters and not summoned and self.budget.get("reply_summon", True):
                    best = max(range(len(monsters)), key=lambda i: self._attack_of(int(monsters[i]["code"])))
                    choice, summoned = {"action": "summon", "index": best}, True
                elif p.get("can_battle"):
                    choice = {"action": "battle"}
                else:
                    choice = {"action": "end"}
            elif t == "battle":
                attackers = p.get("attackable") or []
                choice = {"action": "attack", "index": 0} if attackers else {"action": "end"}
            elif t == "select_card" and runner.phase & 0xF8 and runner.phase < 0x100:
                cards = p["cards"]  # an attack's target: the weakest
                weakest = min(range(len(cards)), key=lambda i: int(cards[i].get("atk", 0) or 0)) if cards else 0
                choice = {"indices": [weakest] if cards else []}
            else:
                choice = self._opponent(runner, self._reply_used)
            try:
                runner.respond(p["seq"], choice)
            except DuelError:
                fallback = {"action": "end"} if t in MAJOR else default_choice(p)
                try:
                    runner.respond(p["seq"], fallback)
                except DuelError:
                    return

    def end_now(self, responses: List[str]) -> Optional[float]:
        """The value of ending the turn at once from an open line, after the opponent's reply (beyond the budget:
        one replay per first decision, so that every first decision is judged the same way)."""
        runner = self.replay(responses)
        try:
            for _ in range(8):
                p = runner.prompt
                if p is None or runner.result is not None or p.get("player") != ME or p["type"] not in MAJOR:
                    break
                choice = {"action": "main2"} if p["type"] == "battle" and p.get("can_main2") else {"action": "end"}
                try:
                    runner.respond(p["seq"], choice)
                except DuelError:
                    return None
                if self.settle(runner) != "major":
                    break
            if runner.result is None and (runner.turn > self.root_turn or runner.turn_player != ME):
                self._reply_used = set()
                self.reply(runner)
            return self.value(runner)
        finally:
            runner.close()

    def value(self, runner: DuelRunner) -> float:
        if runner.result is not None:
            return evaluate({}, ME, self.weights, self.roles, runner.result)
        return evaluate(runner.snapshot(), ME, self.weights, self.roles, lp_shift=self.lp_shift)

    def to_start(self) -> Tuple[Optional[DuelRunner], str]:
        """From the built duel's start to the player's first decision: the opponent ends its turn at once."""
        runner = self.replay([])
        for _ in range(MAX_STEPS):
            p = runner.prompt
            if runner.result is not None or p is None:
                return runner, "over"
            if p.get("player") == ME and runner.turn == self.root_turn and p["type"] in MAJOR:
                # Into the real duel's phase first: the plan's first decision must be one of the real prompt's.
                if self.phase in ("battle", "main2") and p["type"] == "idle" and runner.phase < 0x100 and p.get("can_battle"):
                    runner.respond(p["seq"], {"action": "battle"})
                    continue
                if self.phase == "main2" and p["type"] == "battle" and p.get("can_main2"):
                    runner.respond(p["seq"], {"action": "main2"})
                    continue
                return runner, "major"
            # Before its first main decision (draw and standby windows) the player passes: in the real duel these
            # are over, as it is already in its Main Phase.
            choice = {"action": "end"} if p["type"] == "idle" else \
                ({"index": 0} if p.get("forced") else {"pass": True}) if p["type"] == "select_chain" else default_choice(p)
            try:
                runner.respond(p["seq"], choice)
            except DuelError:
                return runner, "stuck"
        return runner, "stuck"

    def expand(self, responses: List[str], steps: List[Dict[str, Any]], action: Dict[str, Any]) -> List[Tuple[float, str, List[str], List[Dict[str, Any]], bool]]:
        """Every line one main decision leads to, through the alternatives of the choices inside it."""
        leaves = []
        stack = [(responses, steps, action)]
        while stack and len(leaves) < MAX_LEAVES and not self.out_of_budget():
            resp, st, choice = stack.pop()
            runner = self.replay(resp)
            try:
                p = runner.prompt
                if p is None:
                    continue
                sig = signature(p, choice, ME, self.hidden)
                try:
                    runner.respond(p["seq"], choice)
                except DuelError:
                    continue
                st = st + [sig]
                status = self.settle(runner)
                while status == "choice" and not self.out_of_budget():
                    q = runner.prompt
                    alts = alternatives(q, int(self.budget["sub"]), ME, in_battle=runner.phase & 0xF8 != 0 and runner.phase < 0x100)
                    here = list(runner.responses)
                    for alt in alts[1:]:
                        stack.append((here, st, alt))
                    sig = signature(q, alts[0], ME, self.hidden)
                    try:
                        runner.respond(q["seq"], alts[0])
                    except DuelError:
                        status = "stuck"
                        break
                    st = st + [sig]
                    status = self.settle(runner)
                if status == "stuck":
                    continue
                if status == "over" and runner.result is None and self.budget.get("reply"):
                    self._reply_used = set()
                    self.reply(runner)
                leaves.append((self.value(runner), status, list(runner.responses), st, runner.result is not None))
            finally:
                runner.close()
        return leaves

    def run(self) -> Dict[str, Any]:
        """Best value reached by each first decision, and the best line."""
        start, status = self.to_start()
        if status != "major":
            p = start.prompt
            why = f"{status} at turn {start.turn} ({p.get('player')}, {p.get('type')})" if p else \
                f"{status} at turn {start.turn}: {start.result}"
            start.close()
            return {"roots": {}, "best": None, "why": why}
        if any(self.real_lp):  # the offset of the built duel, measured at the first decision
            players = start.snapshot()["players"]
            self.lp_shift = tuple(int(players[i]["lp"]) - int(self.real_lp[i]) for i in (0, 1))
        root_responses = list(start.responses)
        start.close()
        beam = [(0.0, root_responses, [])]
        finished: List[Tuple[float, List[Dict[str, Any]]]] = []
        complete: List[Tuple[float, List[Dict[str, Any]]]] = []
        roots: Dict[str, float] = {}
        roots_complete: Dict[str, float] = {}
        open_best: Dict[str, Tuple[float, List[str], List[Dict[str, Any]]]] = {}

        def note(value: float, line: List[Dict[str, Any]], done: bool) -> None:
            key = repr(line[0])
            if key not in roots or value > roots[key]:
                roots[key] = value
            finished.append((value, line))
            if done:  # a whole turn (and, with "reply", the opponent's next one)
                if key not in roots_complete or value > roots_complete[key]:
                    roots_complete[key] = value
                complete.append((value, line))

        for _depth in range(int(self.budget["depth"])):
            candidates = []
            for _value, resp, steps in beam:
                if self.out_of_budget():
                    break
                runner = self.replay(resp)
                p = runner.prompt
                runner.close()
                if p is None or p.get("player") != ME or p["type"] not in MAJOR:
                    continue
                for action in major_options(p, int(self.budget["branch"]), self.normal_used):
                    if self.out_of_budget():
                        break
                    for value, status, responses, line, _over in self.expand(resp, steps, action):
                        note(value, line, status == "over")
                        if status == "major" and action.get("action") not in ("end",):
                            candidates.append((value, responses, line))
                            key = repr(line[0])
                            if key not in open_best or value > open_best[key][0]:
                                open_best[key] = (value, responses, line)
            if not candidates or self.out_of_budget():
                break
            candidates.sort(key=lambda c: -c[0])
            kept, seen = [], set()
            for c in candidates:
                key = (round(c[0], 3), len(c[2]))
                if key in seen:
                    continue
                seen.add(key)
                kept.append(c)
            beam = kept[: int(self.budget["beam"])]
        if self.budget.get("reply"):
            # Only whole turns judged after the opponent's reply count: a position in the middle of a turn was not
            # answered, and its value would be too high beside answered ones. A first decision whose lines were all
            # still open has its best one ended here (the turn ends at once) and answered like the others.
            for key in [k for k in roots if k not in roots_complete and k in open_best]:
                _value, responses, line = open_best[key]
                ended = self.end_now(responses)
                if ended is not None:
                    roots_complete[key] = ended
                    complete.append((ended, line))
            roots = {key: roots_complete[key] for key in roots if key in roots_complete} or roots
            finished = complete or finished
        finished.sort(key=lambda f: -f[0])
        return {"roots": roots, "best": finished[0] if finished else None}


_placeholders: Dict[int, Placeholders] = {}


def plan(lib, cards, scripts, strings, request: Dict[str, Any]) -> Dict[str, Any]:
    """The worker's ``plan`` operation: the best first decision for the player of ``request["knowledge"]``."""
    t0 = time.perf_counter()
    knowledge = request["knowledge"]
    budget = request["budget"]
    weights: Mapping[str, float] = request.get("weights") or {}
    roles: Mapping[str, Sequence[str]] = request.get("roles") or {}
    rng = random.Random(int(request.get("seed", 0)))
    holder = _placeholders.setdefault(id(cards), Placeholders(cards))
    worlds = max(1, int(budget.get("worlds", 1)))
    deadline = t0 + float(budget["seconds"])
    totals: Dict[str, List[float]] = {}
    lines: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
    nodes = 0
    built = 0
    whys: List[str] = []
    for w in range(worlds):
        if time.perf_counter() > deadline:
            break
        config, planted = build(knowledge, holder, cards, rng, float(budget.get("caution", 0.0)),
                                request.get("interrupters") or ())
        hidden = planted | set(holder.vanilla.values())
        world_deadline = t0 + float(budget["seconds"]) * (w + 1) / worlds
        try:
            search = Search((lib, cards, scripts, strings), config, hidden, weights, roles, budget, world_deadline,
                            bool(knowledge["me"].get("normal_summon_used")), planted)
            search.root_turn = 2
            search.phase = str(knowledge.get("phase") or "main1")
            search.real_lp = (int(knowledge["opp"].get("lp", 8000)), int(knowledge["me"].get("lp", 8000)))
            res = search.run()
        except DuelError:
            continue
        nodes += search.nodes
        built += 1
        if res.get("why"):
            whys.append(res["why"])
        best = res["best"]
        for key, value in res["roots"].items():
            totals.setdefault(key, []).append(value)
        if best:
            key = repr(best[1][0])
            if key not in lines or best[0] > lines[key][0]:
                lines[key] = best
    if not totals:  # "found", not "ok": the worker's reply has its own "ok"
        return {"found": False, "reason": "; ".join(whys[:3]) or "no line found", "nodes": nodes, "worlds": built,
                "ms": round((time.perf_counter() - t0) * 1000, 1)}
    ranked = sorted(((sum(v) / len(v), k) for k, v in totals.items()), reverse=True)
    best_value, best_key = ranked[0]
    line = lines.get(best_key, (best_value, []))[1]
    if not line:
        # the best first decision's own best line, from any world
        line = next((ln for v, ln in sorted(lines.values(), key=lambda x: -x[0]) if repr(ln[0]) == best_key), [])
    return {"found": True, "first": eval_key(best_key), "line": line, "value": round(best_value, 3),
            "alternatives": [{"first": eval_key(k), "value": round(v, 3)} for v, k in ranked[:6]],
            "nodes": nodes, "worlds": built, "ms": round((time.perf_counter() - t0) * 1000, 1)}


def eval_key(key: str) -> Dict[str, Any]:
    import ast
    return ast.literal_eval(key)


__all__ = ["WIN", "card_key", "plan", "signature", "alternatives", "default_choice"]
