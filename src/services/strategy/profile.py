"""What a deck aims at, and what a position is worth for it: the weights of the engine's evaluation.

The profile is derived from the deck's cards (their roles and kinds), never from a list of archetypes. The same
weights are used by the computer opponent, the Deck Advisor's and Generator's line analysis and the full-duel
simulation, so that "a good turn" means the same everywhere.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Dict, Iterable, Optional

from src.services.strategy.roles import EXTRA_TYPES, TYPE_FUSION, TYPE_LINK, TYPE_RITUAL, TYPE_SYNCHRO, TYPE_XYZ, roles_of

# Every term of the evaluation (duel_service/strategy/evaluate.py), per unit.
BASE_WEIGHTS: Dict[str, float] = {
    "damage": 1.0,           # per 1000 LP the opponent lost
    "my_lp": 0.35,           # per 1000 own LP
    "my_monster": 0.9,       # per own monster on the field
    "my_power": 0.6,         # per 1000 ATK of the own two strongest monsters
    "extra_body": 0.6,       # per own Extra Deck monster on the field
    "opp_monster": 1.0,      # per opponent monster (negative)
    "opp_power": 0.5,        # per 1000 ATK of the opponent's two strongest (negative)
    "my_set": 0.45,          # per own set Spell/Trap
    "opp_set": 0.35,         # per opponent set Spell/Trap (negative)
    "hand": 0.45,            # per card in the own hand (resources kept for later turns)
    "opp_hand": 0.2,         # per card in the opponent's hand (negative)
    "interrupt_field": 1.2,  # per own interruption on the field (a set trap, a quick negation)
    "interrupt_hand": 0.8,   # per own hand trap in the hand
    "grave": 0.08,           # per own monster in the GY (material and revival)
    "win_piece": 0.0,        # per different card of an alternate win condition held
    "threat": 0.8,           # the opponent's board as a share of own LP it can take next turn (negative)
    "deck_out": 0.5,         # per card below ten in the own Deck, three times more below five (negative)
}

PROFILES: Dict[str, Dict[str, float]] = {
    "beatdown": {"damage": 1.3, "my_power": 0.8, "opp_monster": 1.2},
    "combo": {"extra_body": 0.9, "interrupt_field": 1.6, "my_monster": 1.0, "hand": 0.35},
    "control": {"hand": 0.7, "opp_hand": 0.35, "opp_monster": 1.3, "my_set": 0.7, "interrupt_field": 1.5, "damage": 0.7},
    "burn": {"damage": 1.8, "my_lp": 0.5, "my_monster": 0.5, "my_power": 0.3, "threat": 1.0},
    "alt_win": {"win_piece": 3.0, "hand": 0.6, "damage": 0.4, "threat": 1.2, "my_set": 0.6},
    "stall": {"my_lp": 0.8, "threat": 1.4, "my_set": 0.7, "damage": 0.5},
}


def weights_for(profile: str) -> Dict[str, float]:
    return {**BASE_WEIGHTS, **PROFILES.get(profile, {})}


def deck_profile(main: Iterable[int], extra: Iterable[int], card_info: Callable[[int], Optional[Any]]) -> Dict[str, Any]:
    """The deck's profile and the evidence for it (counts of roles and kinds), from its cards only."""
    main, extra = [int(c) for c in main], [int(c) for c in extra]
    roles: Counter = Counter()
    kinds: Counter = Counter()
    for code in main + extra:
        card = card_info(code)
        if card is None:
            continue
        for role in roles_of(card):
            roles[role] += 1
        kind = int(getattr(card, "type", 0) or 0)
        for name, bit in (("fusion", TYPE_FUSION), ("synchro", TYPE_SYNCHRO), ("xyz", TYPE_XYZ), ("link", TYPE_LINK),
                          ("ritual", TYPE_RITUAL)):
            if kind & bit:
                kinds[name] += 1
        if kind & EXTRA_TYPES == 0 and kind & 0x1:
            kinds["main_monster"] += 1
    n = max(1, len(main))
    share = {k: roles[k] / n for k in ("burn", "win", "interrupt", "search", "special_summon", "monster", "trap", "lock")}
    if roles["win"] >= 3:
        name = "alt_win"
    elif share["burn"] >= 0.25:
        name = "burn"
    elif share["lock"] >= 0.12 and share["trap"] >= 0.2:
        name = "stall"
    elif share["special_summon"] >= 0.35 and (share["search"] >= 0.12 or len(extra) >= 10):
        name = "combo"
    elif share["interrupt"] + share["trap"] >= 0.35:
        name = "control"
    else:
        name = "beatdown"
    return {"profile": name, "weights": weights_for(name), "roles": dict(roles), "kinds": dict(kinds),
            "extra_deck": len(extra) > 0}
