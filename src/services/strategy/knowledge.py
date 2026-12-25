"""What a player knows: the only input a plan for that player is made from (the information firewall).

``knowledge_from_view`` reads the view the player's seat gets (already redacted by
``src.services.duel.visibility``: the opponent's hand, set cards, Deck order and Extra Deck are hidden there) and the
player's own deck list, which a person at the table knows as well. Nothing else goes into a planning request: the
engine's planner builds its positions from this alone (duel_service/strategy/determinize.py), so it cannot look at
hidden cards even by accident. ``tests/test_strategy_knowledge.py`` checks that two duels which differ only in hidden
cards give the same knowledge.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

LOCATION_OVERLAY = 0x80
PHASES = {0x04: "main1", 0x08: "battle", 0x10: "battle", 0x20: "battle", 0x40: "battle", 0x80: "battle", 0x100: "main2"}


def _slot(card: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if card is None:
        return None
    hidden = bool(card.get("hidden")) or not card.get("code")
    out = {"code": 0 if hidden else int(card["code"]), "pos": int(card.get("pos", 0))}
    overlay = card.get("overlay")
    if isinstance(overlay, list) and not hidden:
        out["overlay"] = [int(c) for c in overlay if c]
    elif card.get("overlay_count"):
        out["overlay"] = [0] * int(card["overlay_count"])
    return out


def _codes(cards: Iterable[Optional[Dict[str, Any]]]) -> List[int]:
    return [int(c["code"]) for c in cards if c and c.get("code") and not c.get("hidden")]


def knowledge_from_view(view: Dict[str, Any], deck: Dict[str, List[int]], *, normal_summon_used: bool = False) -> Dict[str, Any]:
    """The knowledge of the player whose redacted view this is (``view["engine_player"]``)."""
    state = view.get("state") or {}
    me = view.get("engine_player")
    players = state.get("players") or []
    if me not in (0, 1) or len(players) != 2:
        raise ValueError("a seated player's view is needed")
    mine, theirs = players[me], players[1 - me]
    seen_main: Counter = Counter()
    for key in ("hand", "mzone", "szone", "grave", "removed"):
        for card in mine.get(key) or []:
            if card and card.get("code") and not card.get("hidden"):
                seen_main[int(card["code"])] += 1
            for code in (card or {}).get("overlay") or []:
                if code:
                    seen_main[int(code)] += 1
    main_left = Counter(int(c) for c in deck.get("main") or [])
    main_left.subtract(seen_main)  # cards from the Extra Deck or tokens are not in it: they only go below zero
    deck_count = int(mine.get("deck_count", 0) or 0)
    remaining = sorted(c for c, n in main_left.items() for _ in range(max(0, n)))
    extra_seen = _codes(mine.get("extra") or [])
    knowledge = {
        "phase": PHASES.get(int(state.get("phase", 0) or 0), "main1"),
        "turn": int(state.get("turn", 0) or 0),
        "me": {
            "lp": int(mine.get("lp", 8000)),
            "hand": _codes(mine.get("hand") or []),
            "mzone": [_slot(c) for c in (mine.get("mzone") or [])],
            "szone": [_slot(c) for c in (mine.get("szone") or [])],
            "grave": _codes(mine.get("grave") or []),
            "removed": [_slot(c) for c in mine.get("removed") or [] if c],
            # The Deck's order is never known; what may be in it is: the list minus what is elsewhere. If that is
            # more than the Deck holds (cards banished face-down, taken by the opponent), the planner samples
            # ``deck_count`` of them in each of its worlds.
            "deck": remaining,
            "deck_count": deck_count,
            "extra": extra_seen if extra_seen else [int(c) for c in deck.get("extra") or []][: len(mine.get("extra") or [])],
            "normal_summon_used": bool(normal_summon_used),
        },
        "opp": {
            "lp": int(theirs.get("lp", 8000)),
            "mzone": [_slot(c) for c in (theirs.get("mzone") or [])],
            "szone": [_slot(c) for c in (theirs.get("szone") or [])],
            "grave": _codes(theirs.get("grave") or []),
            "removed": [_slot(c) for c in theirs.get("removed") or [] if c],
            "hand_count": len(theirs.get("hand") or []),
            "deck_count": int(theirs.get("deck_count", 0) or 0),
            "extra_count": len(theirs.get("extra") or []),
            "extra_faceup": _codes(c for c in theirs.get("extra") or [] if c and not c.get("hidden")),
            # Cards the opponent showed in this duel (public: used, revealed): what its hand may hold again.
            "seen": sorted(set(_codes(theirs.get("grave") or []) + _codes(theirs.get("removed") or []))),
        },
    }
    return knowledge
