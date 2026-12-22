"""Verified mapping of Cardmarket products to OpenYuGi printings.

The Cardmarket catalog only carries ``idProduct``, ``name``, ``idExpansion``
and ``idMetacard``. No set code, no rarity. None of the public machine-readable
sources (YGOPRODeck, YAML Yugi, YGOJSON, Cardmarket's own bulk files) provides
a per-printing product ID (see docs/CardmarketMapping.md). Matching on names
alone would silently assign the price of one printing to another (Volcanic
Trooper exists in *Legendary Duelists: Soulburning Volcano*, product 725364,
and three times in the OCG *Duelist Pack: Duelists of Explosion*). The mapper
therefore only accepts links that are structurally unambiguous:

1. **Metacard -> card.** All product names of a Cardmarket metacard must
   resolve (normalized English name) to exactly one card identity (Konami
   database ID when known, which merges YGOPRODeck's alt-art duplicates).
2. **Expansion -> set.** Every expansion is scored against every YGOPRODeck
   set (``set_name``) sharing cards with it:
   ``score = (card-list Jaccard + slot-structure fit) / 2``. A link requires a
   mutual best match. Sets whose card list is shared by several expansions
   (reprint runs) are *contested* and stay unmapped, unless Cardmarket's own
   expansion name - taken from YGOPRODeck's card-level Cardmarket URLs - equals
   the set name for exactly one of them (official-name evidence). The
   ``earliest`` policy is an explicit opt-in.
3. **Product -> printing.** Inside a linked pair a product is assigned only if
   the card has exactly one product *and* one printing slot there.

Manual mappings (and blocks) are stored separately and always win; automatic
rebuilds can never overwrite them. Every mapping carries provenance: source,
strategy, verification status and verification time. Every unresolved slot is
classified by reason.

A *printing slot* is ``<identity>|<PREFIX>|<NUMBER>|<rarity>`` and is language
independent (``LD10-DE019`` and ``LD10-EN019`` share it), matching Cardmarket,
where language is an attribute of an offer, not of the product.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from src.core.models import ApiCard
from src.services.cardmarket.catalog import CatalogProduct
from src.services.multisource.yaml_yugi import printing_key, rarity_key

MAPPING_VERSION = 2
MAX_SAMPLES = 200

STRATEGY_UNIQUE = "unique_structural"
STRATEGY_OFFICIAL_NAME = "official_expansion_name"
STRATEGY_EARLIEST = "earliest_reprint_policy"
STRATEGY_MANUAL = "manual"
STRATEGY_PINNED = "pinned_database_field"

VERIFIED_AUTO = "auto_structural"
VERIFIED_NAME = "auto_name_confirmed"
VERIFIED_MANUAL = "manual_verified"
UNVERIFIED_POLICY = "policy_unverified"

# Reasons for unresolved printing slots (see docs/CardmarketMapping.md).
REASON_NAME = "card_name_unresolved"
REASON_NO_EXPANSION = "missing_expansion_association"
REASON_AMBIGUOUS_EXPANSION = "ambiguous_expansion"
REASON_REPRINT = "reprint_identical_card_list"
REASON_NO_PRODUCT = "missing_product_in_expansion"
REASON_MULTI_RARITY = "multiple_rarities_in_expansion"
REASON_ALT_ART = "multiple_products_one_printing"
REASON_COUNT_MISMATCH = "more_printings_than_products"
REASON_CONFLICT = "claimed_by_several_expansions"
REASON_BLOCKED = "manually_blocked"

_SKILL_SUFFIX = re.compile(r"\s*\(skill\)\s*$", re.IGNORECASE)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_CM_URL = re.compile(r"cardmarket\.com/[a-z]{2}/YuGiOh/Products/Singles/([^/?#]+)/", re.IGNORECASE)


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


def expansion_slug(name: str) -> str:
    """Cardmarket-style URL slug of an expansion/set name (used only for comparisons)."""
    text = unicodedata.normalize("NFKD", (name or "").replace("'", "").replace("&", "and"))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def card_identity(card: ApiCard) -> str:
    return f"k{card.konami_id}" if card.konami_id is not None else f"c{card.id}"


def slot_key(identity: str, set_code: str, rarity: str) -> Optional[str]:
    pkey = printing_key(set_code)
    rkey = rarity_key(rarity)
    if not pkey or not rkey:
        return None
    return f"{identity}|{pkey}|{rkey}"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_override(value: Any) -> Optional[Dict[str, Any]]:
    """Accept legacy ``{key: product_id}`` and rich ``{key: {...}}`` override entries."""
    if isinstance(value, dict):
        pid = value.get("product_id")
        try:
            pid = int(pid) if pid is not None else None
        except (TypeError, ValueError):
            return None
        out = dict(value)
        out["product_id"] = pid
        return out
    try:
        return {"product_id": int(value)}
    except (TypeError, ValueError):
        return None


@dataclass
class CardmarketMapping:
    slots: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    ambiguous: Dict[str, str] = field(default_factory=dict)
    unresolved: Dict[str, str] = field(default_factory=dict)
    blocked: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    expansions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    stats: Dict[str, Any] = field(default_factory=dict)
    samples: Dict[str, List[str]] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)
    # card id / alt-art image id -> identity, so quotes work without loading
    # the English database into memory.
    identities: Dict[str, str] = field(default_factory=dict)

    def lookup(self, key: Optional[str]) -> Tuple[Optional[int], str]:
        """Return (product_id, status) with status mapped|ambiguous|blocked|unmapped."""
        if not key:
            return None, "unmapped"
        hit = self.slots.get(key)
        if hit is not None:
            return int(hit["p"]), "mapped"
        if key in self.blocked:
            return None, "blocked"
        if key in self.ambiguous:
            return None, "ambiguous"
        return None, "unmapped"

    def product_for(self, card: ApiCard, set_code: str, rarity: str) -> Tuple[Optional[int], str]:
        return self.lookup(slot_key(card_identity(card), set_code, rarity))

    def apply_overrides(self, overrides: Dict[str, Any]) -> int:
        """Apply manual mappings/blocks on top of the automatic result."""
        applied = 0
        for key, raw in (overrides or {}).items():
            entry = normalize_override(raw)
            if entry is None:
                continue
            if entry["product_id"] is None:
                self.slots.pop(key, None)
                self.blocked[key] = entry
            else:
                self.blocked.pop(key, None)
                previous = self.slots.get(key) or {}
                self.slots[key] = {
                    "p": entry["product_id"],
                    "e": entry.get("expansion_id"),
                    "m": STRATEGY_MANUAL,
                    "v": VERIFIED_MANUAL,
                    "src": "user",
                    "card_id": entry.get("card_id", previous.get("card_id")),
                    "set_code": entry.get("set_code", previous.get("set_code")),
                    "rarity": entry.get("rarity", previous.get("rarity")),
                    "variant_id": entry.get("variant_id", previous.get("variant_id")),
                    "at": entry.get("verified_at"),
                    "note": entry.get("note"),
                    "auto": {k: previous.get(k) for k in ("p", "e", "m")} if previous.get("m") not in (None, STRATEGY_MANUAL) else None,
                }
            self.ambiguous.pop(key, None)
            self.unresolved.pop(key, None)
            applied += 1
        return applied

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": MAPPING_VERSION,
            "meta": self.meta,
            "stats": self.stats,
            "slots": self.slots,
            "ambiguous": self.ambiguous,
            "unresolved": self.unresolved,
            "blocked": self.blocked,
            "expansions": self.expansions,
            "samples": self.samples,
            "identities": self.identities,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CardmarketMapping":
        if not isinstance(data, dict) or data.get("version") != MAPPING_VERSION:
            return cls()
        return cls(**{k: dict(data.get(k) or {}) for k in (
            "slots", "ambiguous", "unresolved", "blocked", "expansions", "stats", "samples", "meta", "identities"
        )})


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
        overrides: Optional[Dict[str, Any]] = None,
    ) -> CardmarketMapping:
        products = list(products)
        cards = list(cards)
        mapping = CardmarketMapping()
        samples: Dict[str, List[str]] = defaultdict(list)
        built_at = _now()

        def note(cat: str, text: str) -> None:
            if len(samples[cat]) < MAX_SAMPLES:
                samples[cat].append(text)

        # ---- card index ------------------------------------------------------
        name_index: Dict[Tuple[str, bool], Set[str]] = defaultdict(set)
        set_slots: Dict[str, Dict[str, Set[Tuple[str, str]]]] = defaultdict(lambda: defaultdict(set))
        slot_info: Dict[str, Dict[str, Any]] = {}
        slot_sets: Dict[str, Set[str]] = defaultdict(set)
        identity_url_slug: Dict[str, str] = {}
        for card in cards:
            identity = card_identity(card)
            mapping.identities.setdefault(str(card.id), identity)
            for img in card.card_images:
                mapping.identities.setdefault(str(img.id), identity)
            is_skill = "Skill" in (card.type or "")
            for nm in {card.name, card.name_en}:
                if nm:
                    name_index[(_fold(nm), is_skill)].add(identity)
            if card.cardmarket_ref_url:
                m = _CM_URL.search(card.cardmarket_ref_url)
                if m:
                    identity_url_slug.setdefault(identity, m.group(1).lower())
            for cs in card.card_sets:
                pkey = printing_key(cs.set_code)
                rkey = rarity_key(cs.set_rarity)
                if not pkey or not rkey or not cs.set_name:
                    continue
                set_slots[cs.set_name][identity].add((pkey, rkey))
                key = f"{identity}|{pkey}|{rkey}"
                slot_sets[key].add(cs.set_name)
                if key not in slot_info or (cs.print_language in (None, "EN") and slot_info[key].get("lang") not in (None, "EN")):
                    slot_info[key] = {
                        "card_id": card.id,
                        "set_code": cs.set_code,
                        "rarity": cs.set_rarity,
                        "variant_id": cs.variant_id,
                        "lang": cs.print_language,
                    }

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
        identity_expansions: Dict[str, Set[int]] = defaultdict(set)
        products_unresolved_name = 0
        for p in products:
            identity = meta_identity.get(p.id_metacard)
            if identity is None:
                products_unresolved_name += 1
                note("unresolved_product_names", f"{p.id_product} {p.name} (expansion {p.id_expansion})")
                continue
            exp_products[p.id_expansion][identity].append(p)
            identity_expansions[identity].add(p.id_expansion)
            if p.date_added and (p.id_expansion not in exp_dates or p.date_added < exp_dates[p.id_expansion]):
                exp_dates[p.id_expansion] = p.date_added

        # ---- official expansion names (from card-level Cardmarket URLs) -------
        slug_identities: Dict[str, Set[str]] = defaultdict(set)
        for identity, slug in identity_url_slug.items():
            slug_identities[slug].add(identity)
        exp_official_slug: Dict[int, str] = {}
        for slug, identities in slug_identities.items():
            candidates: Optional[Set[int]] = None
            for identity in identities:
                exps = identity_expansions.get(identity, set())
                candidates = set(exps) if candidates is None else candidates & exps
            if candidates and len(candidates) == 1:
                exp_official_slug[next(iter(candidates))] = slug

        identity_sets: Dict[str, Set[str]] = defaultdict(set)
        for set_name, by_identity in set_slots.items():
            for identity in by_identity:
                identity_sets[identity].add(set_name)

        exp_choice: Dict[int, Tuple[str, float]] = {}
        same_list: Dict[str, Set[int]] = defaultdict(set)
        set_has_candidate: Set[str] = set()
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
            if exp_id in exp_official_slug:
                info["official_slug"] = exp_official_slug[exp_id]
            if scored:
                best = scored[0]
                second = scored[1][0] if len(scored) > 1 else 0.0
                info.update(best_set=best[2], score=round(best[0], 4), jaccard=round(best[1], 4))
                set_has_candidate.add(best[2])
                official = exp_official_slug.get(exp_id)
                if official and official != expansion_slug(best[2]):
                    # Cardmarket's own name says this expansion is something else.
                    named_set = next((s for _sc, _j, s in scored if expansion_slug(s) == official), None)
                    if named_set is not None:
                        info["status"] = "ambiguous"
                        info["note"] = f"official name '{official}' contradicts best structural match"
                        note("ambiguous_expansions", f"{exp_id}: official '{official}' vs structural '{best[2]}'")
                        mapping.expansions[str(exp_id)] = info
                        continue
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
        accepted: Dict[int, Tuple[str, str, str]] = {}  # exp -> (set, strategy, verification)
        contested_sets: Set[str] = set()

        def verification_for(exp_id: int, set_name: str) -> str:
            return VERIFIED_NAME if exp_official_slug.get(exp_id) == expansion_slug(set_name) else VERIFIED_AUTO

        for set_name, claims in by_set.items():
            claims.sort(key=lambda t: (-t[0], t[1]))
            reprints = same_list.get(set_name, set())
            is_reprint = len(reprints) > 1 and claims[0][1] in reprints
            if is_reprint:
                claim_ids = {e for _s, e in claims}
                claims = claims + [(claims[0][0], e) for e in sorted(reprints - claim_ids)]
                claims.sort(key=lambda t: (-t[0], t[1]))
            if len(claims) == 1 or (claims[0][0] - claims[1][0] >= self.contested_margin and not is_reprint):
                winner = claims[0][1]
                accepted[winner] = (set_name, STRATEGY_UNIQUE, verification_for(winner, set_name))
                for _score, loser in claims[1:]:
                    mapping.expansions[str(loser)]["status"] = "lost_to_better_expansion"
                continue
            close = sorted({e for s, e in claims if claims[0][0] - s < self.contested_margin} | (reprints if is_reprint else set()))
            official = [e for e in close if exp_official_slug.get(e) == expansion_slug(set_name)]
            if len(official) == 1:
                winner = official[0]
                accepted[winner] = (set_name, STRATEGY_OFFICIAL_NAME, VERIFIED_NAME)
                for e in close:
                    if e != winner:
                        mapping.expansions[str(e)]["status"] = "reprint_of_named_expansion"
            elif self.contested_policy == "earliest":
                winner = min(close, key=lambda e: (exp_dates.get(e, "9999"), e))
                accepted[winner] = (set_name, STRATEGY_EARLIEST, UNVERIFIED_POLICY)
                for e in close:
                    if e != winner:
                        mapping.expansions[str(e)]["status"] = "contested_reprint"
            else:
                contested_sets.add(set_name)
                for e in close:
                    mapping.expansions[str(e)]["status"] = "contested_reprint"
                note("contested_sets", f"{set_name}: expansions {sorted(close)}")
            for _s, e in claims:
                if e not in close and str(e) in mapping.expansions:
                    mapping.expansions[str(e)]["status"] = "lost_to_better_expansion"

        # ---- product -> slot -------------------------------------------------
        products_mapped = products_ambiguous = products_not_in_set = 0
        slot_owner: Dict[str, int] = {}
        conflicted: Set[str] = set()
        set_expansion: Dict[str, int] = {}
        for exp_id, (set_name, strategy, verification) in sorted(accepted.items()):
            set_expansion[set_name] = exp_id
            mapping.expansions[str(exp_id)].update(status="mapped", mapped_set=set_name, verification=verification, strategy=strategy)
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
                    info = slot_info.get(key, {})
                    mapping.slots[key] = {
                        "p": pid,
                        "e": exp_id,
                        "m": strategy,
                        "v": verification,
                        "src": "cardmarket_catalog",
                        "card_id": info.get("card_id"),
                        "set_code": info.get("set_code"),
                        "rarity": info.get("rarity"),
                        "variant_id": info.get("variant_id"),
                        "at": built_at,
                    }
                    products_mapped += 1
                else:
                    products_ambiguous += len(plist)
                    if len(plist) > 1 and len(keys) > 1:
                        reason = REASON_MULTI_RARITY
                    elif len(plist) > 1:
                        reason = REASON_ALT_ART
                    else:
                        reason = REASON_COUNT_MISMATCH
                    for key in keys:
                        mapping.ambiguous.setdefault(key, reason)
                    note(reason, f"{plist[0].name} [{set_name}]: {len(plist)} products / {len(keys)} printings")
        for key in conflicted:
            mapping.slots.pop(key, None)
            mapping.ambiguous[key] = REASON_CONFLICT

        # ---- classify every remaining slot -----------------------------------
        for key in slot_info:
            if key in mapping.slots or key in mapping.ambiguous:
                continue
            identity = key.split("|", 1)[0]
            sets_of_slot = slot_sets.get(key, set())
            if identity not in identity_expansions:
                reason = REASON_NAME
            elif sets_of_slot & contested_sets:
                reason = REASON_REPRINT
            elif any(s in set_expansion for s in sets_of_slot):
                reason = REASON_NO_PRODUCT
            elif sets_of_slot & set_has_candidate:
                reason = REASON_AMBIGUOUS_EXPANSION
            else:
                reason = REASON_NO_EXPANSION
            mapping.unresolved[key] = reason

        overrides_applied = mapping.apply_overrides(overrides or {})

        reasons = Counter(mapping.ambiguous.values())
        reasons.update(mapping.unresolved.values())
        reasons.update({REASON_BLOCKED: len(mapping.blocked)} if mapping.blocked else {})
        verification = Counter(s.get("v") for s in mapping.slots.values())
        total_slots = len(slot_info)
        mapping.stats = {
            "products_total": len(products),
            "products_mapped": products_mapped,
            "products_ambiguous": products_ambiguous,
            "products_unresolved_name": products_unresolved_name,
            "products_not_in_set": products_not_in_set,
            "metacards_total": len(meta_names),
            "metacards_resolved": len(meta_identity),
            "metacards_unresolved": unresolved_meta,
            "metacards_ambiguous": ambiguous_meta,
            "expansions_total": len(exp_products),
            "expansions_mapped": len(accepted),
            "expansions_name_confirmed": sum(1 for _s, _st, v in accepted.values() if v == VERIFIED_NAME),
            "expansions_contested": sum(1 for v in mapping.expansions.values() if v["status"] == "contested_reprint"),
            "expansions_ambiguous": sum(1 for v in mapping.expansions.values() if v["status"] == "ambiguous"),
            "expansions_with_official_name": len(exp_official_slug),
            "printing_slots_total": total_slots,
            "printing_slots_mapped": len(mapping.slots),
            "printing_slots_ambiguous": len(mapping.ambiguous),
            "printing_slots_unresolved": len(mapping.unresolved),
            "printing_slots_blocked": len(mapping.blocked),
            "mapping_coverage_pct": round(len(mapping.slots) / total_slots * 100, 2) if total_slots else 0.0,
            "unresolved_by_reason": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
            "mapped_by_verification": dict(verification),
            "manual_overrides": overrides_applied,
        }
        mapping.samples = dict(samples)
        return mapping
