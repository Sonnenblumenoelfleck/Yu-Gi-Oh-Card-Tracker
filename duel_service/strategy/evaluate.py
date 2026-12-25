# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""What a position is worth for one player: a sum of terms, each with a weight the app sends.

The terms and their meaning are listed in src/services/strategy/profile.py (BASE_WEIGHTS); the weights depend on
what the deck aims at. Roles (``{code: [role, ...]}``) come from the app as well, read from the cards' texts.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from .. import constants as K

WIN = 1000.0


def _power(card: Dict[str, Any]) -> int:
    atk, defense = int(card.get("atk", 0) or 0), int(card.get("def", 0) or 0)
    if atk < 0:
        atk = 0
    return atk if int(card.get("pos", 1)) & K.POS_ATTACK else max(atk // 2, defense // 2)


def _has(roles: Mapping[str, Sequence[str]], code: int, role: str) -> bool:
    return role in (roles.get(str(code)) or ())


def terms(snapshot: Dict[str, Any], me: int, roles: Mapping[str, Sequence[str]]) -> Dict[str, float]:
    """The raw terms (before weights), so that tests and reports can see what a value is made of."""
    players = snapshot["players"]
    mine, opp = players[me], players[1 - me]
    my_mons = [c for c in mine.get("mzone") or [] if c]
    opp_mons = [c for c in opp.get("mzone") or [] if c]
    my_st = [c for c in (mine.get("szone") or [])[:5] if c]
    opp_st = [c for c in (opp.get("szone") or [])[:5] if c]
    hand = [c for c in mine.get("hand") or [] if c]
    field_codes = [int(c.get("code", 0)) for c in my_mons + my_st]
    my_top = sorted((_power(c) for c in my_mons), reverse=True)[:2]
    opp_top = sorted((_power(c) for c in opp_mons), reverse=True)[:2]
    opp_attackers = sorted((int(c.get("atk", 0) or 0) for c in opp_mons
                            if int(c.get("pos", 1)) & K.POS_FACEUP_ATTACK), reverse=True)[:3]
    my_lp = max(0, int(mine.get("lp", 0)))
    interrupt_field = sum(1 for c in my_mons if not int(c.get("pos", 1)) & K.POS_FACEDOWN
                          and _has(roles, int(c.get("code", 0)), "interrupt"))
    interrupt_field += sum(1 for c in my_st if int(c.get("pos", 1)) & K.POS_FACEDOWN
                           and _has(roles, int(c.get("code", 0)), "interrupt"))
    win_codes = {int(c.get("code", 0)) for c in hand} | set(field_codes)
    return {
        "damage": -int(opp.get("lp", 0)) / 1000.0,
        "my_lp": my_lp / 1000.0,
        "my_monster": float(len(my_mons)),
        "my_power": sum(my_top) / 1000.0,
        "extra_body": float(sum(1 for c in my_mons if int(c.get("type", 0) or 0) & K.TYPES_EXTRA_DECK)),
        "opp_monster": -float(len(opp_mons)),
        "opp_power": -sum(opp_top) / 1000.0,
        "my_set": float(sum(1 for c in my_st if int(c.get("pos", 1)) & K.POS_FACEDOWN)),
        "opp_set": -float(sum(1 for c in opp_st if int(c.get("pos", 1)) & K.POS_FACEDOWN)),
        "hand": float(len(hand)),
        "opp_hand": -float(len([c for c in opp.get("hand") or [] if c])),
        "interrupt_field": float(interrupt_field),
        "interrupt_hand": float(sum(1 for c in hand if _has(roles, int(c.get("code", 0)), "hand_trap"))),
        "grave": float(sum(1 for c in mine.get("grave") or [] if c and int(c.get("type", 0) or 0) & K.TYPE_MONSTER)),
        "win_piece": float(sum(1 for code in win_codes if _has(roles, code, "win"))),
        "threat": -min(2.0, sum(opp_attackers) / max(1, my_lp)),
        # Running out of cards loses the duel: felt from ten cards on, steeply below five.
        "deck_out": -float(max(0, 10 - int(mine.get("deck_count", 10) or 0)) + 3 * max(0, 5 - int(mine.get("deck_count", 10) or 0))),
    }


def evaluate(snapshot: Dict[str, Any], me: int, weights: Mapping[str, float], roles: Mapping[str, Sequence[str]],
             result: Optional[Dict[str, Any]] = None, lp_shift: Sequence[int] = (0, 0)) -> float:
    """``lp_shift``: what to take off each player's life points (the offset of a built duel, see determinize.py);
    a player whose life points are then gone has lost."""
    if result is None and any(lp_shift):
        snapshot = dict(snapshot, players=[dict(p, lp=int(p.get("lp", 0)) - int(s)) for p, s in zip(snapshot["players"], lp_shift)])
        if snapshot["players"][1 - me]["lp"] <= 0:
            return WIN
        if snapshot["players"][me]["lp"] <= 0:
            # Lost, graded: a line that loses by less (or keeps more) is still worse than any that does not lose,
            # but better than one that loses by more, so that a player facing defeat still defends.
            rest = sum(float(weights.get(n, 0.0)) * v for n, v in terms(snapshot, me, roles).items())
            return -WIN / 2 + max(-WIN / 4, min(WIN / 4, rest))
    if result is not None:
        winner = result.get("winner")
        if winner == me:
            return WIN
        if winner in (0, 1):
            return -WIN
        return 0.0
    raw = terms(snapshot, me, roles)
    return round(sum(float(weights.get(name, 0.0)) * value for name, value in raw.items()), 4)


def explain(snapshot: Dict[str, Any], me: int, weights: Mapping[str, float], roles) -> List[Dict[str, Any]]:
    raw = terms(snapshot, me, roles)
    return [{"term": k, "raw": round(v, 3), "weight": weights.get(k, 0.0), "value": round(v * float(weights.get(k, 0.0)), 3)}
            for k, v in raw.items() if v]
