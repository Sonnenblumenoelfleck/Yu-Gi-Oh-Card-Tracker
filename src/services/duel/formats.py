"""Duel formats: engine rule flags, starting values, deck limits and banlists.

Engine duel-option bits mirror ocgcore's documented API constants.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

DUEL_ATTACK_FIRST_TURN = 0x2
DUEL_PSEUDO_SHUFFLE = 0x10
MR5 = 0x800 | 0x2000 | 0x4000 | 0x8000 | 0x20000
MR1 = 0x100 | 0x200 | 0x400 | 0x40000 | 0x10000 | 0x80000
MR2 = 0x200 | 0x400 | 0x40000 | 0x10000 | 0x80000
MR3 = 0x800 | 0x1000 | 0x40000 | 0x10000 | 0x80000
MR4 = 0x800 | 0x2000 | 0x40000 | 0x10000 | 0x80000
# EDOPro's "TCG rulings" option: MR5 + DUEL_TCG_SEGOC_NONPUBLIC
TCG_SEGOC_NONPUBLIC = 0x100000000
# EDOPro DUEL_MODE_GOAT: MR1 + fast-effect ignition, traps in new chain, 6-step battle step, private-knowledge
# triggers, equip handling, 0-ATK destruction, attack replays, single chain in damage substep, reposition rule,
# TCG SEGOC (non-public and first-trigger)
MODE_GOAT = (MR1 | 0x400000000 | 0x4 | 0x8 | 0x20 | 0x8000000 | 0x10000000 | 0x20000000 | 0x40000000 | 0x80000000
             | 0x100000000 | 0x200000000)
TYPE_XYZ, TYPE_PENDULUM, TYPE_LINK = 0x800000, 0x1000000, 0x4000000


@dataclass(frozen=True)
class DuelFormat:
    key: str
    label: str
    flags: int
    banlist_prefix: Optional[str]
    script_set: str = "official"
    lp: int = 8000
    hand: int = 5
    draw: int = 1
    main_min: int = 40
    main_max: int = 60
    extra_max: int = 15
    side_max: int = 15
    max_copies: int = 3
    status: str = "supported"
    note: str = ""
    forbidden_types: int = 0   # card types the Master Rule does not allow (e.g. Link in MR1)
    banlist_day: Optional[str] = None   # the ban list in force on this day (historical formats)
    pool_region: Optional[str] = None   # only cards released in this region (eu, na, ocg)...
    pool_day: Optional[str] = None      # ...on or before this day (src/services/duel/historical.py)


FORMATS: Dict[str, DuelFormat] = {
    "tcg": DuelFormat("tcg", "TCG (Master Rule, TCG banlist)", MR5 | TCG_SEGOC_NONPUBLIC, "TCG"),
    "ocg": DuelFormat("ocg", "OCG (Master Rule, OCG banlist)", MR5, "OCG"),
    "casual": DuelFormat("casual", "Casual (Master Rule, no banlist)", MR5 | TCG_SEGOC_NONPUBLIC, None,
                         main_min=20, main_max=60, max_copies=3,
                         note="No banlist; reduced minimum deck size for practice."),
    "unrestricted": DuelFormat("unrestricted", "Unrestricted test (any cards, any count)", MR5 | TCG_SEGOC_NONPUBLIC,
                               None,
                               main_min=1, main_max=200, extra_max=100, side_max=100, max_copies=99,
                               status="testing", note="For testing only, e.g. Pot of Greed."),
    "goat": DuelFormat("goat", "GOAT (experimental)", MODE_GOAT, "Goat", script_set="goat",
                       status="experimental", forbidden_types=TYPE_XYZ | TYPE_PENDULUM | TYPE_LINK,
                       note="Uses Project Ignis GOAT scripts and Master Rule 1 flags. Not a complete GOAT ruleset "
                            "(historical rulings, PSCT and errata are only partially covered)."),
}

UNSUPPORTED_FORMATS = {
    "edison": "Edison as a format of its own needs historical card behaviour that the pinned CardScripts do not "
              "provide. Its card pool, ban list and rule are available as a day in the past (historical, North "
              "American TCG, a day after the March 2010 list) once that list is among the ban lists; cards then "
              "behave as they do today.",
    "rush": "Rush Duels are out of scope.",
}


def get_format(key: str) -> DuelFormat:
    if isinstance(key, str) and key.startswith("historical:"):
        from src.services.duel.historical import build  # a day and a region; raises ValueError for a bad key
        return build(key)
    return FORMATS.get(key) or FORMATS["tcg"]
