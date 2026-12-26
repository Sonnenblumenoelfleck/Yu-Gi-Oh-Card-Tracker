"""Deck loading and validation for engine duels.

Virtual duels never modify collections: decks are read, copied into the duel and
validated; nothing is written back.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .engine_cards import EngineCardIndex
from .formats import DuelFormat
from .identity import IdentityResolver, parse_card_id

BANLIST_LIMITS = {"forbidden": 0, "banned": 0, "limited": 1, "semi-limited": 2, "semi limited": 2, "unlimited": 3}


@dataclass
class DeckList:
    name: str
    main: List[int]
    extra: List[int]
    side: List[int] = field(default_factory=list)
    source: str = ""

    def to_dict(self) -> Dict:
        return {"name": self.name, "main": self.main, "extra": self.extra, "side": self.side, "source": self.source}


def parse_ydk(text: str, name: str = "Imported deck") -> DeckList:
    """Parse YDK text (#main / #extra / !side). Lines with leading zeros are accepted."""
    section = "main"
    out = {"main": [], "extra": [], "side": []}
    for line in (text or "").splitlines()[:600]:
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith("#main"):
            section = "main"
        elif low.startswith("#extra"):
            section = "extra"
        elif low.startswith("!side"):
            section = "side"
        elif s[0] in "#!":
            continue
        else:
            cid = parse_card_id(s.split()[0])
            if cid is not None:
                out[section].append(cid)
    return DeckList(name, out["main"], out["extra"], out["side"], source="ydk")


def to_ydk(deck: DeckList) -> str:
    lines = ["#created by OpenYuGi", "#main", *map(str, deck.main), "#extra", *map(str, deck.extra), "!side",
             *map(str, deck.side)]
    return "\n".join(lines) + "\n"


def load_saved_deck(filename: str, group: str = "main") -> DeckList:
    from src.core.persistence import persistence
    deck = persistence.load_deck(filename, group)
    return DeckList(deck.name or filename, list(deck.main), list(deck.extra), list(deck.side),
                    source=f"{group}/{filename}")


def banlist_file(prefix: Optional[str], banlist_dir: Optional[str] = None, day: Optional[str] = None) -> Optional[str]:
    """The file of the list in force: the newest '<prefix>_<date>.json' (or '<prefix>.json'); with ``day``, the newest
    dated one on or before that day (an undated list says nothing about a day)."""
    if not prefix:
        return None
    banlist_dir = banlist_dir or os.path.join(os.getcwd(), "data", "banlists")
    if not os.path.isdir(banlist_dir):
        return None
    if day:
        # A day in the past: the official dated lists and the owner's own historical ones ("<prefix>-historical",
        # an own list may not take an official name), the newest on or before the day.
        dated = re.compile(rf"^({re.escape(prefix)}|{re.escape(prefix)}-historical)_(\d{{4}}-\d{{2}}-\d{{2}})\.json$")
        found = sorted((m.group(2), f) for f in os.listdir(banlist_dir) if (m := dated.match(f)) and m.group(2) <= day)
        return os.path.join(banlist_dir, found[-1][1]) if found else None
    pat = re.compile(rf"^{re.escape(prefix)}(_\d{{4}}-\d{{2}}-\d{{2}})?\.json$")
    files = sorted(f for f in os.listdir(banlist_dir) if pat.match(f))
    return os.path.join(banlist_dir, files[-1]) if files else None


def load_banlist(prefix: Optional[str], banlist_dir: Optional[str] = None, day: Optional[str] = None) -> Dict[int, int]:
    """The list in force (``banlist_file``) as {card_id: max copies}."""
    path = banlist_file(prefix, banlist_dir, day)
    if not path:
        return {}
    banlist_dir, files = os.path.dirname(path), [os.path.basename(path)]
    if not files:
        return {}
    try:
        with open(os.path.join(banlist_dir, files[-1])) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for k, v in (data.get("cards") or {}).items():
        cid = parse_card_id(str(k))
        if cid is not None:
            out[cid] = BANLIST_LIMITS.get(str(v).strip().lower(), 3)
    return out


@dataclass
class DeckReport:
    ok: bool
    errors: List[str]
    warnings: List[str]
    main: List[int]
    extra: List[int]
    resolutions: List[Dict]
    missing: List[Dict]
    unplayable: List[Dict]
    ownership: Optional[Dict] = None

    def to_dict(self) -> Dict:
        return self.__dict__.copy()


def validate_deck(deck: DeckList, fmt: DuelFormat, index: EngineCardIndex, resolver: IdentityResolver,
                  banlist: Optional[Dict[int, int]] = None,
                  owned_counts: Optional[Callable[[int], int]] = None,
                  pool: Optional[Callable[[int], Tuple[bool, str]]] = None) -> DeckReport:
    """Validate sizes, copy limits, banlist, engine availability and (optionally) ownership.

    ``owned_counts`` is only passed when the optional "owned cards only" restriction is on.
    Returns engine codes for main/extra decks when ``ok``.
    """
    errors: List[str] = []
    warnings: List[str] = []
    res_all, missing, unplayable = [], [], []
    main_codes: List[int] = []
    extra_codes: List[int] = []

    def resolve_part(ids: List[int], part: str, out: List[int]):
        for cid in ids:
            r = resolver.resolve(cid)
            d = r.to_dict()
            d["part"] = part
            res_all.append(d)
            if r.engine_code is None:
                missing.append(d)
                continue
            if not r.playable:
                unplayable.append(d)
                continue
            if r.method == "name":
                warnings.append(f"{r.name}: matched by English name ({cid} -> {r.engine_code})")
            out.append(r.engine_code)

    resolve_part(deck.main, "main", main_codes)
    resolve_part(deck.extra, "extra", extra_codes)
    side_codes: List[int] = []
    resolve_part(deck.side, "side", side_codes)

    if missing:
        errors.append(f"{len(missing)} card(s) are not in the duel database: "
                      + ", ".join(sorted({m['name'] or str(m['card_id']) for m in missing})[:10]))
    if unplayable:
        errors.append(f"{len(unplayable)} card(s) have no engine script yet: "
                      + ", ".join(sorted({u['name'] or str(u['card_id']) for u in unplayable})[:10]))

    if pool is not None:  # a historical format: only cards released in its region by its day
        late = []
        for cid in sorted(set(deck.main + deck.extra + deck.side)):
            allowed, why = pool(cid)
            if not allowed:
                late.append(f"{getattr(resolver.resolve(cid), 'name', None) or cid} ({why})")
        if late:
            errors.append(f"{len(late)} card(s) were not released in the {fmt.pool_region.upper()} by {fmt.pool_day}: "
                          + ", ".join(late[:10]))
    if fmt.forbidden_types:
        for code in set(main_codes + extra_codes + side_codes):
            c = index.get(code)
            if c and c.type & fmt.forbidden_types:
                errors.append(f"{c.name} is not allowed under this format's Master Rule")
    for code in main_codes:
        c = index.get(code)
        if c and c.is_extra:
            errors.append(f"{c.name} belongs in the Extra Deck")
    for code in extra_codes:
        c = index.get(code)
        if c and not c.is_extra:
            errors.append(f"{c.name} cannot be in the Extra Deck")

    if not fmt.main_min <= len(deck.main) <= fmt.main_max:
        errors.append(f"Main Deck must have {fmt.main_min}-{fmt.main_max} cards (has {len(deck.main)})")
    if len(deck.extra) > fmt.extra_max:
        errors.append(f"Extra Deck may have at most {fmt.extra_max} cards (has {len(deck.extra)})")
    if len(deck.side) > fmt.side_max:
        errors.append(f"Side Deck may have at most {fmt.side_max} cards (has {len(deck.side)})")

    copies = Counter()
    names = {}
    for code in main_codes + extra_codes + side_codes:
        c = index.get(code)
        base = c.base_code if c else code
        copies[base] += 1
        names[base] = c.name if c else str(code)
    for base, n in copies.items():
        limit = fmt.max_copies
        if banlist:
            limit = min(limit, banlist.get(base, limit))
        if n > limit:
            what = "Forbidden" if limit == 0 else f"limited to {limit}"
            errors.append(f"{names[base]}: {n} copies ({what})")

    ownership = None
    if owned_counts is not None:
        lacking = []
        need = Counter(deck.main + deck.extra + deck.side)
        for cid, n in need.items():
            have = owned_counts(cid)
            if have < n:
                lacking.append({"card_id": cid, "need": n, "have": have})
        ownership = {"lacking": lacking}
        if lacking:
            errors.append(f"{len(lacking)} card(s) are not owned in sufficient quantity in the selected collection")

    return DeckReport(not errors, errors, warnings, main_codes, extra_codes, res_all, missing, unplayable, ownership)


def owned_counter(collection, normalize: Optional[Callable[[int], int]] = None) -> Callable[[int], int]:
    """Copies owned per card (all printings/artworks of a card summed). Read-only.

    ``normalize`` maps a deck card id (which may be an alternate-artwork id) to the
    collection's base card id.
    """
    totals: Counter = Counter()
    for card in getattr(collection, "cards", []) or []:
        n = 0
        for variant in getattr(card, "variants", []) or []:
            for entry in getattr(variant, "entries", []) or []:
                n += int(getattr(entry, "quantity", 0) or 0)
        totals[int(card.card_id)] += n

    def count(card_id: int) -> int:
        cid = int(card_id)
        if normalize:
            try:
                cid = int(normalize(cid))
            except Exception:
                pass
        return totals.get(cid, 0)
    return count
