"""Deterministic, idempotent merge of YAML Yugi printings into card databases.

The YGOPRODeck API returns localized *names and texts* for German, French,
Italian and Portuguese, but every printing it lists is an **English** printing
(``LD10-EN019``), and cards without a translation on YGOPRODeck are missing
entirely. YAML Yugi lists the genuine localized printings (``LD10-DE019``)
per language. This module adds those printings – and, where the card is
missing completely, the card itself – without ever:

* changing or removing existing entries (manual corrections, custom variants
  and Cardmarket associations are preserved),
* deriving localized set codes by replacing ``EN`` with another region,
* importing preliminary set codes (``MZMC-DE0??``) as confirmed printings,
* inventing translations, attributes or identifiers.

Identity resolution (YAML Yugi card -> OpenYuGi card id), strongest first:

1. Printed password (leading zeros handled numerically).
2. Konami database ID, verified against the English YGOPRODeck reference
   (``misc_info.konami_id``) or a previously merged entry.
3. YGOPRODeck "fake password" for cards without a printed password.

If password and Konami ID point at two different cards the entry is reported
as a conflict and skipped. Cards that are unknown to YGOPRODeck keep their
printed password as ID; cards without any password get a deterministic
synthetic ID ``1_000_000_000 + konami_id`` so repeated merges always produce
the same ID.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from src.core.constants import RARITY_ABBREVIATIONS
from src.core.models import ApiCard, ApiCardSet
from src.core.utils import generate_variant_id, normalize_card_name
from src.services.multisource.yaml_yugi import (
    LINK_ARROW_MAP,
    SUPPORTED_LANGUAGES,
    YamlYugiCard,
    canonical_rarity,
    parse_set_code,
    printing_key,
    rarity_key,
    region_allowed,
)

logger = logging.getLogger(__name__)

SOURCE_TAG = "yaml_yugi"
SYNTHETIC_ID_BASE = 1_000_000_000
MAX_REPORT_ITEMS = 200


def synthetic_card_id(konami_id: int) -> int:
    return SYNTHETIC_ID_BASE + int(konami_id)


@dataclass
class MergeReport:
    language: str
    source_cards: int = 0
    cards_before: int = 0
    printings_before: int = 0
    cards_after: int = 0
    printings_after: int = 0
    cards_added: int = 0
    cards_added_without_template: int = 0
    printings_added: int = 0
    printings_existing: int = 0
    identifiers_filled: int = 0
    cards_without_language: int = 0
    preliminary_set_codes: int = 0
    region_mismatches: int = 0
    printings_without_rarity: int = 0
    missing_translations: int = 0
    missing_texts: int = 0
    unofficial_translations_skipped: int = 0
    identity_conflicts: int = 0
    unresolved_identifiers: int = 0
    rarity_counts: Dict[str, int] = field(default_factory=dict)
    samples: Dict[str, List[str]] = field(default_factory=dict)

    def note(self, category: str, text: str) -> None:
        bucket = self.samples.setdefault(category, [])
        if len(bucket) < MAX_REPORT_ITEMS:
            bucket.append(text)

    @property
    def unresolved_printings(self) -> int:
        return self.preliminary_set_codes + self.region_mismatches + self.printings_without_rarity

    def to_dict(self) -> Dict[str, Any]:
        data = {k: v for k, v in self.__dict__.items()}
        data["unresolved_printings"] = self.unresolved_printings
        return data


@dataclass
class MergeResult:
    cards: List[ApiCard]
    report: MergeReport


def _default_image_id(card: ApiCard) -> Optional[int]:
    return card.card_images[0].id if card.card_images else None


def _rarity_code(rarity: str) -> str:
    abbr = RARITY_ABBREVIATIONS.get(rarity)
    return f"({abbr})" if abbr else ""


class _TypeResolver:
    """Maps YAML Yugi type lines to YGOPRODeck ``type``/``frameType`` values.

    The table is learned from the English reference database itself, so the
    produced strings are exactly those used elsewhere in OpenYuGi.
    """

    def __init__(self, reference: Iterable[ApiCard]):
        self.table: Dict[Tuple[str, ...], Tuple[str, str]] = {}
        counts: Counter = Counter()
        for card in reference:
            if card.typeline and "Monster" in (card.type or ""):
                key = tuple(t.strip() for t in card.typeline[1:])
                counts[(key, card.type, card.frameType)] += 1
        for (key, type_, frame), _n in counts.most_common():
            self.table.setdefault(key, (type_, frame))

    def resolve(self, yy: YamlYugiCard) -> Optional[Tuple[str, str, Optional[str], List[str]]]:
        """Return (type, frameType, race, typeline) or ``None`` if unknown."""
        if yy.card_type in ("Spell", "Trap"):
            return f"{yy.card_type} Card", yy.card_type.lower(), yy.spell_trap_property, []
        if yy.card_type != "Monster" or not yy.monster_type_line:
            return None
        tokens = [t.strip() for t in yy.monster_type_line.split("/") if t.strip()]
        if not tokens:
            return None
        race, rest = tokens[0], tuple(tokens[1:])
        hit = self.table.get(rest)
        if hit is None:
            return None
        return hit[0], hit[1], race, [race, *rest]


class LocalizedDatabaseMerger:
    """Merges YAML Yugi data into one language database."""

    def __init__(self, allow_unofficial_translations: bool = False):
        self.allow_unofficial_translations = allow_unofficial_translations

    def merge(
        self,
        language: str,
        local_cards: List[ApiCard],
        yaml_cards: Sequence[YamlYugiCard],
        reference_cards: Optional[Sequence[ApiCard]] = None,
    ) -> MergeResult:
        """Merge ``yaml_cards`` into ``local_cards`` (modified in place).

        ``reference_cards`` is the English database used as technical metadata
        reference (types, stats, images, Konami IDs). For English the local
        database is its own reference.
        """
        language = language.lower()
        yy_lang = SUPPORTED_LANGUAGES.get(language)
        report = MergeReport(language=language, source_cards=len(yaml_cards))
        report.cards_before = len(local_cards)
        report.printings_before = sum(len(c.card_sets) for c in local_cards)
        if yy_lang is None:
            report.note("errors", f"Unsupported language {language}")
            return MergeResult(local_cards, report)

        reference = list(reference_cards) if reference_cards is not None else list(local_cards)
        type_resolver = _TypeResolver(reference)

        # --- Indexes -----------------------------------------------------
        ref_by_id: Dict[int, ApiCard] = {}
        ref_by_image: Dict[int, ApiCard] = {}
        ref_by_konami: Dict[int, ApiCard] = {}
        ref_images: Dict[Tuple[int, str, str], int] = {}
        for card in reference:
            ref_by_id.setdefault(card.id, card)
            for img in card.card_images:
                ref_by_image.setdefault(img.id, card)
            for alt in card.alt_ids:
                ref_by_image.setdefault(alt, card)
            if card.konami_id is not None:
                ref_by_konami.setdefault(card.konami_id, card)
            for cs in card.card_sets:
                key = printing_key(cs.set_code)
                if key and cs.image_id is not None:
                    ref_images.setdefault((card.id, key, rarity_key(cs.set_rarity)), cs.image_id)

        # YGOPRODeck uses the same IDs (or alt-art image IDs) in every language,
        # so localized entries inherit the verified Konami ID of the English one.
        if reference_cards is not None:
            for card in local_cards:
                if card.konami_id is None:
                    ref = ref_by_id.get(card.id) or ref_by_image.get(card.id)
                    if ref is not None and ref.konami_id is not None:
                        card.konami_id = ref.konami_id
                        report.identifiers_filled += 1

        local_by_id: Dict[int, ApiCard] = {}
        local_by_image: Dict[int, ApiCard] = {}
        local_by_konami: Dict[int, ApiCard] = {}
        for card in local_cards:
            local_by_id.setdefault(card.id, card)
            for img in card.card_images:
                local_by_image.setdefault(img.id, card)
            for alt in card.alt_ids:
                local_by_image.setdefault(alt, card)
            if card.konami_id is not None:
                local_by_konami.setdefault(card.konami_id, card)

        # Cards created earlier by the Yugipedia importer get random IDs in the
        # 900,000,000 range and carry no Konami ID. Recognise them by exact
        # normalized name so the merge attaches printings instead of creating
        # a duplicate card under a second ID.
        custom_by_name: Dict[str, ApiCard] = {}
        for card in local_cards:
            if 900_000_000 <= card.id < SYNTHETIC_ID_BASE and card.konami_id is None:
                for nm in (card.name, card.name_en):
                    if nm:
                        custom_by_name.setdefault(normalize_card_name(nm), card)

        existing_keys: Dict[int, set] = {}

        def _existing(card: ApiCard) -> set:
            keys = existing_keys.get(card.id)
            if keys is None:
                keys = {(cs.set_code.strip().upper(), rarity_key(cs.set_rarity)) for cs in card.card_sets if cs.set_code}
                existing_keys[card.id] = keys
            return keys

        new_cards: Dict[int, ApiCard] = {}

        for yy in sorted(yaml_cards, key=lambda c: c.source_id):
            printings_raw = yy.sets.get(yy_lang) or []
            if not printings_raw:
                report.cards_without_language += 1
                continue

            card_id, existing, template, conflict = self._resolve_identity(
                yy, local_by_id, local_by_image, local_by_konami, ref_by_id, ref_by_image, ref_by_konami
            )
            if conflict:
                report.identity_conflicts += 1
                report.note("identity_conflicts", f"{yy.source_id} {yy.names.get('en', '?')}: {conflict}")
                continue
            if card_id is None:
                report.unresolved_identifiers += 1
                report.note("unresolved_identifiers", f"{yy.source_id} {yy.names.get('en', '?')}")
                continue
            if existing is None and card_id in new_cards:
                existing = new_cards[card_id]
            if existing is None and template is None and custom_by_name:
                for nm in (yy.names.get(yy_lang), yy.names.get("en")):
                    custom = custom_by_name.get(normalize_card_name(nm)) if nm else None
                    if custom is not None:
                        existing = custom
                        report.note("matched_custom_cards", f"{yy.source_id} -> custom card {custom.id} ({custom.name})")
                        break

            printings = self._valid_printings(yy, yy_lang, report)
            if not printings:
                continue

            if existing is None:
                card = self._build_card(language, yy_lang, yy, card_id, template, type_resolver, report)
                if card is None:
                    continue
                new_cards[card_id] = card
                local_by_id[card_id] = card
                if card.konami_id is not None:
                    local_by_konami.setdefault(card.konami_id, card)
                existing = card
                report.cards_added += 1
                if template is None:
                    report.cards_added_without_template += 1
            else:
                report.identifiers_filled += self._fill_identifiers(existing, yy, language)

            keys = _existing(existing)
            default_img = _default_image_id(existing)
            for code, set_name, rarity in printings:
                dedupe = (code, rarity_key(rarity))
                if dedupe in keys:
                    report.printings_existing += 1
                    continue
                pkey = printing_key(code)
                image_id = ref_images.get((existing.id, pkey, rarity_key(rarity))) if pkey else None
                if image_id is None:
                    image_id = default_img
                new_set = ApiCardSet(
                    variant_id=generate_variant_id(existing.id, code, rarity, image_id),
                    set_name=set_name,
                    set_code=code,
                    set_rarity=rarity,
                    set_rarity_code=_rarity_code(rarity),
                    set_price=None,
                    image_id=image_id,
                    source=SOURCE_TAG,
                    print_language=language.upper(),
                )
                existing.card_sets.append(new_set)
                keys.add(dedupe)
                report.printings_added += 1
                report.rarity_counts[rarity] = report.rarity_counts.get(rarity, 0) + 1

        merged = list(local_cards)
        merged.extend(new_cards[cid] for cid in sorted(new_cards))
        report.cards_after = len(merged)
        report.printings_after = sum(len(c.card_sets) for c in merged)
        return MergeResult(merged, report)

    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_identity(yy, local_by_id, local_by_image, local_by_konami, ref_by_id, ref_by_image, ref_by_konami):
        """Return (card_id, existing_local_card, reference_template, conflict_message)."""

        def lookup(value: Optional[int], *indexes) -> Optional[ApiCard]:
            if value is None:
                return None
            for index in indexes:
                hit = index.get(value)
                if hit is not None:
                    return hit
            return None

        def first(*candidates: Optional[ApiCard]) -> Optional[ApiCard]:
            return next((c for c in candidates if c is not None), None)

        # Prefer the existing local entry (collections reference its ID), then
        # the English reference. Within each, password > Konami ID > fake password.
        local_hit = first(
            lookup(yy.password, local_by_id, local_by_image),
            lookup(yy.konami_id, local_by_konami),
            lookup(yy.fake_password, local_by_id, local_by_image),
        )
        ref_hit = first(
            lookup(yy.password, ref_by_id, ref_by_image),
            lookup(yy.konami_id, ref_by_konami),
            lookup(yy.fake_password, ref_by_id, ref_by_image),
        )
        for hit in (local_hit, ref_hit):
            if hit is not None and hit.konami_id is not None and yy.konami_id is not None and hit.konami_id != yy.konami_id:
                return None, None, None, (
                    f"card {hit.id} has Konami ID {hit.konami_id}, source says {yy.konami_id}"
                )
        if local_hit is not None and ref_hit is not None and local_hit.id != ref_hit.id:
            same_konami = local_hit.konami_id is not None and local_hit.konami_id == ref_hit.konami_id
            if not same_konami:
                return None, None, None, f"local card {local_hit.id} and reference card {ref_hit.id} disagree"
        hits = [h for h in (local_hit, ref_hit) if h is not None]

        if hits:
            card_id = hits[0].id
        elif yy.password is not None:
            card_id = yy.password
        elif yy.fake_password is not None:
            card_id = yy.fake_password
        elif yy.konami_id is not None:
            card_id = synthetic_card_id(yy.konami_id)
        else:
            return None, None, None, None

        # Guard against a fresh ID colliding with an unrelated existing card.
        existing = local_by_id.get(card_id)
        if existing is not None and not hits:
            if existing.konami_id is not None and yy.konami_id is not None and existing.konami_id != yy.konami_id:
                return None, None, None, f"id {card_id} already used by Konami ID {existing.konami_id}"
        template = ref_by_id.get(card_id)
        return card_id, existing, template, None

    @staticmethod
    def _valid_printings(yy: YamlYugiCard, yy_lang: str, report: MergeReport):
        result: List[Tuple[str, str, str]] = []
        seen = set()
        for printing in yy.sets.get(yy_lang) or []:
            code = printing.set_code.strip().upper()
            parsed = parse_set_code(code)
            if parsed is None:
                report.preliminary_set_codes += 1
                report.note("preliminary_set_codes", f"{code} ({yy.names.get('en', yy.source_id)})")
                continue
            if not region_allowed(yy_lang, parsed[1]):
                report.region_mismatches += 1
                report.note("region_mismatches", f"{code} listed as {yy_lang} ({yy.names.get('en', yy.source_id)})")
                continue
            rarities = [canonical_rarity(r) for r in printing.rarities]
            rarities = [r for r in rarities if r]
            if not rarities:
                report.printings_without_rarity += 1
                report.note("printings_without_rarity", f"{code} ({yy.names.get('en', yy.source_id)})")
                continue
            for rarity in rarities:
                key = (code, rarity_key(rarity))
                if key in seen:
                    continue
                seen.add(key)
                result.append((code, printing.set_name or "Unknown Set", rarity))
        result.sort(key=lambda p: (p[0], p[2]))
        return result

    @staticmethod
    def _fill_identifiers(card: ApiCard, yy: YamlYugiCard, language: str = "de") -> int:
        """Fill *missing* identifiers only; never overwrite existing values."""
        filled = 0
        if card.konami_id is None and yy.konami_id is not None:
            card.konami_id = yy.konami_id
            filled += 1
        # name_en is only meaningful for localized databases (English entries keep it empty,
        # exactly as when they are created, so repeated merges are byte-identical).
        if language != "en" and not card.name_en and yy.names.get("en") and not yy.is_unofficial("en", "name"):
            card.name_en = yy.names["en"]
            filled += 1
        if yy.fake_password is not None and yy.fake_password != card.id and yy.fake_password not in card.alt_ids:
            card.alt_ids = sorted({*card.alt_ids, yy.fake_password})
            filled += 1
        return filled

    def _localized_text(self, yy: YamlYugiCard, yy_lang: str) -> Optional[str]:
        text = yy.texts.get(yy_lang)
        if text is None:
            return None
        pend = yy.pendulum_effects.get(yy_lang)
        if pend:
            return f"[ Pendulum Effect ] \n{pend}\n\n[ Monster Effect ] \n{text}"
        return text

    def _build_card(self, language, yy_lang, yy, card_id, template, type_resolver, report) -> Optional[ApiCard]:
        name = yy.names.get(yy_lang)
        label = f"{yy.source_id} {yy.names.get('en', '?')}"
        if not name:
            report.missing_translations += 1
            report.note("missing_translations", label)
            return None
        if yy.is_unofficial(yy_lang, "name") and not self.allow_unofficial_translations:
            report.unofficial_translations_skipped += 1
            report.note("unofficial_translations", label)
            return None
        desc = self._localized_text(yy, yy_lang)
        if desc is None or (yy.is_unofficial(yy_lang, "text") and not self.allow_unofficial_translations):
            report.missing_texts += 1
            report.note("missing_texts", label)
            desc = ""

        alt_ids = sorted({x for x in (yy.fake_password,) if x is not None and x != card_id})
        name_en = yy.names.get("en") if not yy.is_unofficial("en", "name") else None

        if template is not None:
            data = template.model_dump(by_alias=True)
            data.update(
                id=card_id,
                name=name,
                desc=desc,
                card_sets=[],
                card_prices=[],
                name_en=template.name_en or template.name if language != "en" else None,
                konami_id=template.konami_id if template.konami_id is not None else yy.konami_id,
                alt_ids=sorted({*template.alt_ids, *alt_ids}),
                source=SOURCE_TAG,
            )
            if language == "en":
                data["name_en"] = None
            return ApiCard(**data)

        resolved = type_resolver.resolve(yy)
        if resolved is None:
            report.unresolved_identifiers += 1
            report.note("unknown_card_type", f"{label} ({yy.card_type} / {yy.monster_type_line})")
            return None
        type_, frame, race, typeline = resolved
        is_link = "Link" in typeline
        is_xyz = "Xyz" in typeline
        return ApiCard(
            id=card_id,
            name=name,
            type=type_,
            frameType=frame,
            desc=desc,
            typeline=typeline or None,
            race=race,
            atk=yy.atk,
            **{"def": None if is_link else yy.def_},
            level=None if is_link else (yy.rank if is_xyz else yy.level),
            scale=yy.pendulum_scale,
            linkval=len(yy.link_arrows) if is_link else None,
            linkmarkers=[LINK_ARROW_MAP.get(a, a) for a in yy.link_arrows] if is_link else None,
            attribute=yy.attribute,
            archetype=None,  # YAML Yugi 'series' is not equivalent to YGOPRODeck archetypes
            card_images=[],
            card_sets=[],
            card_prices=[],
            name_en=name_en if language != "en" else None,
            konami_id=yy.konami_id,
            alt_ids=alt_ids,
            source=SOURCE_TAG,
        )
