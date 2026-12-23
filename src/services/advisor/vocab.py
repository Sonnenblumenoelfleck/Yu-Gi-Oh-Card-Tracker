"""Shared vocabulary for the Deck Advisor: card kinds, attributes, races and action codes."""
from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

# ----------------------------------------------------------------------------- card kinds (bit flags)
MONSTER = 1 << 0
SPELL = 1 << 1
TRAP = 1 << 2
NORMAL = 1 << 3        # Normal Monster
EFFECT = 1 << 4
TUNER = 1 << 5
FUSION = 1 << 6
SYNCHRO = 1 << 7
XYZ = 1 << 8
LINK = 1 << 9
RITUAL = 1 << 10
PENDULUM = 1 << 11
FLIP = 1 << 12
GEMINI = 1 << 13
UNION = 1 << 14
SPIRIT = 1 << 15
TOON = 1 << 16
TOKEN = 1 << 17
S_NORMAL = 1 << 18     # Normal Spell / Normal Trap
S_QUICK = 1 << 19      # Quick-Play Spell
S_CONT = 1 << 20       # Continuous Spell/Trap
S_FIELD = 1 << 21
S_EQUIP = 1 << 22
S_RITUAL = 1 << 23     # Ritual Spell
T_COUNTER = 1 << 24
EXTRA = FUSION | SYNCHRO | XYZ | LINK

KIND_NAMES: Dict[int, str] = {
    MONSTER: "monster", SPELL: "Spell", TRAP: "Trap", NORMAL: "Normal Monster", EFFECT: "Effect Monster",
    TUNER: "Tuner", FUSION: "Fusion", SYNCHRO: "Synchro", XYZ: "Xyz", LINK: "Link", RITUAL: "Ritual",
    PENDULUM: "Pendulum", FLIP: "Flip", GEMINI: "Gemini", UNION: "Union", SPIRIT: "Spirit", TOON: "Toon",
    TOKEN: "Token", S_QUICK: "Quick-Play", S_CONT: "Continuous", S_FIELD: "Field", S_EQUIP: "Equip",
    S_RITUAL: "Ritual Spell", T_COUNTER: "Counter",
}

ATTRIBUTES: Dict[str, int] = {"EARTH": 1, "WATER": 2, "FIRE": 4, "WIND": 8, "LIGHT": 16, "DARK": 32, "DIVINE": 64}
ATTRIBUTE_NAMES = {v: k for k, v in ATTRIBUTES.items()}

RACE_LIST: List[str] = [
    "Warrior", "Spellcaster", "Fairy", "Fiend", "Zombie", "Machine", "Aqua", "Pyro", "Rock", "Winged Beast",
    "Plant", "Insect", "Thunder", "Dragon", "Beast", "Beast-Warrior", "Dinosaur", "Fish", "Sea Serpent",
    "Reptile", "Psychic", "Divine-Beast", "Creator God", "Wyrm", "Cyberse", "Illusion",
]
RACES: Dict[str, int] = {name: 1 << i for i, name in enumerate(RACE_LIST)}
RACE_NAMES = {v: k for k, v in RACES.items()}

# ----------------------------------------------------------------------------- actions
# An action is something a card's text does (or needs) with a set of cards described by a predicate.
A_SEARCH = 1        # add from Deck to hand
A_SALVAGE = 2       # add from GY / banishment to hand
A_RECRUIT = 3       # Special Summon from Deck
A_REVIVE = 4        # Special Summon from GY / banishment
A_SS_HAND = 5       # Special Summon (another card) from hand
A_SS_EXTRA = 6      # Special Summon from Extra Deck (not a Fusion/Synchro/... Summon)
A_MILL = 7          # send from Deck / Extra Deck to GY
A_DUMP = 8          # send from hand / field to GY
A_DISCARD = 9       # discard
A_BANISH_OWN = 10   # banish own cards (GY / field / hand / Deck)
A_DESTROY_OWN = 11  # destroy own cards
A_TRIBUTE = 12      # Tribute own monsters
A_FUSION = 13       # performs a Fusion Summon of the described monster(s)
A_SYNCHRO = 14
A_XYZ = 15
A_LINK = 16
A_RITUAL = 17
A_PLACE = 18        # place / Set from Deck or hand onto the field (Continuous Spell/Trap, Field Spell)
A_SHUFFLE_BACK = 19 # return own banished / GY cards to the Deck
A_ATTACH = 20       # attach as Xyz material
A_EQUIP = 21        # equip from Deck/GY/hand
A_COST_BANISH_GY = 22
A_REVEAL = 23       # reveal from hand (cost/condition)
A_TOHAND_EXTRA = 24  # add face-up Pendulum from Extra Deck to hand
A_SELF_GY = 25      # sends / discards / Tributes itself (as a cost)
# events a card benefits from (triggers)
E_SENT_GY = 40      # "If this card is sent to the GY"
E_DISCARDED = 41
E_DESTROYED = 42
E_BANISHED = 43
E_TRIBUTED = 44
E_MATERIAL = 45     # "If this card is sent to the GY as material / used as material"
E_GY_EFFECT = 46    # has an effect that activates from the GY
E_SPELL_ACT = 47    # benefits from Spell/Trap activations
E_OTHER_SENT_GY = 48   # "If a <pred> is sent to your GY"
E_OTHER_DESTROYED = 49
E_OTHER_BANISHED = 50
E_OTHER_SUMMONED = 51  # "If a <pred> is (Normal/Special) Summoned"
E_CONTROL = 52      # condition "If you control a <pred>"
E_IN_GY = 53        # condition "If <pred> is in your GY" / count of cards in GY
E_NORMAL_SUMMONED = 54  # self: "If this card is Normal Summoned" (only)
E_SUMMONED = 55     # self: "If this card is Normal or Special Summoned"
E_FLIPPED = 56
# interaction / board roles
R_NEGATE = 70
R_DESTROY_OPP = 71
R_BANISH_OPP = 72
R_BOUNCE_OPP = 73
R_PROTECT = 74      # protects other cards (predicate)
R_PROTECT_SELF = 75
R_DRAW = 76
R_TOKEN = 77
R_SPIN_OPP = 78     # shuffle opponent's card into the Deck
R_CONTROL_OPP = 79  # take control
R_HAND_TRAP = 80
R_FLOODGATE = 81
R_GY_HATE = 82
R_SS_FLOODGATE = 83
R_BURN = 84
R_ATK_MOD = 85
R_SEND_OPP = 86     # send opponent's card to the GY

