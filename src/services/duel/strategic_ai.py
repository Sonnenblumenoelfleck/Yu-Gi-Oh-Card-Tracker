"""The strategic computer opponent: plans its turns in the duel engine, from what its seat may see.

Every plan is made from ``knowledge_from_view(view, own deck)`` (src/services/strategy/knowledge.py): the view of its
seat, redacted like a person's, and its own deck list. The planner (duel_service/strategy, in a worker of its own,
src/services/duel/planning.py) builds duels from that knowledge alone, so hidden cards cannot inform a decision.
The planned line is kept and followed while the real duel goes as planned; when it does not, the opponent plans
again. Without a plan in time (no engine, all planners busy, budget used up) it plays as the Basic AI does.
"""
from __future__ import annotations

import inspect
import logging
import random
import time
from typing import Any, Dict, List, Optional

from src.services import memory_budget
from src.services.duel.ai import AI_KINDS, BasicAI, generic_choice
from src.services.strategy.budgets import budget as level_budget
from src.services.strategy.knowledge import knowledge_from_view
from src.services.strategy.profile import deck_profile
from src.services.strategy.roles import role_map, roles_of

logger = logging.getLogger(__name__)

LOCATION_MZONE, LOCATION_SZONE, LOCATION_HAND, LOCATION_DECK = 0x04, 0x08, 0x02, 0x01
MAJOR = ("idle", "battle")
LISTS = {"activate": "activatable", "summon": "summonable", "spsummon": "spsummonable", "mset": "msetable",
         "sset": "ssetable", "attack": "attackable", "repos": "repositionable"}


def card_key(card: Dict[str, Any], me: int) -> List[Any]:
    """As duel_service/strategy/planner.card_key: side, place, and zone or code."""
    side = "m" if card.get("con") == me else "o"
    loc = int(card.get("loc", 0))
    if loc & (LOCATION_MZONE | LOCATION_SZONE):
        return [side, loc, int(card.get("seq", 0))]
    code = int(card.get("code", 0) or 0)
    return [side, loc, 0 if side == "o" and loc & (LOCATION_HAND | LOCATION_DECK) else code]


def choice_for(prompt: Dict[str, Any], step: Dict[str, Any], me: int) -> Optional[Dict[str, Any]]:
    """The answer to the real ``prompt`` that a planned ``step`` names, or None if the prompt has no such answer."""
    t = prompt.get("type")
    if step.get("type") != t:
        return None
    if t in MAJOR:
        action = step.get("action")
        if action in LISTS:
            for i, card in enumerate(prompt.get(LISTS[action]) or []):
                if card_key(card, me) == list(step.get("card") or []) and \
                        (action != "activate" or int(card.get("desc", 0)) == int(step.get("desc", 0))):
                    return {"action": action, "index": i}
            return None
        if action == "battle" and prompt.get("can_battle"):
            return {"action": "battle"}
        if action == "main2" and prompt.get("can_main2"):
            return {"action": "main2"}
        if action == "end" and prompt.get("can_end", True):
            return {"action": "end"}
        return None
    if t in ("select_card", "select_tribute", "select_sum"):
        wanted = [list(k) for k in step.get("cards") or []]
        cards = prompt.get("cards") or []
        picked: List[int] = []
        for key in wanted:
            found = next((i for i, c in enumerate(cards) if i not in picked and card_key(c, me) == key), None)
            if found is None:
                return None
            picked.append(found)
        return {"indices": picked}
    if t == "select_unselect":
        if step.get("finish"):
            return {"finish": True} if prompt.get("finishable") else None
        key = list((step.get("cards") or [[]])[0])
        found = next((i for i, c in enumerate(prompt.get("cards") or []) if card_key(c, me) == key), None)
        return None if found is None else {"index": found}
    if t == "select_chain":
        if step.get("pass"):
            return None if prompt.get("forced") else {"pass": True}
        for i, c in enumerate(prompt.get("chains") or []):
            if card_key(c, me) == list(step.get("card") or []) and int(c.get("desc", 0)) == int(step.get("desc", 0)):
                return {"index": i}
        return None
    if t in ("effect_yn", "yes_no"):
        return {"yes": bool(step.get("yes"))}
    if t == "select_position":
        pos = int(step.get("position", 0))
        return {"position": pos} if int(prompt.get("positions", 0)) & pos else None
    if t == "option":
        options = [int(o) for o in prompt.get("options") or []]
        return {"index": options.index(int(step["option"]))} if int(step.get("option", -1)) in options else None
    return None


