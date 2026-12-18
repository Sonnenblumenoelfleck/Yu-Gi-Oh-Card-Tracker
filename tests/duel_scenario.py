# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Helpers for real native-engine duel tests (compiled ocgcore + actual CardScripts).

Tests using these helpers are skipped when no verified duel resource bundle is
installed (``python -m duel_service.resources install``).
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional

import pytest

from duel_service import constants as K
from duel_service.duel import DuelRunner
from duel_service.native import CardDatabase, ScriptStore, load_library
from duel_service.resources import ResourceManager, bundle_paths, load_system_strings

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Card codes used across the engine tests
BEWD = 89631139            # Blue-Eyes White Dragon (Normal, L8, 3000)
ELF = 15025844             # Mystical Elf (Normal, L4, 800/2000)
GIANT_SOLDIER = 13039848   # Giant Soldier of Stone (Normal, L3, 1300/2000)
POT_OF_GREED = 55144522
MONSTER_REBORN = 83764718
RAIGEKI = 12580477
DARK_HOLE = 53129443
MST = 5318639
ASH = 14558127
IMPERMANENCE = 10045474
SOLEMN = 41420027
RING = 83555666
MIRROR_FORCE = 44095762
POLYMERIZATION = 24094653
BEUD = 23995346            # Blue-Eyes Ultimate Dragon
HEATLEO = 41463181
RAGING_PHOENIX = 57134592
SALAMANGREAT_FIRE = 11962031
SALAMANGREAT_GAZELLE = 26889158
VOLCANIC_TROOPER = 22411609
VOLCANIC_EMPEROR = 46412900
VOLCANIC_SHELL = 33365932
BOMB_TOKEN = 22411610
SUMMONED_SKULL = 70781052
BLACK_LUSTER_SOLDIER = 5405694
BLACK_LUSTER_RITUAL = 55761792
JUNK_SYNCHRON = 63977008
BLACK_ROSE_DRAGON = 73580471
UTOPIA = 84013237
STARGAZER = 94415058
TIMEGAZER = 20409757
BREAKER = 71413901


def engine_bundle() -> Optional[str]:
    root = os.environ.get("OPENYUGI_DUEL_DIR") or os.path.join(REPO, "data", "duel")
    rm = ResourceManager(root)
    return rm.current_bundle()


requires_engine = pytest.mark.skipif(engine_bundle() is None, reason="no duel resource bundle installed")

_SHARED: Dict[str, Any] = {}


def shared_engine():
    if not _SHARED:
        bundle = engine_bundle()
        paths = bundle_paths(bundle)
        _SHARED.update(lib=load_library(paths["lib"]), cards=CardDatabase(paths["cdbs"]),
                       scripts=ScriptStore(paths["scripts"]), strings=load_system_strings(paths["strings"]),
                       bundle=bundle)
    return _SHARED


def placements(player: int, location: str, codes: Iterable, pos: Optional[int] = None) -> List[Dict[str, Any]]:
    out = []
    for i, code in enumerate(codes):
        if isinstance(code, tuple):
            code, seq = code
        else:
            seq = i
        item = {"player": player, "code": code, "location": location, "seq": seq}
        if pos is not None:
            item["pos"] = pos
        out.append(item)
    return out


