# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Duels built from a player's knowledge: what is known stays, what is unknown is sampled.

The player is team 1 in the built duel and the opponent team 0, which passes its first turn at once: so the player
is at the start of a turn in which it may also attack (the first player may not). Nobody draws. What cannot be built
is left out and said in the docs: Xyz materials, counters, once-per-turn effects already used, how a monster was
summoned.
"""
from __future__ import annotations

import random
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .. import constants as K

ME, OPP = 1, 0
LP_OFFSET = 100_000
GENERIC_INTERRUPTERS = (14558127, 97268402, 59438930, 73642296)   # Ash Blossom, Effect Veiler, Ghost Ogre, Ghost Belle
GENERIC_TRAPS = (44095762, 53582587, 83555666)                      # Mirror Force, Torrential Tribute, Ring of Destruction


class Placeholders:
    """Cards of the bundle that stand for unknown ones; chosen once per worker."""

    def __init__(self, cards) -> None:
        self.vanilla: Dict[int, int] = {}
        best: Dict[int, Tuple[int, int]] = {}
        for rec in cards.iter_all():
            kind = int(getattr(rec, "type", 0) or 0)
            if kind != (K.TYPE_MONSTER | K.TYPE_NORMAL) or int(getattr(rec, "alias", 0) or 0):
                continue
            level = int(getattr(rec, "level", 0) or 0) & 0xFF
            if level > 4:
                continue
            defense, attack = int(getattr(rec, "defense", 0) or 0), int(getattr(rec, "attack", getattr(rec, "atk", 0)) or 0)
            for target in (1000, 1500, 2000):
                score = abs(defense - target) * 10 + attack // 100
                if target not in best or score < best[target][0]:
                    best[target] = (score, int(rec.code))
        self.vanilla = {target: code for target, (_score, code) in best.items()}
        self.filler = self.vanilla.get(1000) or next(iter(self.vanilla.values()), 0)
        self.interrupters = [c for c in GENERIC_INTERRUPTERS if cards.get(c) is not None]
        self.traps = [c for c in GENERIC_TRAPS if cards.get(c) is not None]

    def planted(self) -> Set[int]:
        return set(self.interrupters) | set(self.traps)


def _place(setup: List[Dict[str, Any]], team: int, code: int, location: str, seq: int = 0, pos: Optional[int] = None) -> None:
    item: Dict[str, Any] = {"player": team, "code": int(code), "location": location, "seq": int(seq)}
    if pos is not None:
        item["pos"] = int(pos) if int(pos) in (1, 2, 4, 8) else (K.POS_FACEDOWN_DEFENSE if pos & K.POS_FACEDOWN else 1)
    setup.append(item)


def _field(setup, team: int, zone: str, slots: Iterable[Optional[Dict[str, Any]]], cards, stand_in) -> List[Tuple[int, int, int]]:
    """Places the known cards of a zone; returns the hidden ones (seq, pos) for ``stand_in``."""
    hidden = []
    for seq, slot in enumerate(slots):
        if not slot:
            continue
        code = int(slot.get("code") or 0)
        pos = int(slot.get("pos") or 1)
        if zone == "szone" and seq >= 5 and not code:
            continue
        if not code or cards.get(code) is None:
            hidden.append((seq, pos))
            continue
        if zone == "szone":
            pos = K.POS_FACEDOWN_DEFENSE if pos & K.POS_FACEDOWN else K.POS_FACEUP_ATTACK
        _place(setup, team, code, zone, seq, pos)
    for seq, pos in hidden:
        stand_in(seq, pos)
    return hidden


def build(knowledge: Dict[str, Any], placeholders: Placeholders, cards, rng: random.Random, caution: float,
          interrupters: Iterable[int] = ()) -> Tuple[Dict[str, Any], Set[int]]:
    """One duel for the planner, and the codes planted for unknown cards (they stand for risks, not for knowledge)."""
    me, opp = knowledge["me"], knowledge["opp"]
    setup: List[Dict[str, Any]] = []
    planted: Set[int] = set()
    known = lambda code: bool(code) and cards.get(int(code)) is not None  # noqa: E731
    for code in me.get("hand") or []:
        if known(code):
            _place(setup, ME, code, "hand")
    for code in me.get("grave") or []:
        if known(code):
            _place(setup, ME, code, "grave")
    for slot in me.get("removed") or []:
        if slot and known(slot.get("code")):
            _place(setup, ME, slot["code"], "removed", 0, slot.get("pos", 1))
    _field(setup, ME, "mzone", me.get("mzone") or [], cards, lambda seq, pos: None)
    _field(setup, ME, "szone", me.get("szone") or [], cards, lambda seq, pos: None)

    def opp_monster(seq: int, pos: int) -> None:
        code = placeholders.vanilla.get(rng.choice((1000, 1500, 2000))) or placeholders.filler
        if code:
            _place(setup, OPP, code, "mzone", seq, K.POS_FACEDOWN_DEFENSE)

    def opp_backrow(seq: int, pos: int) -> None:
        if placeholders.traps and rng.random() < 2 * caution:
            code = rng.choice(placeholders.traps)
            planted.add(code)
            _place(setup, OPP, code, "szone", seq, K.POS_FACEDOWN_DEFENSE)

    _field(setup, OPP, "mzone", opp.get("mzone") or [], cards, opp_monster)
    _field(setup, OPP, "szone", opp.get("szone") or [], cards, opp_backrow)
    for code in opp.get("grave") or []:
        if known(code):
            _place(setup, OPP, code, "grave")
    for slot in opp.get("removed") or []:
        if slot and known(slot.get("code")):
            _place(setup, OPP, slot["code"], "removed", 0, slot.get("pos", 1))
    pool = [c for c in interrupters if known(c)] or placeholders.interrupters
    for _ in range(min(int(opp.get("hand_count", 0) or 0), 8)):
        if pool and rng.random() < caution:
            code = rng.choice(pool)
            planted.add(code)
        else:
            code = placeholders.filler
        if code:
            _place(setup, OPP, code, "hand")
    my_deck = [int(c) for c in me.get("deck") or [] if known(c)]
    rng.shuffle(my_deck)
    count = int(me.get("deck_count", len(my_deck)) or 0)
    my_deck = my_deck[:count] if 0 <= count < len(my_deck) else my_deck  # a sample of the candidates
    my_extra = [int(c) for c in me.get("extra") or [] if known(c)]
    opp_deck = [placeholders.filler] * max(5, min(int(opp.get("deck_count", 0) or 0), 40)) if placeholders.filler else []
    config = {"decks": [{"main": opp_deck, "extra": []}, {"main": my_deck, "extra": my_extra}],
              "seed": [rng.getrandbits(32) for _ in range(4)], "hand": 0, "draw": 0,
              # Life points with an offset: the built duel goes through phases that are over in the real one (the
              # opponent's turn, the own standby phase), whose damage must not end it; the planner measures the
              # difference at its first decision and judges with the real values (planner.Search.lp_shift).
              "lps": [max(1, int(opp.get("lp", 8000))) + LP_OFFSET, max(1, int(me.get("lp", 8000))) + LP_OFFSET],
              "flags": int(K.DUEL_MODE_MR5 | K.DUEL_PSEUDO_SHUFFLE), "setup": setup[:120]}
    return config, planted
