"""Historical engine formats: a region and a day (roadmap phase D, docs/HistoricalFormats.md).

A format key ``historical:<region>:<YYYY-MM-DD>`` (region ``eu`` or ``na`` for the TCG, ``ocg``) means:

- **Card pool.** Only cards released in that region on or before that day, by the edition index that the Deck
  Generator's historical pool uses (src/services/history); a card whose release there is unknown is not allowed.
- **Ban list.** The list of the region's family (TCG or OCG) in force on that day: the newest dated list on or
  before it among the ban lists the server has (downloaded ones, or the owner's own, Settings → Ban lists).
- **Rules.** The Master Rule of the time, derived from the data: the first Synchro, Xyz, Pendulum and Link cards
  released in the region mark MR1 to MR4 (as the history filter's eras do); from 1 April 2020 MR5.

What it is not, and the format says so: cards behave as they do today (current card texts and errata; only the
separate GOAT format has older scripts), and historical rulings are not reproduced. Without a ban list in force on
that day, or without the edition index, the format is offered as *incomplete* and names what is missing; it is never
called authentic.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

from src.services.duel.formats import MR1, MR2, MR3, MR4, MR5, TCG_SEGOC_NONPUBLIC, TYPE_LINK, TYPE_PENDULUM, TYPE_XYZ, DuelFormat

KEY = re.compile(r"^historical:(eu|na|ocg):(\d{4}-\d{2}-\d{2})$")
REGIONS = {"eu": ("European TCG", "TCG"), "na": ("North American TCG", "TCG"), "ocg": ("OCG", "OCG")}
MR5_FROM = "2020-04-01"
TYPE_SYNCHRO = 0x2000
FIRST_DAY = "1999-02-04"  # the first OCG products


def parse(key: str) -> Tuple[str, str]:
    found = KEY.match(key or "")
    if not found:
        raise ValueError(f"Not a historical format: {key!r} (historical:<eu|na|ocg>:<YYYY-MM-DD>)")
    region, day = found.groups()
    try:
        _dt.date.fromisoformat(day)
    except ValueError:
        raise ValueError(f"Not a day: {day}") from None
    if day < FIRST_DAY or day > _dt.date.today().isoformat():
        raise ValueError(f"The day must be between {FIRST_DAY} and today")
    return region, day


def _edition_index():
    try:
        from src.services.history.service import edition_service
        return edition_service.index()
    except Exception:
        return None


@lru_cache(maxsize=8)
def _firsts(region: str, bundle: str, edition_stamp: str) -> Dict[str, Optional[str]]:
    """The first verified release of a Synchro, Xyz, Pendulum and Link card in the region (from the data)."""
    from src.services.duel.engine_cards import card_index
    ix = _edition_index()
    found: Dict[str, Optional[str]] = {"synchro": None, "xyz": None, "pendulum": None, "link": None}
    if ix is None:
        return found
    for code, card in card_index(bundle).cards.items():
        kind = int(card.type or 0)
        names = [n for n, bit in (("synchro", TYPE_SYNCHRO), ("xyz", TYPE_XYZ), ("pendulum", TYPE_PENDULUM),
                                  ("link", TYPE_LINK)) if kind & bit]
        if not names or card.alias:
            continue
        day, confidence, _ = ix.card_release(code, region)
        if not day or confidence != "verified":
            continue
        for name in names:
            if found[name] is None or day < found[name]:
                found[name] = day
    return found


def rules(day: str, firsts: Dict[str, Optional[str]]) -> Tuple[int, int, str]:
    """(engine flags, forbidden card types, the rule's name) for a day, from the first releases of each mechanic."""
    released = lambda name: firsts.get(name) is not None and firsts[name] <= day  # noqa: E731
    if day >= MR5_FROM:
        return MR5 | TCG_SEGOC_NONPUBLIC, 0, "Master Rule 5"
    if released("link"):
        return MR4, 0, "Master Rule 4 (Link)"
    if released("pendulum"):
        return MR3, TYPE_LINK, "Master Rule 3 (Pendulum)"
    if released("xyz"):
        return MR2, TYPE_PENDULUM | TYPE_LINK, "Master Rule 2 (Xyz)"
    return MR1, TYPE_XYZ | TYPE_PENDULUM | TYPE_LINK, "Master Rule 1" + (" (Synchro)" if released("synchro") else "")


def build(key: str) -> DuelFormat:
    region, day = parse(key)
    from src.services.duel.decks import banlist_file
    from src.services.duel.engine_cards import current_bundle
    label_region, family = REGIONS[region]
    ix = _edition_index()
    bundle = current_bundle() or ""
    stamp = f"{len(ix.editions)}/{len(ix.cards)}" if ix is not None else ""  # cheap: a new index has other counts
    firsts = _firsts(region, bundle, stamp) if bundle else {}
    flags, forbidden, rule = rules(day, firsts)
    missing = []
    banlist = banlist_file(family, None, day)
    if banlist is None:
        article = "an" if family[0] in "AEIOU" else "a"
        missing.append(f"{article} {family} ban list in force on {day} (Settings → Ban lists: an own list named "
                       f"{family}-historical with the day it took effect)")
    if ix is None:
        missing.append("the edition index (Settings → Card history) for the card pool")
    since = os.path.basename(banlist)[-15:-5] if banlist else None
    note = (f"{rule}; cards released in the {label_region} by {day}; "
            + (f"{family} ban list of {since}; " if since else "")
            + "cards behave as they do today (current texts and errata), historical rulings are not reproduced.")
    if missing:
        note = "Incomplete, missing: " + "; ".join(missing) + ". " + note
    return DuelFormat(key, f"{label_region} on {day} (historical)", flags, family, status="incomplete" if missing else "experimental",
                      note=note, forbidden_types=forbidden, banlist_day=day, pool_region=region if ix is not None else None,
                      pool_day=day if ix is not None else None)


def pool_check(fmt: DuelFormat):
    """card id -> (allowed, reason) for a historical format's card pool, or None for any other format."""
    if not (fmt.pool_region and fmt.pool_day):
        return None
    ix = _edition_index()
    if ix is None:
        return None
    from src.services.history.filters import HistoryFilter, compile_filter
    rule = compile_filter(HistoryFilter(mode="before_date", region=fmt.pool_region, date_a=fmt.pool_day), ix)

    def check(card_id: int) -> Tuple[bool, str]:
        ok, reason, day = rule.card_status(int(card_id))
        return ok, (f"first released {day}" if day else reason)
    return check


def offer() -> Dict[str, Any]:
    """What the engine page needs to build a key."""
    return {"regions": [{"key": k, "label": v[0]} for k, v in REGIONS.items()], "first_day": FIRST_DAY,
            "pattern": "historical:<region>:<YYYY-MM-DD>"}