class Scenario:
    """Deterministic duel: no opening draw, unshuffled decks, explicit placements."""

    def __init__(self, *, hand0=(), hand1=(), field0=(), field1=(), st0=(), st1=(), grave0=(), grave1=(),
                 deck0=None, deck1=None, extra0=(), extra1=(), set_st1=(), set_st0=(), first_turn_attack=False,
                 flags: Optional[int] = None, seed=(11, 22, 33, 44), lp=8000):
        eng = shared_engine()
        setup = []
        setup += placements(0, "hand", hand0)
        setup += placements(1, "hand", hand1)
        setup += placements(0, "mzone", field0)
        setup += placements(1, "mzone", field1)
        setup += placements(0, "szone", st0)
        setup += placements(1, "szone", st1)
        setup += placements(0, "szone", set_st0, pos=K.POS_FACEDOWN_DEFENSE)
        setup += placements(1, "szone", set_st1, pos=K.POS_FACEDOWN_DEFENSE)
        setup += placements(0, "grave", grave0, pos=K.POS_FACEUP_ATTACK)
        setup += placements(1, "grave", grave1, pos=K.POS_FACEUP_ATTACK)
        f = K.DUEL_MODE_MR5 | K.DUEL_PSEUDO_SHUFFLE if flags is None else flags
        if first_turn_attack:
            f |= K.DUEL_ATTACK_FIRST_TURN
        self.config = {
            "seed": list(seed), "flags": f, "lp": lp, "hand": 0, "draw": 1, "setup": setup,
            "decks": [{"main": list(deck0 if deck0 is not None else [ELF] * 20), "extra": list(extra0)},
                      {"main": list(deck1 if deck1 is not None else [ELF] * 20), "extra": list(extra1)}],
        }
        self.runner = DuelRunner(eng["lib"], eng["cards"], eng["scripts"], self.config, eng["strings"])
        self.events: List[Dict[str, Any]] = []
        # chain plans: player -> list of codes to activate when offered (consumed in order)
        self.chain_plan: Dict[int, List[int]] = {0: [], 1: []}
        self.card_plan: List[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = []
        self.yes_no = True
        self.advance_events(self.runner.advance())
        self.auto()

    # -------------------------------------------------------------- basics
    def advance_events(self, ev):
        self.events.extend(ev)
        return ev

    @property
    def prompt(self) -> Optional[Dict[str, Any]]:
        return self.runner.prompt

    def respond(self, choice: Dict[str, Any]):
        return self.advance_events(self.runner.respond(self.prompt["seq"], choice))

    def snap(self) -> Dict[str, Any]:
        return self.runner.snapshot()

    def codes(self, player: int, location: str) -> List[int]:
        return [c["code"] for c in self.snap()["players"][player][location] if c]

    def lp(self, player: int) -> int:
        return self.snap()["players"][player]["lp"]

    def event_types(self) -> List[str]:
        return [e["type"] for e in self.events]

    # ----------------------------------------------------------- actions
    def idle(self, action: str, code: Optional[int] = None, desc_index: Optional[int] = None):
        p = self.prompt
        assert p and p["type"] == "idle", f"expected idle prompt, got {p and p['type']}"
        if action in ("battle", "end"):
            return self.respond({"action": action})
        key = {"summon": "summonable", "spsummon": "spsummonable", "repos": "repositionable", "mset": "msetable",
               "sset": "ssetable", "activate": "activatable"}[action]
        matches = [i for i, c in enumerate(p[key]) if c["code"] == code]
        assert matches, f"{code} not offered for {action}: {[c['code'] for c in p[key]]}"
        idx = matches[desc_index or 0]
        return self.respond({"action": action, "index": idx})

    def battle(self, action: str, code: Optional[int] = None):
        p = self.prompt
        assert p and p["type"] == "battle", f"expected battle prompt, got {p and p['type']}"
        if action in ("main2", "end"):
            return self.respond({"action": action})
        key = "attackable" if action == "attack" else "activatable"
        idx = [i for i, c in enumerate(p[key]) if c["code"] == code]
        assert idx, f"{code} cannot {action}: {[c['code'] for c in p[key]]}"
        return self.respond({"action": action, "index": idx[0]})

    def offers(self, action: str, code: int) -> bool:
        p = self.prompt
        key = {"summon": "summonable", "spsummon": "spsummonable", "activate": "activatable", "attack": "attackable",
               "sset": "ssetable", "mset": "msetable", "repos": "repositionable"}[action]
        return p is not None and any(c["code"] == code for c in p.get(key, []))

    def select(self, codes: Iterable[int]):
        """Answer a card selection prompt with the given codes (first matching instances)."""
        p = self.prompt
        wanted = list(codes)
        if p["type"] == "select_unselect":
            for code in wanted:
                cards = self.prompt["cards"]
                idx = [i for i, c in enumerate(cards) if c["code"] == code]
                assert idx, f"{code} not selectable: {[c['code'] for c in cards]}"
                self.respond({"index": idx[0]})
                if self.prompt and self.prompt["type"] == "select_unselect" and self.prompt["finishable"] \
                        and code == wanted[-1]:
                    self.respond({"finish": True})
            return
        taken, out = set(), []
        for code in wanted:
            for i, c in enumerate(p["cards"]):
                if c["code"] == code and i not in taken:
                    taken.add(i)
                    out.append(i)
                    break
            else:
                raise AssertionError(f"{code} not selectable: {[c['code'] for c in p['cards']]}")
        return self.respond({"indices": out})

    def auto(self, until: Optional[Callable[[Dict[str, Any]], bool]] = None, limit: int = 200):
        """Answer routine prompts until an idle/battle prompt (or ``until``) is reached."""
        for _ in range(limit):
            p = self.prompt
            if p is None:
                return
            if until and until(p):
                return
            t = p["type"]
            if t in ("idle", "battle") and not until:
                return
            if t in ("select_place", "select_disfield"):
                self.respond({"places": p["places"][: max(1, p["count"])]})
            elif t == "select_position":
                for pos in (K.POS_FACEUP_ATTACK, K.POS_FACEUP_DEFENSE, K.POS_FACEDOWN_DEFENSE, K.POS_FACEDOWN_ATTACK):
                    if p["positions"] & pos:
                        self.respond({"position": pos})
                        break
            elif t == "select_chain":
                plan = self.chain_plan.get(p["player"], [])
                pick = None
                for code in list(plan):
                    idx = [i for i, c in enumerate(p["chains"]) if c["code"] == code]
                    if idx:
                        pick = idx[0]
                        plan.remove(code)
                        break
                if pick is not None:
                    self.respond({"index": pick})
                elif p["forced"]:
                    self.respond({"index": 0})
                else:
                    self.respond({"pass": True})
            elif t in ("effect_yn", "yes_no"):
                self.respond({"yes": self.yes_no})
            elif t == "option":
                self.respond({"index": 0})
            elif t in ("sort_chain", "sort_card"):
                self.respond({"default": True})
            elif t in ("select_card", "select_tribute", "select_unselect", "select_sum"):
                handled = False
                for fn in list(self.card_plan):
                    choice, done = fn(p)
                    if done:
                        self.card_plan.remove(fn)
                    if choice is not None:
                        self.respond(choice)
                        handled = True
                        break
                if not handled:
                    if t == "select_unselect":
                        self.respond({"finish": True} if p["finishable"] else {"index": 0})
                    elif t == "select_sum":
                        raise AssertionError("select_sum needs an explicit plan")
                    else:
                        self.respond({"indices": list(range(max(1, p["min"])))})
            else:
                raise AssertionError(f"unhandled prompt {t}")
        raise AssertionError("auto() did not settle")

    def plan_cards(self, codes: List[int]):
        """Queue a card-selection answer: choose these codes when they are all offered.

        For iterative ``select_unselect`` prompts the codes are picked one per prompt and the
        selection is finished afterwards.
        """
        remaining = list(codes)

        def fn(p):
            cards = p.get("cards") or []
            if p["type"] == "select_unselect":
                if not remaining:
                    return ({"finish": True} if p["finishable"] else None), True
                for i, c in enumerate(cards):
                    if c["code"] == remaining[0]:
                        remaining.pop(0)
                        done = not remaining and not p["finishable"]
                        return {"index": i}, done
                return None, False
            taken, out = set(), []
            for code in codes:
                for i, c in enumerate(cards):
                    if c["code"] == code and i not in taken:
                        taken.add(i)
                        out.append(i)
                        break
                else:
                    return None, False
            return {"indices": out}, True
        self.card_plan.append(fn)

    def end_turn(self):
        """End the current turn from an idle or battle prompt and settle routine prompts."""
        p = self.prompt
        if p["type"] == "battle":
            self.battle("end")
        else:
            self.idle("end")
        self.auto()

    def close(self):
        self.runner.close()
