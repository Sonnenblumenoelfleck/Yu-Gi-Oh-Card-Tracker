"""Verified mapping of Cardmarket products to OpenYuGi printings.

The Cardmarket catalog only carries ``idProduct``, ``name``, ``idExpansion``
and ``idMetacard``. No set code, no rarity. Matching on names alone would
silently assign the price of one printing to another (e.g. Volcanic Trooper
exists in *Legendary Duelists: Soulburning Volcano* (product 725364) and in
three OCG products of *Duelist Pack: Duelists of Explosion*). The mapper
therefore only accepts links that are structurally unambiguous:

1. **Metacard -> card.** All product names of a Cardmarket metacard must
   resolve (normalized English name) to exactly one card identity. Card
   identity is the Konami database ID when known, which merges YGOPRODeck's
   duplicate entries for alternate artworks.
2. **Expansion -> set.** Every Cardmarket expansion is scored against every
   YGOPRODeck set (by ``set_name``) that shares cards with it:
   ``score = (card-list Jaccard + slot-structure fit) / 2``. The structure fit
   compares how many products each card has in the expansion with how many
   distinct (set number, rarity) printings it has in the set. An expansion is
   linked to a set only when the set is its clear best match **and** it is the
   set's clear best expansion (mutual best match). Sets claimed by several
   near-identical expansions (reprint runs such as 25th Anniversary editions)
   are left unmapped ("contested") unless the operator opts into the
   ``earliest`` policy.
3. **Product -> printing.** Inside a linked expansion/set pair a product is
   assigned only if the card has exactly one product *and* exactly one printing
   slot there. Several rarities of one card in one expansion stay ambiguous –
   the catalog provides nothing that tells them apart.

Manual overrides (per printing slot) always win. Everything else that is not
provably correct is reported as unresolved and never priced.

A *printing slot* is ``<identity>|<PREFIX>|<NUMBER>|<rarity>``. It is
language independent – ``LD10-DE019`` and ``LD10-EN019`` (Ultra Rare) share
the slot, matching Cardmarket, where language is an attribute of an offer,
not of the product.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from src.core.models import ApiCard
from src.services.cardmarket.catalog import CatalogProduct
from src.services.sources.yaml_yugi import printing_key, rarity_key

MAPPING_VERSION = 1
MAX_SAMPLES = 200

_SKILL_SUFFIX = re.compile(r"\s*\(skill\)\s*$", re.IGNORECASE)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_product_name(name: str) -> Tuple[str, bool]:
    """Normalize a Cardmarket product name; returns (key, is_skill)."""
    text = (name or "").replace('""', '"')
    is_skill = bool(_SKILL_SUFFIX.search(text))
    text = _SKILL_SUFFIX.sub("", text)
    return _fold(text), is_skill


def _fold(text: str) -> str:
    text = text.replace("ß", "ss")
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return _NON_ALNUM.sub("", stripped.lower())


def card_identity(card: ApiCard) -> str:
    return f"k{card.konami_id}" if card.konami_id is not None else f"c{card.id}"


def slot_key(identity: str, set_code: str, rarity: str) -> Optional[str]:
    pkey = printing_key(set_code)
    rkey = rarity_key(rarity)
    if not pkey or not rkey:
        return None
    return f"{identity}|{pkey}|{rkey}"


@dataclass
class CardmarketMapping:
    slots: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    ambiguous: Dict[str, str] = field(default_factory=dict)
    expansions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    stats: Dict[str, Any] = field(default_factory=dict)
    samples: Dict[str, List[str]] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)
    # card id / alt-art image id -> identity, so quotes work without loading
    # the English database into memory.
    identities: Dict[str, str] = field(default_factory=dict)

    def lookup(self, key: Optional[str]) -> Tuple[Optional[int], str]:
        """Return (product_id, status) with status mapped|ambiguous|unmapped."""
        if not key:
            return None, "unmapped"
        hit = self.slots.get(key)
        if hit is not None:
            return int(hit["p"]), "mapped"
        if key in self.ambiguous:
            return None, "ambiguous"
        return None, "unmapped"

    def product_for(self, card: ApiCard, set_code: str, rarity: str) -> Tuple[Optional[int], str]:
        return self.lookup(slot_key(card_identity(card), set_code, rarity))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": MAPPING_VERSION,
            "meta": self.meta,
            "stats": self.stats,
            "slots": self.slots,
            "ambiguous": self.ambiguous,
            "expansions": self.expansions,
            "samples": self.samples,
            "identities": self.identities,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CardmarketMapping":
        if not isinstance(data, dict) or data.get("version") != MAPPING_VERSION:
            return cls()
        return cls(
            slots=dict(data.get("slots") or {}),
            ambiguous=dict(data.get("ambiguous") or {}),
            expansions=dict(data.get("expansions") or {}),
            stats=dict(data.get("stats") or {}),
            samples=dict(data.get("samples") or {}),
            meta=dict(data.get("meta") or {}),
            identities=dict(data.get("identities") or {}),
        )


class CardmarketMapper:
    def __init__(
        self,
        min_jaccard: float = 0.5,
        min_margin: float = 0.1,
        contested_margin: float = 0.05,
        contested_policy: str = "skip",
        reprint_jaccard: float = 0.9,
    ):
        self.min_jaccard = min_jaccard
        self.min_margin = min_margin
        self.contested_margin = contested_margin
        self.contested_policy = contested_policy
        self.reprint_jaccard = reprint_jaccard

    def build(
        self,
        products: Iterable[CatalogProduct],
        cards: Iterable[ApiCard],
        overrides: Optional[Dict[str, int]] = None,
    ) -> CardmarketMapping:
        products = list(products)
        cards = list(cards)
        mapping = CardmarketMapping()
        samples: Dict[str, List[str]] = defaultdict(list)

        def note(cat: str, text: str) -> None:
            if len(samples[cat]) < MAX_SAMPLES:
                samples[cat].append(text)

        # ---- card name index -------------------------------------------------
        name_index: Dict[Tuple[str, bool], Set[str]] = defaultdict(set)
        set_slots: Dict[str, Dict[str, Set[Tuple[str, str]]]] = defaultdict(lambda: defaultdict(set))
        slot_codes: Dict[str, str] = {}
        for card in cards:
            identity = card_identity(card)
            mapping.identities.setdefault(str(card.id), identity)
            for img in card.card_images:
                mapping.identities.setdefault(str(img.id), identity)
            is_skill = "Skill" in (card.type or "")
            for nm in {card.name, card.name_en}:
                if nm:
                    name_index[(_fold(nm), is_skill)].add(identity)
            for cs in card.card_sets:
                pkey = printing_key(cs.set_code)
                rkey = rarity_key(cs.set_rarity)
                if not pkey or not rkey or not cs.set_name:
                    continue
                set_slots[cs.set_name][identity].add((pkey, rkey))
                slot_codes.setdefault(f"{identity}|{pkey}|{rkey}", cs.set_code)

        # ---- metacard -> identity ------------------------------------------
        meta_names: Dict[int, Set[Tuple[str, bool]]] = defaultdict(set)
        for p in products:
            meta_names[p.id_metacard].add(normalize_product_name(p.name))
        meta_identity: Dict[int, str] = {}
        unresolved_meta = ambiguous_meta = 0
        for meta_id, keys in meta_names.items():
            found: Set[str] = set()
            for key in keys:
                found |= name_index.get(key, set())
            if len(found) == 1:
                meta_identity[meta_id] = next(iter(found))
            elif not found:
                unresolved_meta += 1
            else:
                ambiguous_meta += 1
                note("ambiguous_names", f"metacard {meta_id}: {sorted(k for k, _ in keys)} -> {sorted(found)}")

        # ---- expansion structure --------------------------------------------
        exp_products: Dict[int, Dict[str, List[CatalogProduct]]] = defaultdict(lambda: defaultdict(list))
        exp_dates: Dict[int, str] = {}
        products_unresolved_name = 0
        for p in products:
            identity = meta_identity.get(p.id_metacard)
            if identity is None:
                products_unresolved_name += 1
                note("unresolved_product_names", f"{p.id_product} {p.name} (expansion {p.id_expansion})")
                continue
            exp_products[p.id_expansion][identity].append(p)
            if p.date_added and (p.id_expansion not in exp_dates or p.date_added < exp_dates[p.id_expansion]):
                exp_dates[p.id_expansion] = p.date_added

        identity_sets: Dict[str, Set[str]] = defaultdict(set)
        for set_name, by_identity in set_slots.items():
            for identity in by_identity:
                identity_sets[identity].add(set_name)

        exp_choice: Dict[int, Tuple[str, float]] = {}
        # Expansions whose card list is (nearly) identical to a set: reprint runs.
        same_list: Dict[str, Set[int]] = defaultdict(set)
        for exp_id, by_identity in exp_products.items():
            exp_cards = set(by_identity)
            exp_total = sum(len(v) for v in by_identity.values())
            candidates: Set[str] = set()
            for identity in exp_cards:
                candidates |= identity_sets.get(identity, set())
            scored: List[Tuple[float, float, str]] = []
            for set_name in candidates:
                s_slots = set_slots[set_name]
                s_cards = set(s_slots)
                inter = exp_cards & s_cards
                jacc = len(inter) / len(exp_cards | s_cards)
                fit_num = sum(min(len(by_identity[c]), len(s_slots[c])) for c in inter)
                fit_den = max(exp_total, sum(len(v) for v in s_slots.values()))
                fit = fit_num / fit_den if fit_den else 0.0
                scored.append(((jacc + fit) / 2, jacc, set_name))
                if jacc >= self.reprint_jaccard:
                    same_list[set_name].add(exp_id)
            scored.sort(key=lambda t: (-t[0], t[2]))
            info: Dict[str, Any] = {"products": exp_total, "status": "unmatched"}
            if scored:
                best = scored[0]
                second = scored[1][0] if len(scored) > 1 else 0.0
                info.update(best_set=best[2], score=round(best[0], 4), jaccard=round(best[1], 4))
                if best[1] >= self.min_jaccard and best[0] - second >= self.min_margin:
                    exp_choice[exp_id] = (best[2], best[0])
                    info["status"] = "candidate"
                else:
                    info["status"] = "ambiguous"
                    note("ambiguous_expansions", f"{exp_id}: best {best[2]} ({best[0]:.2f}) vs {second:.2f}")
            mapping.expansions[str(exp_id)] = info

        # Mutual best: each set accepts at most one expansion.
        by_set: Dict[str, List[Tuple[float, int]]] = defaultdict(list)
        for exp_id, (set_name, score) in exp_choice.items():
            by_set[set_name].append((score, exp_id))
        accepted: Dict[int, str] = {}
        for set_name, claims in by_set.items():
            claims.sort(key=lambda t: (-t[0], t[1]))
            # A different expansion with the same card list is a reprint run that
            # the catalog cannot distinguish from this one: treat as contested.
            reprints = same_list.get(set_name, set())
            if len(reprints) > 1 and claims[0][1] in reprints:
                claim_ids = {e for _s, e in claims}
                claims = claims + [(claims[0][0], e) for e in sorted(reprints - claim_ids)]
                claims.sort(key=lambda t: (-t[0], t[1]))
            if len(claims) == 1 or (
                claims[0][0] - claims[1][0] >= self.contested_margin
                and not (len(reprints) > 1 and claims[0][1] in reprints)
            ):
                accepted[claims[0][1]] = set_name
                for _score, loser in claims[1:]:
                    mapping.expansions[str(loser)]["status"] = "lost_to_better_expansion"
                continue
            close = sorted({e for s, e in claims if claims[0][0] - s < self.contested_margin} | (reprints if claims[0][1] in reprints else set()))
            if self.contested_policy == "earliest":
                winner = min(close, key=lambda e: (exp_dates.get(e, "9999"), e))
                accepted[winner] = set_name
                for e in close:
                    if e != winner:
                        mapping.expansions[str(e)]["status"] = "contested_reprint"
            else:
                for e in close:
                    mapping.expansions[str(e)]["status"] = "contested_reprint"
                note("contested_sets", f"{set_name}: expansions {sorted(close)}")
            for s, e in claims:
                if e not in close and str(e) in mapping.expansions:
                    mapping.expansions[str(e)]["status"] = "lost_to_better_expansion"

        # ---- product -> slot -------------------------------------------------
        products_mapped = products_ambiguous = products_not_in_set = 0
        slot_owner: Dict[str, int] = {}
        conflicted: Set[str] = set()
        for exp_id, set_name in sorted(accepted.items()):
            mapping.expansions[str(exp_id)]["status"] = "mapped"
            s_slots = set_slots[set_name]
            for identity, plist in sorted(exp_products[exp_id].items()):
                slots = s_slots.get(identity)
                if not slots:
                    products_not_in_set += len(plist)
                    note("products_not_in_set", f"{plist[0].id_product} {plist[0].name} not in '{set_name}'")
                    continue
                keys = sorted(f"{identity}|{pkey}|{rkey}" for pkey, rkey in slots)
                if len(plist) == 1 and len(keys) == 1:
                    key = keys[0]
                    pid = plist[0].id_product
                    if key in slot_owner and slot_owner[key] != pid:
                        conflicted.add(key)
                        continue
                    slot_owner[key] = pid
                    mapping.slots[key] = {"p": pid, "e": exp_id, "m": "unique"}
                    products_mapped += 1
                else:
                    products_ambiguous += len(plist)
                    reason = f"{len(plist)} products / {len(keys)} printings in '{set_name}'"
                    for key in keys:
                        mapping.ambiguous.setdefault(key, reason)
                    note("ambiguous_printings", f"{plist[0].name} [{set_name}]: {reason}")
        for key in conflicted:
            mapping.slots.pop(key, None)
            mapping.ambiguous[key] = "several expansions claim this printing"

        # ---- manual overrides --------------------------------------------------
        overrides_applied = 0
        for key, pid in (overrides or {}).items():
            try:
                mapping.slots[key] = {"p": int(pid), "e": None, "m": "manual"}
            except (TypeError, ValueError):
                continue
            mapping.ambiguous.pop(key, None)
            overrides_applied += 1

        total_slots = len(slot_codes)
        mapping.stats = {
            "products_total": len(products),
            "products_mapped": products_mapped,
            "products_ambiguous": products_ambiguous,
            "products_unresolved_name": products_unresolved_name,
            "products_not_in_set": products_not_in_set,
            "products_in_unmapped_expansions": len(products)
            - products_unresolved_name
            - sum(sum(len(v) for v in exp_products[e].values()) for e in accepted),
            "metacards_total": len(meta_names),
            "metacards_resolved": len(meta_identity),
            "metacards_unresolved": unresolved_meta,
            "metacards_ambiguous": ambiguous_meta,
            "expansions_total": len(exp_products),
            "expansions_mapped": len(accepted),
            "expansions_contested": sum(1 for v in mapping.expansions.values() if v["status"] == "contested_reprint"),
            "expansions_ambiguous": sum(1 for v in mapping.expansions.values() if v["status"] == "ambiguous"),
            "printing_slots_total": total_slots,
            "printing_slots_mapped": len(mapping.slots),
            "printing_slots_ambiguous": len(mapping.ambiguous),
            "manual_overrides": overrides_applied,
        }
        mapping.samples = dict(samples)
        return mapping