ACTION_NAMES: Dict[int, str] = {
    A_SEARCH: "search", A_SALVAGE: "salvage", A_RECRUIT: "recruit", A_REVIVE: "revive", A_SS_HAND: "ss_hand",
    A_SS_EXTRA: "ss_extra", A_MILL: "mill", A_DUMP: "send_to_gy", A_DISCARD: "discard", A_BANISH_OWN: "banish_own",
    A_DESTROY_OWN: "destroy_own", A_TRIBUTE: "tribute", A_FUSION: "fusion_summon", A_SYNCHRO: "synchro_summon",
    A_XYZ: "xyz_summon", A_LINK: "link_summon", A_RITUAL: "ritual_summon", A_PLACE: "place",
    A_SHUFFLE_BACK: "shuffle_back", A_ATTACH: "attach", A_EQUIP: "equip", A_COST_BANISH_GY: "banish_gy_cost",
    A_REVEAL: "reveal", A_TOHAND_EXTRA: "add_from_extra", A_SELF_GY: "self_to_gy",
    E_SENT_GY: "on_sent_to_gy", E_DISCARDED: "on_discarded", E_DESTROYED: "on_destroyed",
    E_BANISHED: "on_banished", E_TRIBUTED: "on_tributed", E_MATERIAL: "on_material", E_GY_EFFECT: "gy_effect",
    E_SPELL_ACT: "on_spell_trap_activation", E_OTHER_SENT_GY: "on_other_sent_to_gy",
    E_OTHER_DESTROYED: "on_other_destroyed", E_OTHER_BANISHED: "on_other_banished",
    E_OTHER_SUMMONED: "on_other_summoned", E_CONTROL: "needs_control", E_IN_GY: "needs_in_gy",
    E_NORMAL_SUMMONED: "on_normal_summon_only", E_SUMMONED: "on_summon", E_FLIPPED: "on_flip",
    R_NEGATE: "negate", R_DESTROY_OPP: "destroy_opponent", R_BANISH_OPP: "banish_opponent",
    R_BOUNCE_OPP: "bounce_opponent", R_PROTECT: "protect", R_PROTECT_SELF: "protect_self", R_DRAW: "draw",
    R_TOKEN: "token", R_SPIN_OPP: "spin_opponent", R_CONTROL_OPP: "take_control", R_HAND_TRAP: "hand_trap",
    R_FLOODGATE: "floodgate", R_GY_HATE: "gy_hate", R_SS_FLOODGATE: "ss_floodgate", R_BURN: "burn",
    R_ATK_MOD: "atk_mod", R_SEND_OPP: "send_opponent",
}

# parts of an effect
P_COND = 1   # activation condition / trigger (before ':')
P_COST = 2   # cost (between ':' and ';')
P_EFF = 3    # effect (after ';')
P_CONT = 4   # continuous / unclassified sentence
P_RESTR = 5  # restriction clause
PART_NAMES = {P_COND: "condition", P_COST: "cost", P_EFF: "effect", P_CONT: "continuous", P_RESTR: "restriction"}

# locations (bit flags)
L_DECK = 1
L_HAND = 2
L_GY = 4
L_BANISHED = 8
L_EXTRA = 16
L_FIELD = 32
LOCATION_WORDS: List[Tuple[str, int]] = [
    ("Extra Deck", L_EXTRA), ("Main Deck", L_DECK), ("Deck", L_DECK), ("hand", L_HAND), ("GY", L_GY),
    ("banishment", L_BANISHED), ("banished", L_BANISHED), ("field", L_FIELD), ("Monster Zone", L_FIELD),
    ("Spell & Trap Zone", L_FIELD),
]

