"""Fictional card pool (original texts in standard card-text grammar) for Deck Advisor tests."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from src.services.advisor.builder import build
from src.services.advisor.index import AdvisorIndex


def card(cid: int, name: str, type_: str, desc: str, race: str = "Pyro", attribute: Optional[str] = "FIRE",
         level: Optional[int] = 4, atk: Optional[int] = 1000, def_: Optional[int] = 1000, archetype: Optional[str] = None,
         linkval: Optional[int] = None, typeline: Optional[List[str]] = None, sets: Optional[List[str]] = None,
         frame: Optional[str] = None) -> Dict[str, Any]:
    is_monster = "Monster" in type_
    return {
        "id": cid, "name": name, "type": type_, "desc": desc,
        "frameType": frame or ("spell" if "Spell" in type_ else "trap" if "Trap" in type_ else
                               "link" if "Link" in type_ else "xyz" if "XYZ" in type_ else
                               "synchro" if "Synchro" in type_ else "fusion" if "Fusion" in type_ else
                               "normal" if type_ == "Normal Monster" else "effect"),
        "race": race, "attribute": attribute if is_monster else None, "level": level if is_monster else None,
        "atk": atk if is_monster else None, "def": def_ if is_monster and "Link" not in type_ else None,
        "linkval": linkval, "archetype": archetype, "typeline": typeline, "alt_ids": [],
        "card_sets": [{"set_name": s, "set_code": f"{s[:4].upper()}-EN001", "set_rarity": "Common"} for s in (sets or [])],
    }


EMBER = "Emberling"


def pool() -> List[Dict[str, Any]]:
    return [
        card(1001, "Emberling Scout", "Effect Monster",
             'If this card is Normal or Special Summoned: You can add 1 "Emberling" card from your Deck to your hand, '
             'except "Emberling Scout". You can only use this effect of "Emberling Scout" once per turn.',
             archetype=EMBER, level=3, sets=["Ember Pack"]),
        card(1002, "Emberling Ashen", "Effect Monster",
             'If this card is sent to the GY: You can Special Summon 1 "Emberling" monster from your Deck, except '
             '"Emberling Ashen".', archetype=EMBER, level=1, sets=["Ember Pack"]),
        card(1003, "Emberling Brazier", "Spell Card",
             'Send 1 "Emberling" monster from your Deck to the GY. You cannot Special Summon monsters from the Extra '
             'Deck, except FIRE monsters, the turn you activate this card.', race="Normal", archetype=EMBER,
             sets=["Ember Pack"]),
        card(1004, "Emberling Warden", "Effect Monster",
             'If you control an "Emberling" monster: You can Special Summon this card from your hand.',
             archetype=EMBER, level=4, atk=1800, sets=["Ember Pack"]),
        card(1005, "Cinder Courier", "Effect Monster",
             'You can discard 1 card; add 1 Pyro monster with 1000 or less ATK from your Deck to your hand.',
             level=4, sets=["Other Pack"]),
        card(1006, "Kindling Wisp", "Effect Monster",
             'If this card is discarded: You can add 1 "Emberling Scout" from your Deck to your hand.', level=2,
             sets=["Other Pack"]),
        card(1007, "Blaze Herald", "Effect Monster",
             'If a FIRE monster you control is destroyed: You can Special Summon this card from your GY.',
             level=4, sets=["Other Pack"]),
        card(1010, "Emberling Pyre Lord", "Link Monster",
             '2 FIRE monsters\nIf this card is Link Summoned: You can target 1 card your opponent controls; destroy it.',
             archetype=EMBER, level=None, linkval=2, typeline=["Pyro", "Link", "Effect"], def_=None),
        card(1011, "Grey Rank Knight", "XYZ Monster",
             '2 Level 4 monsters\nOnce per turn: You can detach 1 material from this card; destroy 1 card on the field.',
             race="Warrior", attribute="EARTH", level=4, typeline=["Warrior", "Xyz", "Effect"]),
        card(1012, "Water Lock Leviathan", "Link Monster",
             '2 WATER monsters\nYou cannot Special Summon monsters, except WATER monsters.', race="Aqua",
             attribute="WATER", level=None, linkval=2, typeline=["Aqua", "Link", "Effect"]),
        card(1020, "Quiet Veil", "Effect Monster",
             'When your opponent activates a card or effect (Quick Effect): You can discard this card; negate that '
             'effect.', race="Fairy", attribute="LIGHT", level=3, sets=["Staple Set", "Staple Set 2", "Staple Set 3"]),
        card(1021, "Graveless Mist", "Trap Card",
             'Any card sent to the GY is banished instead.', race="Continuous", sets=["Staple Set"]),
        card(1022, "Forbidden Flame", "Spell Card", 'Draw 2 cards.', race="Normal"),
        card(1023, "Unrelated Same-Set Beast", "Effect Monster",
             'If this card is Normal Summoned: Gain 500 LP.', race="Beast", attribute="EARTH", level=4,
             sets=["Ember Pack"]),
        card(1024, "Ashen Dragon", "Normal Monster", '"An ancient dragon."', race="Dragon", attribute="DARK", level=8,
             atk=2800),
        card(1040, "Tidegate Recall", "Spell Card",
             'Add 1 "Emberling" card from your Deck to your hand. You cannot Special Summon monsters, except WATER '
             'monsters, the turn you activate this card.', race="Normal"),
        card(1041, "Ashfall Seal", "Trap Card",
             'Any card sent to the GY is banished instead. Once per turn: You can add 1 "Emberling" card from your '
             'Deck to your hand.', race="Continuous"),
        card(1030, "Emberling Scout", "Effect Monster",  # alternate password stored as a separate entry
             'If this card is Normal or Special Summoned: You can add 1 "Emberling" card from your Deck to your hand, '
             'except "Emberling Scout". You can only use this effect of "Emberling Scout" once per turn.',
             archetype=EMBER, level=3),
    ]


FACTS = {
    "format": "openyugi-card-facts/1", "extractor": 1, "bundle": "test-bundle",
    "setnames": {"0x500": EMBER},
    "cards": {"1001": {"set": [0x500], "series": [0x500]}, "1002": {"set": [0x500]}, "1003": {"set": [0x500]},
              "1004": {"set": [0x500]}, "1010": {"set": [0x500]}, "1030": {"set": [0x500]},
              "1006": {"names": [1001]}},
}


def make_index(facts: Optional[Dict[str, Any]] = FACTS, cards: Optional[List[Dict[str, Any]]] = None) -> AdvisorIndex:
    data = build(cards or pool(), facts)
    data["meta"]["fingerprint"] = "test"
    return AdvisorIndex(json.loads(json.dumps(data)))
