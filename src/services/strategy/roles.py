"""What a card does, read from its text: generic, for every card, without lists of archetypes.

The roles are deliberately coarse; they decide what a position is worth (an interruption on the field, a search
in the hand), not how a card is played: how it is played is found by the engine's search, which only tries what the
rules allow.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, FrozenSet, Iterable, Optional

TYPE_MONSTER, TYPE_SPELL, TYPE_TRAP = 0x1, 0x2, 0x4
TYPE_NORMAL, TYPE_EFFECT, TYPE_FUSION, TYPE_RITUAL = 0x10, 0x20, 0x40, 0x80
TYPE_SYNCHRO, TYPE_XYZ, TYPE_LINK, TYPE_TOKEN = 0x2000, 0x800000, 0x4000000, 0x4000
TYPE_QUICKPLAY, TYPE_CONTINUOUS, TYPE_COUNTER = 0x10000, 0x20000, 0x100000
EXTRA_TYPES = TYPE_FUSION | TYPE_SYNCHRO | TYPE_XYZ | TYPE_LINK

_PATTERNS = {
    "negate": re.compile(r"\bnegate\b", re.I),
    "destroy": re.compile(r"\bdestroy\b", re.I),
    "banish": re.compile(r"\bbanish\b", re.I),
    "bounce": re.compile(r"\breturn (?:it|that card|that monster|them|those cards|.{0,40}?) to the (?:hand|Deck)\b", re.I),
    "search": re.compile(r"\badd .{0,80}?from your (?:Deck|GY|Graveyard) to your hand\b", re.I),
    "draw": re.compile(r"\bdraw \d+ cards?\b|\bdraw 1 card\b", re.I),
    "special_summon": re.compile(r"\bSpecial Summon\b", re.I),
    "burn": re.compile(r"\binflict (?:\d+|damage|that much) .{0,40}?damage\b|\binflict \d+ damage\b", re.I),
    "gain_lp": re.compile(r"\bgain \d+ LP\b|\bgain LP\b|\bgain Life Points\b", re.I),
    "win": re.compile(r"\byou win the Duel\b|\bwin the Duel\b", re.I),
    "protect": re.compile(r"cannot be (?:destroyed|targeted)\b", re.I),
    "quick": re.compile(r"\(Quick Effect\)", re.I),
    # Used from the hand: discarded or sent as the cost (a monster's effect that starts in the hand).
    "from_hand": re.compile(r"\b(?:discard|send) this card(?: from your hand)?\b|\bfrom your hand\b.{0,40}?\bQuick Effect\b", re.I),
    "lock": re.compile(r"\b(?:cannot|can't) (?:Special Summon|activate|attack|Normal Summon)\b", re.I),
    "self_restrict": re.compile(r"\byou cannot (?:Special Summon|Normal Summon|activate|conduct your Battle Phase)\b"
                                r"|\bfor the rest of this turn,? you cannot\b", re.I),
}

Roles = FrozenSet[str]


def roles_of(card: Any) -> Roles:
    """Roles of one card (an object with ``type`` and ``desc``, as ``EngineCard``)."""
    if card is None:
        return frozenset()
    text = getattr(card, "desc", "") or ""
    kind = int(getattr(card, "type", 0) or 0)
    found = {name for name, pattern in _PATTERNS.items() if pattern.search(text)}
    if kind & TYPE_MONSTER:
        found.add("monster")
        if kind & EXTRA_TYPES:
            found.add("extra")
        if kind & TYPE_NORMAL and not kind & TYPE_EFFECT:
            found.add("vanilla")
    elif kind & TYPE_SPELL:
        found.add("spell")
    elif kind & TYPE_TRAP:
        found.add("trap")
    # An interruption: something that stops the opponent, at the opponent's time.
    stops = found & {"negate", "destroy", "banish", "bounce"}
    if stops and (kind & TYPE_TRAP or kind & (TYPE_QUICKPLAY | TYPE_COUNTER) or "quick" in found):
        found.add("interrupt")
    if "from_hand" in found and "quick" in found and stops and kind & TYPE_MONSTER:
        found.add("hand_trap")
    found.discard("from_hand")
    if "self_restrict" in found:
        found.discard("lock")
    return frozenset(found)


def role_map(codes: Iterable[int], card_info: Callable[[int], Optional[Any]]) -> Dict[str, list]:
    """Roles of the given cards, for a request to the engine's planner (JSON: code -> sorted roles)."""
    out: Dict[str, list] = {}
    for code in set(int(c) for c in codes if c):
        roles = roles_of(card_info(code))
        if roles:
            out[str(code)] = sorted(roles)
    return out