# card-level flags
F_QUICK = 1 << 0           # has a Quick Effect
F_HAND_TRAP = 1 << 1       # activates from the hand on the opponent's turn
F_NS_DEPENDENT = 1 << 2    # main effect needs this card to be Normal Summoned
F_SELF_SS_HAND = 1 << 3    # can Special Summon itself from the hand
F_SELF_SS_GY = 1 << 4      # can Special Summon itself from the GY
F_CANNOT_NS = 1 << 5       # "Cannot be Normal Summoned/Set"
F_SEARCHABLE_STARTER = 1 << 6
F_ONCE_PER_TURN_HARD = 1 << 7  # "You can only activate 1 ... per turn"
F_NO_EFFECT = 1 << 8       # vanilla
F_GY_RELIANT = 1 << 9      # several GY interactions
F_CONTACT_FUSION = 1 << 10  # Fusion Summoned without a Fusion Spell
F_NOMI = 1 << 11           # cannot be Special Summoned except by its own procedure / revive limit
F_OPP_CONDITION = 1 << 12  # needs something from the opponent (situational, often Side Deck)
F_TRAP_SPEED = 1 << 13     # Trap / Quick-Play / Quick Effect usable on the opponent's turn
F_FIELD_UNIQUE = 1 << 14   # Field Spell

# restriction temporality
T_TURN = 1          # for the rest of the turn / the turn you activate
T_WHILE = 2         # while the card is face-up / you control it
T_PERMANENT = 3     # summoning condition / no time limit stated
T_UNKNOWN = 4
TEMPORAL_NAMES = {T_TURN: "for the rest of the turn", T_WHILE: "while the card stays on the field",
                  T_PERMANENT: "permanently", T_UNKNOWN: "for an unstated duration"}

# restriction scopes
S_SS_ALL = 1        # cannot Special Summon, except ...
S_SS_EXTRA = 2      # cannot Special Summon from the Extra Deck, except ...
S_ACTIVATE = 3      # cannot activate (monster effects / cards), except ...
S_NS = 4            # cannot Normal Summon/Set (except ...)
S_ATTACK = 5        # cannot attack / declare attacks (except ...)
SCOPE_NAMES = {S_SS_ALL: "Special Summons", S_SS_EXTRA: "Special Summons from the Extra Deck",
               S_ACTIVATE: "card/effect activations", S_NS: "Normal Summons", S_ATTACK: "attacks"}


def setcode_matches(card_set: int, wanted: int) -> bool:
    """CardScripts semantics of ``Card.IsSetCard``: same base archetype and all sub-archetype bits."""
    return (card_set & 0xFFF) == (wanted & 0xFFF) and (card_set & wanted) == wanted


def kind_from_api(type_str: str, frame: str, race: str) -> int:
    """Kind flags from YGOPRODeck ``type``/``frameType``/``race`` values."""
    t = (type_str or "").lower()
    frame = (frame or "").lower()
    k = 0
    if "spell" in t:
        k |= SPELL
        k |= {"quick-play": S_QUICK, "continuous": S_CONT, "field": S_FIELD, "equip": S_EQUIP,
              "ritual": S_RITUAL}.get((race or "").lower(), S_NORMAL)
        return k
    if "trap" in t:
        k |= TRAP
        k |= {"continuous": S_CONT, "counter": T_COUNTER}.get((race or "").lower(), S_NORMAL)
        return k
    if "token" in t:
        return MONSTER | TOKEN
    k |= MONSTER
    for word, flag in (("normal", NORMAL), ("tuner", TUNER), ("fusion", FUSION), ("synchro", SYNCHRO),
                       ("xyz", XYZ), ("link", LINK), ("ritual", RITUAL), ("pendulum", PENDULUM), ("flip", FLIP),
                       ("gemini", GEMINI), ("union", UNION), ("spirit", SPIRIT), ("toon", TOON)):
        if word in t:
            k |= flag
    if "normal" in frame and not (k & (FUSION | SYNCHRO | XYZ | LINK | RITUAL)):
        k |= NORMAL
    if not (k & NORMAL):
        k |= EFFECT if ("effect" in t or k & (FLIP | GEMINI | UNION | SPIRIT | TOON | TUNER)) else 0
        if k & (FUSION | SYNCHRO | XYZ | LINK | RITUAL) and "effect" not in frame and "normal" not in t:
            k |= EFFECT  # Extra Deck / Ritual monsters with effects (frameType 'fusion' etc.)
    return k


def describe_kinds(bits: int) -> List[str]:
    return [name for flag, name in KIND_NAMES.items() if bits & flag]


def bits_of(values: Iterable[str], table: Dict[str, int]) -> int:
    out = 0
    for v in values:
        out |= table.get(v, 0)
    return out
