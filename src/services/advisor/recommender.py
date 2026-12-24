"""Deck Advisor recommendation engine: deck profiling, candidate retrieval, scoring, conflicts.

Every score is a *heuristic* built from explainable evidence items. Each evidence item
has a criterion, a strength, a confidence class and the exact deck cards involved:

========== ============================================================== ==========
criterion  meaning                                                        default w
========== ============================================================== ==========
direct     the card's effects act on specific cards in the deck           1.00
explicit   explicit name references (card text / CardScripts metadata)    0.90
archetype  membership in / support of the deck's archetypes               0.80
search     the deck can search / Special Summon the card, or vice versa   0.75
combo      trigger pairings (mill -> "if sent to the GY", discard, ...)   0.70
material   Summoning material compatibility                               0.65
consistency more ways to reach many deck cards (searchers, draw)          0.60
coverage   interaction the deck lacks (negation, removal, protection)     0.50
profile    type / attribute / level compatibility                         0.30
cooccur    co-occurrence in the user's own saved decks                    0.25
edition    shared booster sets / editions (weak; never alone)             0.10
========== ============================================================== ==========

Confidence classes: ``direct`` (explicit name or CardScripts metadata), ``parsed``
(structured text analysis of a specific relationship), ``heuristic`` (broad or
statistical signals). Prices and ownership never change synergy scores; they only
filter or re-rank when the user explicitly enables that.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from . import vocab as V
from .index import SRC_SCRIPT, AdvisorIndex

CRITERIA = ["direct", "explicit", "archetype", "search", "combo", "material", "consistency", "coverage", "profile",
            "cooccur", "edition"]
CRITERIA_LABELS = {
    "direct": "Direct effect synergy", "explicit": "Explicit card relationships", "archetype": "Archetype synergy",
    "search": "Search & Special Summon compatibility", "combo": "Combo support", "material": "Summoning materials",
    "consistency": "Consistency", "coverage": "Covers deck weaknesses", "profile": "Type / Attribute / Level fit",
    "cooccur": "Co-occurrence in your decks", "edition": "Shared editions",
}
DEFAULT_WEIGHTS = {"direct": 1.0, "explicit": 0.9, "archetype": 0.8, "search": 0.75, "combo": 0.7, "material": 0.65,
                   "consistency": 0.6, "coverage": 0.5, "profile": 0.3, "cooccur": 0.25, "edition": 0.1}
SUBSTANTIVE = {"direct", "explicit", "archetype", "search", "combo", "material", "consistency", "coverage"}

MODES: Dict[str, Dict[str, Any]] = {
    "balanced": {"label": "Balanced", "mult": {}},
    "archetype": {"label": "Maximum archetype synergy",
                  "mult": {"archetype": 2.0, "explicit": 1.3, "coverage": 0.3, "profile": 0.5}, "pool": "archetype"},
    "combo": {"label": "Combo extension",
              "mult": {"combo": 1.8, "search": 1.5, "material": 1.3, "direct": 1.3, "coverage": 0.4}},
    "consistency": {"label": "Deck consistency", "mult": {"consistency": 2.0, "search": 1.5, "coverage": 0.6}},
    "competitive": {"label": "Competitive improvement",
                    "mult": {"coverage": 1.6, "consistency": 1.4, "profile": 0.3, "edition": 0.0}, "prior": 1.0},
    "interruption": {"label": "Interruption & defence", "mult": {"coverage": 2.5, "archetype": 0.6},
                     "pool": "interaction"},
    "extra": {"label": "Extra Deck optimization", "mult": {"material": 2.0}, "placement": "extra"},
    "budget": {"label": "Budget optimization", "mult": {}, "prefer_cheap": True},
    "owned": {"label": "Owned cards only", "mult": {}, "ownership": "owned"},
    "edition": {"label": "Same edition / booster set", "mult": {"edition": 6.0}, "pool": "edition"},
    "casual": {"label": "Casual & experimental", "mult": {"profile": 2.0, "coverage": 0.5, "combo": 1.3},
               "prior": 0.0},
}

ACTION_STRENGTH = {
    V.A_SEARCH: 1.0, V.A_RECRUIT: 1.0, V.A_REVIVE: 0.8, V.A_SALVAGE: 0.7, V.A_SS_HAND: 0.8, V.A_SS_EXTRA: 0.7,
    V.A_MILL: 0.8, V.A_PLACE: 0.8, V.A_FUSION: 0.9, V.A_SYNCHRO: 0.8, V.A_XYZ: 0.8, V.A_LINK: 0.8, V.A_RITUAL: 0.9,
    V.A_ATTACH: 0.4, V.A_EQUIP: 0.5, V.A_DUMP: 0.5, V.A_DISCARD: 0.35, V.A_BANISH_OWN: 0.3, V.A_TRIBUTE: 0.2,
    V.A_TOHAND_EXTRA: 0.6, V.A_SHUFFLE_BACK: 0.3, V.A_REVEAL: 0.4, V.R_PROTECT: 0.5, V.E_CONTROL: 0.5,
    V.E_OTHER_SENT_GY: 0.7, V.E_OTHER_DESTROYED: 0.5, V.E_OTHER_BANISHED: 0.6, V.E_OTHER_SUMMONED: 0.5,
    V.E_IN_GY: 0.4,
}
MAIN_DECK_CODES = {V.A_SEARCH, V.A_RECRUIT, V.A_SS_HAND, V.A_MILL, V.A_DISCARD, V.A_PLACE, V.A_REVEAL}
ACCESS_CODES = {V.A_SEARCH, V.A_RECRUIT, V.A_REVIVE, V.A_SALVAGE, V.A_SS_HAND, V.A_SS_EXTRA, V.A_PLACE,
                V.A_FUSION, V.A_SYNCHRO, V.A_XYZ, V.A_LINK, V.A_RITUAL, V.A_TOHAND_EXTRA, V.A_EQUIP}
CRITERION_OF = {V.A_SEARCH: "search", V.A_RECRUIT: "search", V.A_REVIVE: "combo", V.A_SALVAGE: "combo",
                V.A_SS_HAND: "combo", V.A_SS_EXTRA: "combo", V.A_MILL: "combo", V.A_PLACE: "search",
                V.A_FUSION: "material", V.A_SYNCHRO: "material", V.A_XYZ: "material", V.A_LINK: "material",
                V.A_RITUAL: "material", V.A_ATTACH: "combo", V.A_EQUIP: "combo", V.A_DUMP: "combo",
                V.A_DISCARD: "combo", V.A_BANISH_OWN: "combo", V.A_TRIBUTE: "combo", V.A_TOHAND_EXTRA: "search",
                V.A_SHUFFLE_BACK: "combo", V.A_REVEAL: "combo", V.R_PROTECT: "combo", V.E_CONTROL: "combo",
                V.E_OTHER_SENT_GY: "combo", V.E_OTHER_DESTROYED: "combo", V.E_OTHER_BANISHED: "combo",
                V.E_OTHER_SUMMONED: "combo", V.E_IN_GY: "combo"}
FORWARD_TEXT = {
    V.A_SEARCH: "adds {cards} from your Deck to your hand", V.A_SALVAGE: "adds {cards} back from your GY",
    V.A_RECRUIT: "Special Summons {cards} from your Deck", V.A_REVIVE: "Special Summons {cards} from your GY",
    V.A_SS_HAND: "Special Summons {cards} from your hand", V.A_SS_EXTRA: "Special Summons {cards} from your Extra Deck",
    V.A_MILL: "sends {cards} from your Deck to the GY", V.A_DUMP: "sends {cards} to the GY",
    V.A_DISCARD: "can discard {cards}", V.A_PLACE: "places/Sets {cards} from your Deck",
    V.A_FUSION: "Fusion Summons {cards}", V.A_SYNCHRO: "Synchro Summons {cards}", V.A_XYZ: "Xyz Summons {cards}",
    V.A_LINK: "Link Summons {cards}", V.A_RITUAL: "Ritual Summons {cards}", V.A_ATTACH: "attaches {cards} as material",
    V.A_EQUIP: "equips {cards}", V.A_BANISH_OWN: "uses {cards} as banish fuel",
    V.A_TRIBUTE: "can Tribute {cards}", V.A_TOHAND_EXTRA: "adds {cards} from your Extra Deck to your hand",
    V.A_SHUFFLE_BACK: "recycles {cards} into your Deck", V.A_REVEAL: "reveals {cards} from your hand",
    V.R_PROTECT: "protects {cards}", V.E_CONTROL: "needs you to control a card like {cards}",
    V.E_OTHER_SENT_GY: "triggers when {cards} are sent to your GY",
    V.E_OTHER_DESTROYED: "triggers when {cards} are destroyed", V.E_OTHER_BANISHED: "triggers when {cards} are banished",
    V.E_OTHER_SUMMONED: "triggers when {cards} are Summoned", V.E_IN_GY: "uses {cards} in your GY",
}
REVERSE_TEXT = {
    V.A_SEARCH: "can add this card from the Deck to your hand", V.A_SALVAGE: "can add this card back from the GY",
    V.A_RECRUIT: "can Special Summon this card from the Deck", V.A_REVIVE: "can Special Summon this card from the GY",
    V.A_SS_HAND: "can Special Summon this card from your hand", V.A_SS_EXTRA: "can Special Summon this card from the Extra Deck",
    V.A_MILL: "can send this card from the Deck to the GY", V.A_DUMP: "can send this card to the GY",
    V.A_DISCARD: "can discard this card", V.A_PLACE: "can place/Set this card from the Deck",
    V.A_FUSION: "can Fusion Summon this card", V.A_SYNCHRO: "can Synchro Summon this card",
    V.A_XYZ: "can Xyz Summon this card", V.A_LINK: "can Link Summon this card", V.A_RITUAL: "can Ritual Summon this card",
    V.A_ATTACH: "can attach this card as material", V.A_EQUIP: "can equip this card",
    V.A_BANISH_OWN: "can banish this card as a cost", V.A_TRIBUTE: "can Tribute this card",
    V.A_TOHAND_EXTRA: "can add this card from the Extra Deck", V.R_PROTECT: "protects this card",
    V.E_CONTROL: "needs a card like this one on the field", V.E_OTHER_SENT_GY: "triggers when this card is sent to the GY",
    V.E_OTHER_DESTROYED: "triggers when this card is destroyed", V.E_OTHER_BANISHED: "triggers when this card is banished",
    V.E_OTHER_SUMMONED: "triggers when this card is Summoned", V.E_IN_GY: "uses this card in the GY",
    V.A_REVEAL: "reveals this card", V.A_SHUFFLE_BACK: "can recycle this card",
}
SELF_TRIGGER_FEEDERS = {
    V.E_SENT_GY: ({V.A_MILL, V.A_DUMP, V.A_DISCARD, V.A_TRIBUTE}, "send this card to the GY, triggering its effect"),
    V.E_DISCARDED: ({V.A_DISCARD}, "discard this card, triggering its effect"),
    V.E_BANISHED: ({V.A_BANISH_OWN}, "banish this card, triggering its effect"),
    V.E_DESTROYED: ({V.A_DESTROY_OWN}, "destroy this card, triggering its effect"),
    V.E_TRIBUTED: ({V.A_TRIBUTE}, "Tribute this card, triggering its effect"),
    V.E_GY_EFFECT: ({V.A_MILL, V.A_DUMP, V.A_DISCARD}, "put this card in the GY, where its effect can be used"),
}
INTERACTION_CODES = {V.R_NEGATE, V.R_HAND_TRAP, V.R_DESTROY_OPP, V.R_BANISH_OPP, V.R_BOUNCE_OPP, V.R_SPIN_OPP,
                     V.R_CONTROL_OPP, V.R_SEND_OPP, V.R_PROTECT}
REMOVAL_CODES = {V.R_DESTROY_OPP, V.R_BANISH_OPP, V.R_BOUNCE_OPP, V.R_SPIN_OPP, V.R_CONTROL_OPP, V.R_SEND_OPP}


# ----------------------------------------------------------------------------- data classes
@dataclass
class Evidence:
    criterion: str
    strength: float
    confidence: str                  # direct | parsed | heuristic
    text: List[Any]                  # str segments and {"card": id} references
    deck_cards: List[int] = field(default_factory=list)
    direction: str = ""              # "card->deck" | "deck->card" | ""

    def as_dict(self) -> Dict[str, Any]:
        return {"criterion": self.criterion, "strength": round(self.strength, 3), "confidence": self.confidence,
                "text": self.text, "deck_cards": self.deck_cards, "direction": self.direction}


@dataclass
class Warning_:
    kind: str                        # restriction | deck_restriction | normal_summon | floodgate | enabler | brick
    severity: float                  # 0..1 penalty applied
    text: List[Any]
    deck_cards: List[int] = field(default_factory=list)
    temporal: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "severity": round(self.severity, 3), "text": self.text,
                "deck_cards": self.deck_cards, "temporal": self.temporal}


@dataclass
class Recommendation:
    card_id: int
    score: float
    criteria: Dict[str, float]
    evidence: List[Evidence]
    warnings: List[Warning_]
    category: str
    placement: str
    quality: str
    in_deck: int
    max_copies: int
    suggested_copies: int
    banlist: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {"card_id": self.card_id, "score": round(self.score, 1),
                "criteria": {k: round(v, 3) for k, v in self.criteria.items() if v > 0},
                "evidence": [e.as_dict() for e in self.evidence], "warnings": [w.as_dict() for w in self.warnings],
                "category": self.category, "placement": self.placement, "quality": self.quality,
                "in_deck": self.in_deck, "max_copies": self.max_copies, "suggested_copies": self.suggested_copies,
                "banlist": self.banlist}


@dataclass
class Options:
    mode: str = "balanced"
    weights: Dict[str, float] = field(default_factory=dict)      # user multipliers 0..2 per criterion
    placement: str = "all"                                         # all | main | extra | side
    limit: int = 40
    banlist: Dict[str, str] = field(default_factory=dict)          # str(card id) -> status
    genesys: bool = False
    include_forbidden: bool = False
    excluded: Set[int] = field(default_factory=set)
    allowed: Optional[Set[int]] = None                             # card ids allowed by explicit filters
    allowed_key: str = ""                                          # cache identity of ``allowed`` (e.g. history rule)
    category: str = ""                                             # filter by category key
    editions: Optional[Dict[int, Set[str]]] = None                 # card id -> set codes (for edition signal)
    edition_pool: Optional[Set[int]] = None                        # card ids printed in selected editions
    cooccurrence: Optional[Dict[int, float]] = None                # card id -> 0..1
    seed_archetypes: List[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- deck profile
def _cards(ids: Sequence[int]) -> List[Any]:
    out: List[Any] = []
    for i, cid in enumerate(ids):
        if i:
            out.append(", " if i < len(ids) - 1 else " and ")
        out.append({"card": int(cid)})
    return out


def _card_list(ids: Sequence[int], limit: int = 4) -> List[Any]:
    ids = list(dict.fromkeys(int(i) for i in ids))
    if len(ids) <= limit:
        return _cards(ids)
    return _cards(ids[:limit - 1]) + [f" and {len(ids) - limit + 1} more"]


def _sat(x: float) -> float:
    return 1.0 - math.exp(-max(0.0, x))


class DeckProfile:
    """Distinct deck cards, copy counts, archetype shares, roles and needs."""

    def __init__(self, ix: AdvisorIndex, main: Sequence[int], extra: Sequence[int], side: Sequence[int] = (),
                 seed_archetypes: Sequence[str] = ()):
        self.ix = ix
        self.unknown: List[int] = []
        self.copies: Counter = Counter()          # idx -> copies (main + extra)
        self.zone_copies: Dict[str, Counter] = {"main": Counter(), "extra": Counter(), "side": Counter()}
        self.input_ids: Dict[int, int] = {}       # idx -> first deck id seen (alt art kept for UI)
        for zone, ids in (("main", main), ("extra", extra), ("side", side)):
            for cid in ids:
                i = ix.idx(cid)
                if i is None:
                    self.unknown.append(int(cid))
                    continue
                self.zone_copies[zone][i] += 1
                self.input_ids.setdefault(i, int(cid))
                if zone != "side":
                    self.copies[i] += 1
        self.seeded = False
        if not self.copies and seed_archetypes:
            self.seeded = True
            for a in seed_archetypes:
                ai = ix.arch_index.get(a)
                if ai is None:
                    continue
                for i in ix.arch_members[ai].tolist():
                    self.copies[i] = 1
                    self.zone_copies["extra" if ix.is_extra[i] else "main"][i] = 1
        self.idx = np.asarray(sorted(self.copies), dtype=np.int64)
        self.total = sum(self.copies.values())
        self.main_total = sum(self.zone_copies["main"].values())
        self.main_monsters = [i for i in self.zone_copies["main"] if ix.is_monster[i]]
        self.monster_copies = sum(self.zone_copies["main"][i] for i in self.main_monsters)
        # archetype shares (main + extra copies)
        arch_copies: Counter = Counter()
        arch_distinct: Counter = Counter()
        for i, n in self.copies.items():
            for a in ix.card_arch[i]:
                arch_copies[a] += n
                arch_distinct[a] += 1
        self.arch_share: Dict[int, float] = {a: c / max(1, self.total) for a, c in arch_copies.items()}
        self.arch_distinct = arch_distinct
        self.main_archetypes: List[int] = []
        self.secondary_archetypes: List[int] = []
        for a, share in sorted(self.arch_share.items(), key=lambda kv: -kv[1]):
            size = ix.arch_members[a].size
            if size < 2:
                continue
            if (share >= 0.15 or arch_distinct[a] >= 4) and arch_distinct[a] >= 2:
                self.main_archetypes.append(a)
            elif share >= 0.06 and arch_distinct[a] >= 2:
                self.secondary_archetypes.append(a)
        for a in seed_archetypes:
            ai = ix.arch_index.get(a)
            if ai is not None and ai not in self.main_archetypes:
                self.main_archetypes.insert(0, ai)
        # monster profile
        self.attr_share: Dict[int, float] = {}
        self.race_share: Dict[int, float] = {}
        self.level_copies: Counter = Counter()
        for i in self.main_monsters:
            n = self.zone_copies["main"][i]
            self.attr_share[int(ix.attr[i])] = self.attr_share.get(int(ix.attr[i]), 0) + n
            self.race_share[int(ix.race[i])] = self.race_share.get(int(ix.race[i]), 0) + n
            if not ix.kind[i] & V.LINK:
                self.level_copies[int(ix.level[i])] += n
        for d in (self.attr_share, self.race_share):
            for k in list(d):
                d[k] /= max(1, self.monster_copies)
        # actions of deck cards
        self.rows = np.concatenate([ix.card_actions[i] for i in self.idx.tolist()]) if self.idx.size else \
            np.zeros(0, dtype=np.int64)
        self.codes_by_card: Dict[int, Set[int]] = defaultdict(set)
        for r in self.rows.tolist():
            self.codes_by_card[int(ix.a_card[r])].add(int(ix.a_code[r]))
        self.roles = {i: card_roles(ix, i, self.codes_by_card.get(i, set())) for i in self.idx.tolist()}
        self.role_copies: Counter = Counter()
        for i, roles in self.roles.items():
            for r in roles:
                self.role_copies[r] += self.zone_copies["main"][i] + (self.zone_copies["extra"][i] if r in (
                    "boss", "removal", "interruption") else 0)
        self.has_fusion_enabler = any(V.A_FUSION in self.codes_by_card.get(i, ()) for i in self.idx.tolist())
        self.extra_idx = [i for i in self.zone_copies["extra"]]
        self.extra_copies = sum(self.zone_copies["extra"].values())
        self.gy_cards = [i for i in self.idx.tolist() if self.codes_by_card.get(i, set()) & {
            V.E_GY_EFFECT, V.A_REVIVE, V.E_SENT_GY, V.A_SALVAGE, V.E_OTHER_SENT_GY} or ix.flags[i] & V.F_SELF_SS_GY]
        self.gy_reliance = sum(self.copies[i] for i in self.gy_cards)
        self.ns_dependent = [i for i in self.main_monsters if self.ix.flags[i] & V.F_NS_DEPENDENT or (
            V.E_NORMAL_SUMMONED in self.codes_by_card.get(i, ()) and not self.ix.flags[i] & V.F_SELF_SS_HAND)]
        self._full_masks: Dict[int, np.ndarray] = {}

    def deck_id(self, i: int) -> int:
        return self.input_ids.get(i, int(self.ix.ids[i]))

    def share_name(self, a: int) -> Tuple[str, float, int]:
        return self.ix.arch_names[a], self.arch_share.get(a, 0.0), self.arch_distinct.get(a, 0)

    def full_mask(self, pred_id: int) -> np.ndarray:
        m = self._full_masks.get(pred_id)
        if m is None:
            m = self.ix.mask(self.ix.preds[pred_id])
            self._full_masks[pred_id] = m
        return m


def card_roles(ix: AdvisorIndex, i: int, codes: Set[int]) -> Set[str]:
    k = int(ix.kind[i])
    f = int(ix.flags[i])
    roles: Set[str] = set()
    rows = ix.card_actions[i]
    deck_access = any(ix.a_code[r] in (V.A_SEARCH, V.A_RECRUIT, V.A_PLACE) and ix.a_loc[r] & V.L_DECK for r in rows)
    if deck_access or V.A_FUSION in codes:
        roles.add("searcher" if any(ix.a_code[r] == V.A_SEARCH for r in rows) else "deck_access")
        if not (k & V.MONSTER) or not (f & V.F_CANNOT_NS) or f & V.F_SELF_SS_HAND:
            if not any(ix.a_code[r] == V.E_CONTROL for r in rows):
                roles.add("starter")
    if f & (V.F_SELF_SS_HAND | V.F_SELF_SS_GY) or codes & {V.A_SS_HAND, V.A_REVIVE}:
        roles.add("extender")
    if codes & {V.R_NEGATE, V.R_HAND_TRAP} or (f & V.F_TRAP_SPEED and codes & REMOVAL_CODES):
        roles.add("interruption")
    if codes & REMOVAL_CODES:
        roles.add("removal")
    if codes & {V.R_PROTECT, V.R_PROTECT_SELF}:
        roles.add("protection")
    if codes & {V.E_GY_EFFECT, V.A_REVIVE, V.A_SALVAGE, V.A_MILL, V.E_SENT_GY} or f & V.F_SELF_SS_GY:
        roles.add("graveyard")
    if codes & {V.R_DRAW}:
        roles.add("draw")
    if codes & {V.R_HAND_TRAP}:
        roles.add("hand_trap")
    if k & V.EXTRA or (k & V.MONSTER and int(ix.atk[i]) >= 2500):
        roles.add("boss")
    if k & V.MONSTER and not k & V.EXTRA and int(ix.level[i]) >= 5 and not f & (V.F_SELF_SS_HAND | V.F_SELF_SS_GY) \
            and not k & V.RITUAL and not f & V.F_CANNOT_NS:
        roles.add("tribute")
    if k & V.S_FIELD:
        roles.add("field")
    return roles


# ----------------------------------------------------------------------------- engine
class Recommender:
    def __init__(self, ix: AdvisorIndex):
        self.ix = ix
        self._generic_pool: Optional[np.ndarray] = None
        self._generic_pred_ids: Optional[np.ndarray] = None

    # -------------------------------------------------------------- pools
    def generic_interaction_pool(self) -> np.ndarray:
        """Cards whose interaction is not tied to an archetype (hand traps, generic negation and removal)."""
        if self._generic_pool is not None:
            return self._generic_pool
        ix = self.ix
        cand: List[Tuple[float, int]] = []
        for i in range(ix.n):
            rows = ix.card_actions[i]
            if not rows.size:
                continue
            codes = {int(c) for c in ix.a_code[rows]}
            if not codes & INTERACTION_CODES:
                continue
            locked = False
            for r in rows.tolist():
                if ix.a_code[r] in (V.E_CONTROL, V.E_OTHER_SENT_GY, V.E_IN_GY):
                    p = ix.preds[int(ix.a_pred[r])]
                    if p[0] == "p" and (p[2] or p[1]):
                        locked = True
            for r in ix.card_restrictions[i].tolist():
                p = ix.preds[int(ix.r_pred[r])]
                if p[0] == "p" and (p[2] or p[1]):
                    locked = True
            if locked or ix.kind[i] & V.EXTRA:
                continue
            quality = 1.0 if V.R_HAND_TRAP in codes else 0.8 if (ix.flags[i] & V.F_TRAP_SPEED) else 0.5
            cand.append((quality * (1 + math.log1p(int(ix.reprints[i]))), i))
        cand.sort(reverse=True)
        self._generic_pool = np.asarray([i for _, i in cand[:400]], dtype=np.int64)
        return self._generic_pool

    def generic_pred_ids(self) -> np.ndarray:
        if self._generic_pred_ids is None:
            ix = self.ix
            out = []
            for pid, p in enumerate(ix.preds):
                if p[0] == "p" and not (p[1] or p[2] or p[3]) and (p[4] or p[5]):
                    out.append(pid)
            self._generic_pred_ids = np.asarray(out, dtype=np.int64)
        return self._generic_pred_ids

    # -------------------------------------------------------------- candidates
    def candidates(self, prof: DeckProfile, opts: Options, mode: Dict[str, Any]) -> Set[int]:
        ix = self.ix
        pool = mode.get("pool")
        cands: Set[int] = set()
        deck_ids = [int(ix.ids[i]) for i in prof.idx.tolist()]
        # explicit mentions in both directions
        for i, cid in zip(prof.idx.tolist(), deck_ids, strict=True):
            cands.update(ix.mentioned_by.get(cid, ()))
            for t, _ in ix.mentions.get(i, ()):
                j = ix.idx(t)
                if j is not None:
                    cands.add(j)
        archs = prof.main_archetypes + prof.secondary_archetypes
        for a in archs:
            cands.update(ix.arch_members[a].tolist())
            cands.update(ix.arch_referenced_by.get(a, ()))
        if pool == "archetype":
            return cands
        # cards the deck's own effects can fetch / summon (specific predicates only)
        for r in prof.rows.tolist():
            code = int(ix.a_code[r])
            if code not in ACCESS_CODES and code not in (V.A_MILL, V.E_OTHER_SENT_GY, V.E_CONTROL):
                continue
            pid = int(ix.a_pred[r])
            if ix.preds[pid][0] == "self" or ix.pred_count[pid] > 600:
                continue
            cands.update(np.flatnonzero(prof.full_mask(pid)).tolist())
        # Extra Deck monsters (checked against the deck's materials while scoring)
        if prof.main_monsters:
            cands.update(np.flatnonzero(ix.is_extra).tolist())
        # attribute / type support used broadly by the deck
        if prof.main_monsters:
            mon = np.asarray(prof.main_monsters, dtype=np.int64)
            need = max(3, int(0.3 * len(prof.main_monsters)))
            for pid in self.generic_pred_ids().tolist():
                if int(ix.match_idx(ix.preds[pid], mon).sum()) >= need:
                    cands.update(int(ix.a_card[r]) for r in ix.pred_actions[pid].tolist())
        cands.update(self.generic_interaction_pool().tolist())
        if opts.cooccurrence:
            for cid in opts.cooccurrence:
                j = ix.idx(cid)
                if j is not None:
                    cands.add(j)
        if pool == "interaction":
            cands = {c for c in cands if prof_codes(ix, c) & INTERACTION_CODES}
        if pool == "edition":
            allowed = opts.edition_pool or set()
            cands = {c for c in cands if int(ix.ids[c]) in allowed}
            cands.update(j for j in (ix.idx(cid) for cid in allowed) if j is not None)
        return cands

    # -------------------------------------------------------------- scoring
    def recommend(self, main: Sequence[int], extra: Sequence[int], side: Sequence[int] = (),
                  opts: Optional[Options] = None) -> Dict[str, Any]:
        opts = opts or Options()
        mode = MODES.get(opts.mode, MODES["balanced"])
        weights = {k: DEFAULT_WEIGHTS[k] * mode["mult"].get(k, 1.0) * opts.weights.get(k, 1.0) for k in CRITERIA}
        prof = DeckProfile(self.ix, main, extra, side, opts.seed_archetypes)
        ix = self.ix
        if not prof.copies:
            return {"profile": profile_summary(prof, []), "recommendations": [], "candidates": 0, "weights": weights}
        cands = self.candidates(prof, opts, mode)
        placement = mode.get("placement") or opts.placement
        prior = mode.get("prior", 0.5)
        results: List[Recommendation] = []
        for c in cands:
            if not ix.is_canonical(c):
                continue
            cid = int(ix.ids[c])
            if cid in opts.excluded:
                continue
            if opts.allowed is not None and cid not in opts.allowed:
                continue
            if ix.kind[c] & V.TOKEN:
                continue
            in_deck = 0 if prof.seeded else prof.copies.get(c, 0) + prof.zone_copies["side"].get(c, 0)
            status = opts.banlist.get(str(cid), "") if not opts.genesys else ""
            limit = {"Forbidden": 0, "Banned": 0, "Limited": 1, "Semi-Limited": 2}.get(status, 3)
            if limit == 0 and not opts.include_forbidden:
                continue
            max_more = max(0, limit - in_deck) if limit else 0
            if limit and max_more == 0:
                continue  # already at the maximum number of copies
            rec = self.score_card(c, prof, weights, prior, opts, exclude_self=prof.seeded)
            if rec is None:
                continue
            if placement in ("main", "extra", "side") and rec.placement != placement:
                continue
            if opts.category and rec.category != opts.category:
                continue
            rec.in_deck = in_deck
            rec.max_copies = max_more
            rec.banlist = status
            if limit == 0:
                rec.warnings.append(Warning_("banlist", 1.0, [f"{status} on the selected banlist"]))
                rec.score *= 0.2
            rec.suggested_copies = suggested_copies(rec, max_more)
            results.append(rec)
        results.sort(key=lambda r: (-r.score, r.card_id))
        return {"profile": profile_summary(prof, results), "recommendations": results[: max(1, opts.limit)],
                "candidates": len(cands), "weights": weights}

    def score_card(self, c: int, prof: DeckProfile, weights: Dict[str, float], prior: float, opts: Options,
                   exclude_self: bool = False) -> Optional[Recommendation]:
        ix = self.ix
        cid = int(ix.ids[c])
        ev: List[Evidence] = []
        warns: List[Warning_] = []
        deck = prof.idx[prof.idx != c]
        if deck.size == 0:
            return None
        rows = ix.card_actions[c]
        codes_c = {int(x) for x in ix.a_code[rows]}
        kind_c = int(ix.kind[c])
        flags_c = int(ix.flags[c])

        # 1) the candidate's own actions on deck cards (card -> deck)
        for r in rows.tolist():
            code = int(ix.a_code[r])
            if code not in ACTION_STRENGTH or ix.a_opp[r]:
                continue
            pid = int(ix.a_pred[r])
            p = ix.preds[pid]
            if p[0] == "self":
                continue
            hits = deck[ix.match_idx(p, deck)]
            if code in MAIN_DECK_CODES:
                hits = hits[~ix.is_extra[hits]]   # Extra Deck monsters are never in the hand / Main Deck
            if hits.size == 0:
                continue
            spec = ix.specificity(pid)
            named = p[0] == "p" and bool(p[1])
            if spec < 0.2 and not named:
                continue
            hit_ids = [prof.deck_id(h) for h in hits.tolist()]
            g = min(1.0, 0.45 + 0.2 * hits.size)
            strength = ACTION_STRENGTH[code] * spec * g
            if code in (V.A_MILL, V.A_DUMP, V.A_DISCARD):
                fed = [h for h in hits.tolist() if prof.codes_by_card.get(h, set()) & {
                    V.E_SENT_GY, V.E_GY_EFFECT, V.E_DISCARDED}]
                if fed:
                    strength *= 1.4
                    ev.append(Evidence("combo", 0.9 * spec, "parsed",
                                       ["This card " + FORWARD_TEXT[code].split(" {")[0] + " ", *_card_list(
                                           [prof.deck_id(h) for h in fed]), ", which have effects in or when sent to the GY."],
                                       [prof.deck_id(h) for h in fed], "card->deck"))
            crit = "direct"
            conf = "direct" if named else "parsed"
            text = FORWARD_TEXT.get(code, "interacts with {cards}")
            head, _, tail = text.partition("{cards}")
            ev.append(Evidence(crit, strength, conf, ["This card " + head, *_card_list(hit_ids), tail +
                                                      _pred_note(ix, p, hits.size)], hit_ids, "card->deck"))
            if code in (V.A_SEARCH, V.A_RECRUIT, V.A_PLACE, V.A_TOHAND_EXTRA) and hits.size >= 3:
                ev.append(Evidence("consistency", min(1.0, 0.25 * hits.size) * max(spec, 0.4), "parsed",
                                   [f"Gives access to {hits.size} different cards already in your deck."],
                                   hit_ids, "card->deck"))
            elif code in CRITERION_OF:
                ev.append(Evidence(CRITERION_OF[code], strength * 0.6, conf, [], hit_ids, "card->deck"))

        # 2) deck cards acting on the candidate (deck -> card)
        reverse: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for r in prof.rows.tolist():
            d = int(ix.a_card[r])
            if d == c:
                continue
            code = int(ix.a_code[r])
            if code not in ACTION_STRENGTH or ix.a_opp[r]:
                continue
            pid = int(ix.a_pred[r])
            if ix.preds[pid][0] == "self":
                continue
            if not prof.full_mask(pid)[c] or (code in MAIN_DECK_CODES and ix.is_extra[c]):
                continue
            reverse[(code, pid)].append(d)
        for (code, pid), ds in reverse.items():
            p = ix.preds[pid]
            spec = ix.specificity(pid)
            named = p[0] == "p" and bool(p[1])
            if spec < 0.2 and not named:
                continue
            strength = ACTION_STRENGTH[code] * spec * min(1.0, 0.6 + 0.2 * len(ds))
            crit = "search" if code in ACCESS_CODES else CRITERION_OF.get(code, "combo")
            ids = [prof.deck_id(d) for d in ds]
            ev.append(Evidence(crit, strength, "direct" if named else "parsed",
                               [*_card_list(ids), " in your deck " + REVERSE_TEXT.get(code, "interacts with this card")
                                + "."], ids, "deck->card"))

        # 3) explicit mentions
        deck_set = set(deck.tolist())
        for t, src in ix.mentions.get(c, ()):
            j = ix.idx(t)
            if j is not None and j in deck_set:
                conf = "direct"
                ev.append(Evidence("explicit", 0.9 if src & SRC_SCRIPT else 0.7, conf,
                                   ["This card's text names ", {"card": prof.deck_id(j)}, " (in your deck)" +
                                    (", confirmed by CardScripts metadata." if src & SRC_SCRIPT else ".")],
                                   [prof.deck_id(j)], "card->deck"))
        for j in ix.mentioned_by.get(cid, ()):
            if j in deck_set:
                src = next((s for t, s in ix.mentions.get(j, ()) if t == cid), 0)
                ev.append(Evidence("explicit", 1.0 if src & SRC_SCRIPT else 0.8, "direct",
                                   [{"card": prof.deck_id(j)}, " in your deck names this card in its text" +
                                    (" (CardScripts metadata)." if src & SRC_SCRIPT else ".")],
                                   [prof.deck_id(j)], "deck->card"))

        # 4) archetypes
        for a in ix.card_arch[c]:
            share = prof.arch_share.get(a, 0.0)
            if share <= 0 or (a not in prof.main_archetypes and a not in prof.secondary_archetypes):
                continue
            size = max(2, ix.arch_members[a].size)
            arch_spec = 1.0 / (1.0 + math.log(size) / 4)
            name, share, distinct = prof.share_name(a)
            members = [prof.deck_id(i) for i in deck.tolist() if a in ix.card_arch[i]]
            if not members:
                continue
            ev.append(Evidence("archetype", min(1.0, share * 2.2 + 0.1) * arch_spec, "direct",
                               [f'Is a "{name}" card, like {distinct - (1 if c in prof.copies else 0)} card(s) in '
                                f'your deck ({round(share * 100)}% of the deck).'], members[:6], ""))
        supported = set(ix.series_refs.get(c, [])) | set(ix.arch_refs.get(c, []))
        for a in supported:
            if a in ix.card_arch[c] or (a not in prof.main_archetypes and a not in prof.secondary_archetypes):
                continue
            name = ix.arch_names[a]
            members = [prof.deck_id(i) for i in deck.tolist() if a in ix.card_arch[i]]
            if not members:
                continue
            script = a in set(ix.series_refs.get(c, []))
            ev.append(Evidence("archetype", min(1.0, prof.arch_share.get(a, 0) * 2) * 0.8,
                               "direct" if script else "parsed",
                               [f'Supports "{name}" cards (', *_card_list(members, 3), ")" +
                                (" according to CardScripts metadata." if script else ".")], members[:6], ""))

        # 5) self-trigger feeders (deck sends this card to the GY / discards it ...)
        for trig, (feeders, phrase) in SELF_TRIGGER_FEEDERS.items():
            if trig not in codes_c:
                continue
            ds = sorted({d for (code, _pid), dd in reverse.items() if code in feeders for d in dd})
            if not ds:
                ds = [int(ix.a_card[r]) for r in prof.rows.tolist() if int(ix.a_code[r]) in feeders and
                      int(ix.a_card[r]) != c and ix.preds[int(ix.a_pred[r])][0] == "p" and
                      prof.full_mask(int(ix.a_pred[r]))[c]]
            if ds:
                ids = [prof.deck_id(d) for d in ds]
                ev.append(Evidence("combo", 0.8, "parsed", [*_card_list(ids), " can " + phrase + "."], ids,
                                   "deck->card"))
        # the candidate discards / sends itself and deck cards trigger on that
        if V.A_SELF_GY in codes_c:
            ds = []
            for r in prof.rows.tolist():
                if int(ix.a_code[r]) == V.E_OTHER_SENT_GY and int(ix.a_card[r]) != c and \
                        prof.full_mask(int(ix.a_pred[r]))[c]:
                    ds.append(int(ix.a_card[r]))
            if ds:
                ids = [prof.deck_id(d) for d in dict.fromkeys(ds)]
                ev.append(Evidence("combo", 0.9, "parsed", ["Sending this card to the GY as a cost triggers ",
                                                            *_card_list(ids), " in your deck."], ids, "card->deck"))
        # material links
        mrows = ix.card_materials[c]
        if mrows.size:
            self._extra_materials(c, prof, deck, mrows, ev, warns)
        if not kind_c & V.EXTRA and kind_c & V.MONSTER:
            self._provides_material(c, prof, ev)
        # 6) coverage of deck weaknesses
        self._coverage(c, prof, codes_c, flags_c, ev, prior)
        # 7) profile (weak)
        if kind_c & V.MONSTER and not kind_c & V.EXTRA and prof.monster_copies:
            share_a = prof.attr_share.get(int(ix.attr[c]), 0.0)
            share_r = prof.race_share.get(int(ix.race[c]), 0.0)
            if share_a >= 0.5 or share_r >= 0.5:
                bits = []
                if share_a >= 0.5:
                    bits.append(f"{V.ATTRIBUTE_NAMES.get(int(ix.attr[c]), '?')} ({round(share_a * 100)}% of your monsters)")
                if share_r >= 0.5:
                    bits.append(f"{V.RACE_NAMES.get(int(ix.race[c]), '?')} ({round(share_r * 100)}% of your monsters)")
                ev.append(Evidence("profile", 0.5 * max(share_a, share_r), "heuristic",
                                   ["Matches the deck's monster profile: " + ", ".join(bits) + "."], [], ""))
        if opts.cooccurrence and cid in opts.cooccurrence:
            ev.append(Evidence("cooccur", opts.cooccurrence[cid], "heuristic",
                               ["Appears together with cards of this deck in your other saved decks."], [], ""))
        if opts.editions:
            mine = opts.editions.get(cid) or set()
            shared = Counter()
            for i in deck.tolist():
                for s in (opts.editions.get(int(ix.ids[i])) or set()) & mine:
                    shared[s] += 1
            if shared:
                s, n = shared.most_common(1)[0]
                if n >= 2:
                    ev.append(Evidence("edition", min(1.0, n / 6), "heuristic",
                                       [f"Printed in the same set as {n} cards of your deck ({s})."], [], ""))

        # ---------------------------------------------------------------- aggregate
        if not ev:
            return None
        crit_sum: Dict[str, float] = defaultdict(float)
        for e in ev:
            crit_sum[e.criterion] += e.strength
        criteria = {k: _sat(v) for k, v in crit_sum.items()}
        substantive = sum(weights[k] * criteria.get(k, 0) for k in SUBSTANTIVE)
        weak = sum(weights[k] * criteria.get(k, 0) for k in ("profile", "cooccur", "edition"))
        if substantive <= 0.05:
            weak *= 0.25   # type / edition / co-occurrence alone never make a strong recommendation
        else:
            weak = min(weak, substantive)  # weak signals can at most double a real synergy
        raw = substantive + weak
        score = 100.0 * _sat(raw / 2.4)
        # ---------------------------------------------------------------- conflicts
        warns.extend(self._conflicts(c, prof, deck))
        for w in warns:
            score *= (1.0 - min(0.9, w.severity))
        if score < 1.0:
            return None
        quality = "direct" if any(e.confidence == "direct" and e.criterion in SUBSTANTIVE for e in ev) else \
            "parsed" if any(e.confidence == "parsed" for e in ev) else "heuristic"
        seen: Set[str] = set()
        uniq = []
        for e in sorted((e for e in ev if e.text), key=lambda e: -(weights.get(e.criterion, 0) * e.strength)):
            key = repr(e.text)
            if key not in seen:
                seen.add(key)
                uniq.append(e)
        ev = uniq
        category, placement = categorize(ix, c, criteria, codes_c, flags_c)
        return Recommendation(cid, score, criteria, ev[:8], warns, category, placement, quality, 0, 0, 1)

    # -------------------------------------------------------------- materials
    def _match_copies(self, prof: DeckProfile, pid: int, pool: Iterable[int]) -> Tuple[int, List[int]]:
        ix = self.ix
        pool = np.asarray(list(pool), dtype=np.int64)
        if pool.size == 0:
            return 0, []
        hits = pool[ix.match_idx(ix.preds[pid], pool)]
        return int(sum(prof.zone_copies["main"][h] or prof.copies.get(h, 0) for h in hits.tolist())), hits.tolist()

    def _extra_materials(self, c: int, prof: DeckProfile, deck: np.ndarray, mrows: np.ndarray, ev: List[Evidence],
                         warns: List[Warning_]) -> None:
        ix = self.ix
        kind_c = int(ix.kind[c])
        mons = [i for i in prof.main_monsters if i != c]
        extra_mons = [i for i in prof.extra_idx if i != c]
        if not mons:
            return
        total_hits: List[int] = []
        sat = []
        for r in mrows.tolist():
            pid = int(ix.m_pred[r])
            need = max(1, int(ix.m_min[r]))
            pool = mons + (extra_mons if kind_c & V.LINK else [])
            copies, hits = self._match_copies(prof, pid, pool)
            total_hits.extend(hits)
            sat.append(min(1.0, copies / (need * 2.5)) if copies else 0.0)
        if not sat or min(sat) <= 0:
            return
        strength = min(sat)
        label = "Xyz" if kind_c & V.XYZ else "Synchro" if kind_c & V.SYNCHRO else "Link" if kind_c & V.LINK else \
            "Fusion"
        if kind_c & V.SYNCHRO:
            strength *= self._synchro_fit(c, prof, mrows)
            if strength <= 0.05:
                return
        hit_ids = [prof.deck_id(h) for h in dict.fromkeys(total_hits)]
        extra_note = ""
        if kind_c & V.XYZ:
            extra_note = f" (Rank {int(ix.level[c])})"
        elif kind_c & V.LINK:
            extra_note = f" (Link-{int(ix.link[c])})"
        elif kind_c & V.SYNCHRO:
            extra_note = f" (Level {int(ix.level[c])})"
        conf = "direct" if any(ix.preds[int(ix.m_pred[r])][0] == "p" and ix.preds[int(ix.m_pred[r])][1]
                               for r in mrows.tolist()) else "parsed"
        if kind_c & V.FUSION and not ix.flags[c] & V.F_CONTACT_FUSION:
            enablers = [int(ix.a_card[r]) for r in prof.rows.tolist() if int(ix.a_code[r]) == V.A_FUSION and
                        prof.full_mask(int(ix.a_pred[r]))[c]]
            if not enablers:
                strength *= 0.35
                warns.append(Warning_("enabler", 0.25, ["Your deck has no card that can Fusion Summon this monster "
                                                        "(e.g. a Fusion Spell)."]))
        ev.append(Evidence("material", strength, conf,
                           [f"{label} Summon{extra_note}: can use ", *_card_list(hit_ids), " from your deck as material."],
                           hit_ids, "deck->card"))
        if kind_c & V.XYZ:
            rank = int(ix.level[c])
            copies = prof.level_copies.get(rank, 0)
            if copies >= 5:
                ev.append(Evidence("combo", min(1.0, copies / 10) * strength, "parsed",
                                   [f"Fits a Rank {rank} Xyz strategy: your Main Deck has {copies} Level {rank} "
                                    "monsters."], hit_ids[:6], "deck->card"))
        elif kind_c & V.SYNCHRO and strength >= 0.5:
            tuners = sum(prof.zone_copies["main"][i] for i in prof.main_monsters if ix.kind[i] & V.TUNER)
            if tuners >= 3:
                ev.append(Evidence("combo", min(1.0, tuners / 8) * strength, "parsed",
                                   [f"Its Level {int(ix.level[c])} is reachable with your {tuners} Tuner(s) and "
                                    "non-Tuners."], hit_ids[:6], "deck->card"))

    def _synchro_fit(self, c: int, prof: DeckProfile, mrows: np.ndarray) -> float:
        ix = self.ix
        target = int(ix.level[c])
        tuners = [int(ix.level[i]) for i in prof.main_monsters if ix.kind[i] & V.TUNER and i != c]
        non = [int(ix.level[i]) for i in prof.main_monsters if not ix.kind[i] & V.TUNER and i != c]
        if not tuners:
            return 0.0
        sums = set()
        for t in set(tuners):
            for a in set(non):
                sums.add(t + a)
                for b in set(non):
                    sums.add(t + a + b)
        return 1.0 if target in sums else 0.2

    def _provides_material(self, c: int, prof: DeckProfile, ev: List[Evidence]) -> None:
        ix = self.ix
        users = []
        for e in prof.extra_idx:
            for r in ix.card_materials[e].tolist():
                pid = int(ix.m_pred[r])
                if prof.full_mask(pid)[c] and (ix.specificity(pid) >= 0.25 or ix.preds[pid][1]):
                    users.append(e)
                    break
        if users:
            ids = [prof.deck_id(u) for u in users]
            ev.append(Evidence("material", min(1.0, 0.35 + 0.15 * len(users)), "parsed",
                               ["Can be used as material for ", *_card_list(ids), " in your Extra Deck."], ids,
                               "card->deck"))

    # -------------------------------------------------------------- coverage
    def _coverage(self, c: int, prof: DeckProfile, codes: Set[int], flags: int, ev: List[Evidence],
                  prior: float) -> None:
        ix = self.ix
        if not codes & INTERACTION_CODES:
            return
        main = max(1, prof.main_total)
        pop = (1 - prior) + prior * min(1.0, math.log1p(int(ix.reprints[c])) / math.log(20))
        inter = prof.role_copies.get("interruption", 0)
        removal = prof.role_copies.get("removal", 0)
        if codes & {V.R_HAND_TRAP, V.R_NEGATE} or (flags & V.F_TRAP_SPEED and codes & REMOVAL_CODES):
            deficit = max(0.0, 1.0 - inter / max(1.0, 0.15 * main))
            if deficit > 0:
                q = 1.0 if V.R_HAND_TRAP in codes else 0.8 if V.R_NEGATE in codes else 0.6
                ev.append(Evidence("coverage", deficit * q * pop, "heuristic",
                                   [f"Adds interruption on the opponent's turn: your deck has {inter} card(s) that can "
                                    "negate or disrupt."], [], ""))
        if codes & REMOVAL_CODES:
            deficit = max(0.0, 1.0 - removal / max(1.0, 0.1 * main))
            if deficit > 0:
                ev.append(Evidence("coverage", deficit * 0.7 * pop, "heuristic",
                                   [f"Adds removal: your deck has {removal} card(s) that remove opponent's cards."],
                                   [], ""))
        if V.R_PROTECT in codes and prof.role_copies.get("protection", 0) == 0:
            ev.append(Evidence("coverage", 0.4 * pop, "heuristic", ["Your deck has no protection effects yet."], [], ""))

    # -------------------------------------------------------------- conflicts
    def _conflicts(self, c: int, prof: DeckProfile, deck: np.ndarray) -> List[Warning_]:
        ix = self.ix
        out: List[Warning_] = []
        tfac = {V.T_TURN: 0.7, V.T_WHILE: 1.0, V.T_PERMANENT: 1.0, V.T_UNKNOWN: 0.6}
        # the candidate's own restrictions against the deck
        for r in ix.card_restrictions[c].tolist():
            scope, pid, temporal = int(ix.r_scope[r]), int(ix.r_pred[r]), int(ix.r_temporal[r])
            p = ix.preds[pid]
            if scope == V.S_SS_EXTRA:
                pool = [i for i in prof.extra_idx if i != c]
            elif scope == V.S_SS_ALL:
                pool = [i for i in prof.idx.tolist() if i != c and (ix.is_extra[i] or ix.flags[i] & (
                    V.F_SELF_SS_HAND | V.F_SELF_SS_GY | V.F_CANNOT_NS))]
            elif scope == V.S_ACTIVATE:
                pool = [i for i in prof.idx.tolist() if i != c and ix.card_actions[i].size]
            else:
                continue
            if not pool:
                continue
            arr = np.asarray(pool, dtype=np.int64)
            bad = arr[~ix.match_idx(p, arr)]
            if bad.size == 0:
                continue
            frac = bad.size / len(pool)
            sev = min(0.85, (0.35 + 0.5 * frac) * tfac.get(temporal, 0.6))
            ids = [prof.deck_id(b) for b in bad.tolist()]
            out.append(Warning_("restriction", sev,
                                [f"Restricts your {V.SCOPE_NAMES[scope]} ({V.TEMPORAL_NAMES[temporal]}): ",
                                 *_card_list(ids), f" in your deck {'would' if len(ids) > 1 else 'would'} be locked out."],
                                ids, V.TEMPORAL_NAMES[temporal]))
        # deck restrictions against the candidate
        is_ss_monster = bool(ix.is_extra[c] or ix.flags[c] & (V.F_SELF_SS_HAND | V.F_SELF_SS_GY | V.F_CANNOT_NS))
        for d in prof.idx.tolist():
            if d == c:
                continue
            for r in ix.card_restrictions[d].tolist():
                scope, pid, temporal = int(ix.r_scope[r]), int(ix.r_pred[r]), int(ix.r_temporal[r])
                if scope == V.S_SS_EXTRA and not ix.is_extra[c]:
                    continue
                if scope == V.S_SS_ALL and not is_ss_monster:
                    continue
                if scope == V.S_ACTIVATE and not ix.card_actions[c].size:
                    continue
                if scope not in (V.S_SS_EXTRA, V.S_SS_ALL, V.S_ACTIVATE):
                    continue
                if prof.full_mask(pid)[c]:
                    continue
                weight = min(1.0, prof.copies[d] / 3 + 0.34)
                sev = min(0.7, 0.45 * weight * tfac.get(temporal, 0.6))
                out.append(Warning_("deck_restriction", sev,
                                    ["Conflicts with ", {"card": prof.deck_id(d)},
                                     f" in your deck, which restricts {V.SCOPE_NAMES[scope]} "
                                     f"({V.TEMPORAL_NAMES[temporal]}) to cards this one does not match."],
                                    [prof.deck_id(d)], V.TEMPORAL_NAMES[temporal]))
                break
        # Normal Summon competition
        codes_c = {int(x) for x in ix.a_code[ix.card_actions[c]]}
        if V.E_NORMAL_SUMMONED in codes_c and not ix.flags[c] & V.F_SELF_SS_HAND:
            others = [i for i in prof.ns_dependent if i != c]
            copies = sum(prof.zone_copies["main"][i] for i in others)
            if copies >= 6:
                ids = [prof.deck_id(i) for i in others]
                out.append(Warning_("normal_summon", 0.15,
                                    ["Needs your Normal Summon, which ", *_card_list(ids, 3),
                                     f" ({copies} copies) already compete for."], ids))
        # floodgates hurting the deck itself
        if V.R_GY_HATE in codes_c and prof.gy_reliance >= 4:
            ids = [prof.deck_id(i) for i in prof.gy_cards if i != c][:6]
            out.append(Warning_("floodgate", 0.6, ["Stops Graveyard use, but your deck relies on the GY (",
                                                   *_card_list(ids, 3), ")."], ids))
        if V.R_SS_FLOODGATE in codes_c and prof.extra_copies >= 5:
            out.append(Warning_("floodgate", 0.6, ["Stops Special Summons, which your Extra Deck strategy needs."]))
        # monsters that need a Tribute Summon in a deck without Tribute support
        k = int(ix.kind[c])
        if k & V.MONSTER and not k & (V.EXTRA | V.RITUAL) and int(ix.level[c]) >= 7 and not ix.flags[c] & (
                V.F_SELF_SS_HAND | V.F_SELF_SS_GY | V.F_CANNOT_NS):
            summoners = [i for i in prof.idx.tolist() if prof.codes_by_card.get(i, set()) & {
                V.A_RECRUIT, V.A_SS_HAND, V.A_REVIVE} and i != c]
            if not any(prof.full_mask(int(ix.a_pred[r]))[c] for s in summoners for r in ix.card_actions[s].tolist()
                       if int(ix.a_code[r]) in (V.A_RECRUIT, V.A_SS_HAND, V.A_REVIVE)):
                out.append(Warning_("brick", 0.2, ["Needs a Tribute Summon of 2 monsters and nothing in your deck "
                                                   "Special Summons it — risk of a dead card in hand."]))
        if k & V.RITUAL and k & V.MONSTER:
            spells = [i for i in prof.idx.tolist() if V.A_RITUAL in prof.codes_by_card.get(i, set())]
            if not any(prof.full_mask(int(ix.a_pred[r]))[c] for s in spells for r in ix.card_actions[s].tolist()
                       if int(ix.a_code[r]) == V.A_RITUAL):
                out.append(Warning_("enabler", 0.3, ["Needs a Ritual Spell; none in your deck can Ritual Summon it."]))
        return out


def prof_codes(ix: AdvisorIndex, c: int) -> Set[int]:
    return {int(x) for x in ix.a_code[ix.card_actions[c]]}


def _pred_note(ix: AdvisorIndex, p: tuple, hits: int) -> str:
    return "." if hits else ""


def categorize(ix: AdvisorIndex, c: int, criteria: Dict[str, float], codes: Set[int], flags: int) -> Tuple[str, str]:
    k = int(ix.kind[c])
    if k & V.EXTRA:
        return "extra_deck", "extra"
    situational = bool(codes & {V.R_GY_HATE, V.R_SS_FLOODGATE}) or bool(flags & V.F_OPP_CONDITION)
    top = max(criteria.items(), key=lambda kv: kv[1] * DEFAULT_WEIGHTS[kv[0]])[0] if criteria else "profile"
    if top == "coverage":
        cat = "interruption" if codes & {V.R_NEGATE, V.R_HAND_TRAP} else "removal" if codes & REMOVAL_CODES else \
            "protection"
        return cat, "side" if situational else "main"
    mapping = {"direct": "engine", "explicit": "named_support", "archetype": "archetype", "search": "searchable",
               "combo": "combo", "material": "material", "consistency": "consistency", "profile": "type_support",
               "cooccur": "engine", "edition": "edition"}
    return mapping.get(top, "engine"), "side" if situational else "main"


CATEGORY_LABELS = {
    "extra_deck": "Extra Deck", "interruption": "Interruption", "removal": "Removal", "protection": "Protection",
    "engine": "Engine / direct synergy", "named_support": "Named support", "archetype": "Archetype",
    "searchable": "Searchable by your deck", "combo": "Combo extension", "material": "Material provider",
    "consistency": "Consistency", "type_support": "Type support", "edition": "Same edition",
}


def suggested_copies(rec: Recommendation, max_more: int) -> int:
    if max_more <= 0:
        return 0
    if rec.placement == "extra":
        return 1
    n = 1
    if rec.score >= 70 and (rec.criteria.get("consistency", 0) > 0.3 or rec.criteria.get("search", 0) > 0.5 or
                            rec.criteria.get("archetype", 0) > 0.5):
        n = 3
    elif rec.score >= 50:
        n = 2
    return max(1, min(n, max_more))


def profile_summary(prof: DeckProfile, results: List[Recommendation]) -> Dict[str, Any]:
    ix = prof.ix
    archs = []
    seen_members = set()
    for a in prof.main_archetypes + prof.secondary_archetypes:
        key = tuple(ix.arch_members[a].tolist())
        if key in seen_members:
            continue
        seen_members.add(key)
        archs.append({"name": ix.arch_names[a], "share": round(prof.arch_share.get(a, 0) * 100),
                      "cards": prof.arch_distinct.get(a, 0), "main": a in prof.main_archetypes})
    strategies = detect_strategies(prof)
    return {"archetypes": archs, "strategies": strategies, "unknown_cards": prof.unknown, "seeded": prof.seeded,
            "main_total": prof.main_total, "extra_total": prof.extra_copies,
            "roles": dict(prof.role_copies)}


def detect_strategies(prof: DeckProfile) -> List[Dict[str, Any]]:
    ix = prof.ix
    out: List[Dict[str, Any]] = []

    def add(name: str, cards: Iterable[int], strength: float, basis: str) -> None:
        ids = [prof.deck_id(i) for i in dict.fromkeys(cards)]
        if ids:
            out.append({"name": name, "cards": ids[:8], "strength": round(min(1.0, strength), 2), "basis": basis})

    xyz_levels = Counter()
    for e in prof.extra_idx:
        if ix.kind[e] & V.XYZ:
            xyz_levels[int(ix.level[e])] += 1
    for lv, n in xyz_levels.most_common(2):
        mons = [i for i in prof.main_monsters if int(ix.level[i]) == lv and not ix.kind[i] & V.LINK]
        copies = sum(prof.zone_copies["main"][i] for i in mons)
        if copies >= 5:
            add(f"Rank {lv} Xyz", mons, copies / 15, f"{copies} Level {lv} monsters and {n} Rank {lv} Xyz Monster(s)")
    synchros = [e for e in prof.extra_idx if ix.kind[e] & V.SYNCHRO]
    tuners = [i for i in prof.main_monsters if ix.kind[i] & V.TUNER]
    if synchros and tuners:
        add("Synchro", tuners + synchros, (len(synchros) + len(tuners)) / 10,
            f"{len(tuners)} Tuner(s) and {len(synchros)} Synchro Monster(s)")
    fusions = [e for e in prof.extra_idx if ix.kind[e] & V.FUSION]
    enablers = [i for i in prof.idx.tolist() if V.A_FUSION in prof.codes_by_card.get(i, set())]
    if fusions and enablers:
        add("Fusion", enablers + fusions, (len(fusions) + len(enablers)) / 8,
            f"{len(enablers)} Fusion enabler(s) and {len(fusions)} Fusion Monster(s)")
    links = [e for e in prof.extra_idx if ix.kind[e] & V.LINK]
    if len(links) >= 3:
        add("Link", links, len(links) / 8, f"{len(links)} Link Monsters")
    rituals = [i for i in prof.idx.tolist() if ix.kind[i] & V.RITUAL or V.A_RITUAL in prof.codes_by_card.get(i, set())]
    if len(rituals) >= 2:
        add("Ritual", rituals, len(rituals) / 6, f"{len(rituals)} Ritual cards")
    gy = [i for i, cs in prof.codes_by_card.items() if cs & {V.E_GY_EFFECT, V.A_REVIVE, V.A_MILL, V.E_SENT_GY,
                                                            V.A_SALVAGE}]
    if len(gy) >= 4:
        add("Graveyard", gy, len(gy) / 10, f"{len(gy)} cards with Graveyard effects, mill or revival")
    ban = [i for i, cs in prof.codes_by_card.items() if cs & {V.E_BANISHED, V.A_BANISH_OWN}]
    if len(ban) >= 4:
        add("Banishment", ban, len(ban) / 10, f"{len(ban)} cards that banish their own cards or use banishment")
    burn = [i for i, cs in prof.codes_by_card.items() if V.R_BURN in cs]
    if len(burn) >= 4:
        add("Burn / effect damage", burn, len(burn) / 8, f"{len(burn)} cards inflict effect damage")
    tokens = [i for i, cs in prof.codes_by_card.items() if V.R_TOKEN in cs]
    if len(tokens) >= 3:
        add("Tokens", tokens, len(tokens) / 6, f"{len(tokens)} cards create Tokens")
    pend = [i for i in prof.main_monsters if ix.kind[i] & V.PENDULUM]
    if len(pend) >= 4:
        add("Pendulum", pend, len(pend) / 8, f"{len(pend)} Pendulum Monsters")
    inter = [i for i, r in prof.roles.items() if "interruption" in r]
    if prof.role_copies.get("interruption", 0) >= 10:
        add("Control / interruption", inter, prof.role_copies["interruption"] / 15,
            f"{prof.role_copies['interruption']} interruption cards")
    normals = [i for i in prof.main_monsters if ix.kind[i] & V.NORMAL]
    if sum(prof.zone_copies["main"][i] for i in normals) >= 6:
        add("Normal Monsters", normals, len(normals) / 6, "several Normal Monsters")
    out.sort(key=lambda s: -s["strength"])
    return out