class StrategicAI(BasicAI):
    kind = "strategic"
    label = "Strategic AI"
    level = "normal"
    overrides: Dict[str, Any] = {}  # budget values for measurements (tools/duel_benchmark: "strategic-normal:reply=1")

    def __init__(self, card_info=None, seed: int = 0, deck: Optional[Dict[str, List[int]]] = None, level: Optional[str] = None,
                 planner=None):
        super().__init__(card_info=card_info, seed=seed)
        self.level = level or self.level
        self.planner = planner
        self.account: Optional[str] = None
        self.deck: Dict[str, List[int]] = {"main": [], "extra": []}
        self.line: List[Dict[str, Any]] = []
        self.normal_used = False
        self.stats = {"plans": 0, "planned_ms": 0.0, "followed": 0, "fallback": 0, "replans": 0, "decisions": 0,
                      "max_decision_ms": 0.0}
        self.trace: List[Dict[str, Any]] = []
        self._last_value: Optional[float] = None
        self._last_knowledge: Optional[Dict[str, Any]] = None  # the last decisions and where they came from (benchmarks, diagnosis)
        self._profile: Dict[str, Any] = {}
        self._roles: Dict[str, list] = {}
        self._seed = random.Random(seed)
        if deck:
            self.set_deck(deck)

    def set_deck(self, deck: Dict[str, Any]) -> None:
        self.deck = {"main": [int(c) for c in deck.get("main") or []], "extra": [int(c) for c in deck.get("extra") or []]}
        info = self.card_info
        self._profile = deck_profile(self.deck["main"], self.deck["extra"], info)
        self._roles = role_map(self.deck["main"] + self.deck["extra"], info)

    def _new_turn(self, view: Dict[str, Any]) -> None:
        turn = (view.get("state") or {}).get("turn", 0)
        if turn != self.turn:
            self.line, self.normal_used = [], False
        super()._new_turn(view)

    def _planner(self):
        if self.planner is None:
            from src.services.duel.planning import planner_pool
            self.planner = planner_pool
        return self.planner

    async def _plan(self, prompt: Dict[str, Any], view: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            knowledge = knowledge_from_view(view, self.deck, normal_summon_used=self.normal_used)
        except ValueError:
            return None
        if not self._profile:
            self.set_deck(self.deck)
        seen = knowledge["opp"]["seen"] + [s["code"] for s in knowledge["opp"]["mzone"] + knowledge["opp"]["szone"] if s and s.get("code")]
        roles = {**self._roles, **role_map(seen, self.card_info)}
        interrupters = [int(code) for code in seen if "hand_trap" in roles.get(str(code), ())]
        budget = dict(level_budget(self.level, low_memory=memory_budget.low_memory()), **self.overrides)
        request = {"knowledge": knowledge, "budget": budget, "weights": self._profile.get("weights") or {}, "roles": roles,
                   "interrupters": interrupters, "seed": self._seed.getrandbits(32)}
        answer = await self._planner().plan(request, account=self.account, timeout=float(budget["seconds"]) + 8.0)
        if not answer or not answer.get("found"):
            self.stats["no_line"] = self.stats.get("no_line", 0) + 1
            if answer:
                reasons = self.stats.setdefault("no_line_reasons", [])
                if len(reasons) < 5:
                    reasons.append(str(answer.get("reason"))[:160])
            return None
        self.stats["plans"] += 1
        self.stats["planned_ms"] += float(answer.get("ms", 0.0))
        self._last_value = answer.get("value")
        me, opp = knowledge["me"], knowledge["opp"]
        self._last_knowledge = {"hand": me["hand"], "mine": [s["code"] for s in me["mzone"] + me["szone"] if s],
                                "theirs": [s["code"] for s in opp["mzone"] + opp["szone"] if s], "lp": [me["lp"], opp["lp"]],
                                "alternatives": answer.get("alternatives", [])[:4]}
        return answer

    def _follow(self, prompt: Dict[str, Any], me: int) -> Optional[Dict[str, Any]]:
        """The next planned step for this prompt, skipping steps of choices the real duel did not ask."""
        t = prompt["type"]
        for skip in range(min(4, len(self.line))):
            step = self.line[skip]
            if step.get("type") in MAJOR and t not in MAJOR:
                return None  # the action's own choices are over in the plan: this one was not planned
            choice = choice_for(prompt, step, me)
            if choice is not None:
                del self.line[: skip + 1]
                return choice
            if step.get("type") in MAJOR:
                return None
        return None

    def _note(self, choice: Dict[str, Any]) -> Dict[str, Any]:
        if choice.get("action") in ("summon", "mset"):
            self.normal_used = True
        return choice

    def _respond_on_their_turn(self, prompt: Dict[str, Any], view: Dict[str, Any], me: int) -> Dict[str, Any]:
        """Chains in the opponent's turn: interrupt what the opponent does, keep the rest."""
        chains = list(enumerate(prompt.get("chains") or []))
        if prompt.get("forced"):
            return {"index": 0}
        state = view.get("state") or {}
        their_link = any(link.get("con", link.get("controller")) not in (None, me) for link in state.get("chain") or [])
        players = state.get("players") or [{}, {}]
        theirs = players[1 - me] if len(players) == 2 else {}
        threat = max([int(c.get("atk", 0) or 0) for c in theirs.get("mzone") or [] if c and not c.get("hidden")] or [0])
        phase = int(state.get("phase", 0) or 0)
        battling = 0x08 <= phase <= 0x80   # the opponent's Battle Phase: an attack can be answered
        ending = phase >= 0x200            # the opponent's End Phase: the last moment this turn
        best = None
        for i, c in chains:
            roles = roles_of(self.card_info(int(c.get("code", 0) or 0)))
            rank = 3 if "negate" in roles else 2 if roles & {"destroy", "banish", "bounce"} else 0
            if "hand_trap" in roles or "interrupt" in roles:
                rank += 1
            wanted = their_link or threat >= 1800 or (battling and rank)
            if not rank and roles & {"burn", "draw"} and (battling or ending):
                rank, wanted = 1, True  # damage or cards that would stay unused this turn
            if rank and wanted and (best is None or rank > best[0]):
                best = (rank, i, c)
        if best and self._once(("their", best[2].get("code"), best[2].get("desc", 0), self.actions // 6)):
            return {"index": best[1]}
        return {"pass": True}

    async def decide(self, prompt: Dict[str, Any], view: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        before = dict(self.stats)
        choice: Dict[str, Any] = {}
        try:
            choice = await self._decide(prompt, view)
            return choice
        finally:
            source = next((k for k in ("followed", "plans", "fallback") if self.stats.get(k) != before.get(k)), "rule")
            state = view.get("state") or {}
            self.trace.append({"turn": state.get("turn"), "phase": state.get("phase"), "prompt": prompt.get("type"),
                               "source": source, "choice": choice, "value": self._last_value,
                               "knowledge": self._last_knowledge if source == "plans" else None})
            if len(self.trace) > 300:
                del self.trace[:100]
            ms = (time.perf_counter() - t0) * 1000
            self.stats["decisions"] += 1
            self.stats["max_decision_ms"] = max(self.stats["max_decision_ms"], round(ms, 1))

    async def _decide(self, prompt: Dict[str, Any], view: Dict[str, Any]) -> Dict[str, Any]:
        self._new_turn(view)
        me = prompt.get("player", view.get("engine_player", 0))
        t = prompt["type"]
        state = view.get("state") or {}
        my_turn = state.get("turn_player") == me
        if my_turn and self.line:
            choice = self._follow(prompt, me)
            if choice is not None:
                self.stats["followed"] += 1
                return self._note(choice)
        if my_turn and t in MAJOR and self.actions <= self.MAX_ACTIONS_PER_TURN:
            if self.line:
                self.stats["replans"] += 1
            answer = await self._plan(prompt, view)
            if answer:
                choice = choice_for(prompt, answer.get("first") or {}, me)
                if choice is not None:
                    line = list(answer.get("line") or [])
                    self.line = line[1:] if line and choice_for(prompt, line[0], me) is not None else []
                    self.actions += 1
                    return self._note(choice)
            self.line = []
        if not my_turn and t == "select_chain" and prompt.get("chains"):
            self.actions += 1
            return self._respond_on_their_turn(prompt, view, me)
        if my_turn and t == "select_chain" and prompt.get("chains"):
            # Not foreseen by the plan: take what brings something, keep interruptions for the opponent's turn.
            if prompt.get("forced"):
                return {"index": 0}
            for i, c in enumerate(prompt.get("chains") or []):
                roles = roles_of(self.card_info(int(c.get("code", 0) or 0)))
                if roles & {"search", "draw", "special_summon"} and not roles & {"interrupt"} and \
                        self._once(("own", c.get("code"), c.get("desc", 0), self.actions // 6)):
                    return {"index": i}
            return {"pass": True}
        self.stats["fallback"] += 1
        choice = BasicAI.decide(self, prompt, view)
        return self._note(choice) if isinstance(choice, dict) else generic_choice(prompt)


def _level(level: str, label: str):
    return type(f"StrategicAI_{level}", (StrategicAI,), {"kind": f"strategic-{level}", "level": level, "label": label})


STRATEGIC_KINDS = {
    "strategic-easy": _level("easy", "Strategic AI, easy (short planning)"),
    "strategic-normal": _level("normal", "Strategic AI, normal"),
    "strategic-hard": _level("hard", "Strategic AI, hard (longer planning)"),
}


AI_KINDS.update(STRATEGIC_KINDS)


def is_async(ai: Any) -> bool:
    return inspect.iscoroutinefunction(getattr(ai, "decide", None))
