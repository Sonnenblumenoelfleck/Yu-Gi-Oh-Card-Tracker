"""Historical card pool filters (shared by the Deck Advisor and the Deck Generator).

Two eligibility interpretations, never mixed:

* ``logical`` (default): a *card* is eligible when it had a release in the selected region
  that satisfies the filter. Any physical copy of an eligible card may be used, including
  modern reprints.
* ``strict``: only physical copies whose *printing* satisfies the filter may be used.

All cut-offs are inclusive. An "up to edition X" filter uses X's release date in the selected
region as the cut-off, so every product released on that same day is included as well
(products released the same day cannot be ordered reliably).

Cards whose release date in the region is unknown are excluded and reported; dates inferred
from the North American release are allowed by default (``allow_inferred``) and reported.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .editions import REGION_LABELS, EditionIndex

MODES = {
    "all": "All editions",
    "upto": "Released up to and including an edition",
    "from": "Released starting from an edition",
    "between": "Released between two editions",
    "before_date": "Released on or before a date",
    "date_range": "Released within a date range",
    "only": "Only selected editions",
    "exclude": "Exclude selected editions",
    "era": "Card release era",
}

# Era presets describe card *availability periods*, not tournament formats. Boundaries are
# the European TCG dates of the first products of each series' new mechanic where one exists
# (computed from the edition index: first Synchro, Xyz, Pendulum and Link releases); the
# Duel Monsters / GX boundary and the VRAINS end have no mechanic marker and use fixed dates.
ERA_FIXED = {
    "dm_end": "2005-07-31",        # Duel Monsters era ends before the GX-branded products
    "vrains_end": "2020-03-31",    # VRAINS era ends before the SEVENS-era products
}
ERA_LABELS = {
    "dm": "Original Duel Monsters era", "gx": "GX era", "5ds": "5D's era", "zexal": "ZEXAL era",
    "arcv": "ARC-V era", "vrains": "VRAINS era", "modern": "Modern card pool", "custom": "Custom period",
}


@dataclass
class HistoryFilter:
    mode: str = "all"
    region: str = "eu"
    eligibility: str = "logical"          # logical | strict
    edition_a: Optional[str] = None
    edition_b: Optional[str] = None
    date_a: Optional[str] = None
    date_b: Optional[str] = None
    editions: List[str] = field(default_factory=list)          # for "only"
    exclude_editions: List[str] = field(default_factory=list)  # applied in every mode
    era: Optional[str] = None
    era_only: bool = False                # era: only cards first released within the era
    allow_inferred: bool = True
    allow_unknown: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "HistoryFilter":
        d = dict(d or {})
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)

    @property
    def active(self) -> bool:
        return self.mode != "all" or bool(self.exclude_editions)

    def key(self) -> str:
        import json
        return json.dumps(self.as_dict(), sort_keys=True)


def era_ranges(ix: EditionIndex, region: str, card_kind: Optional[Dict[int, int]] = None) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    """Era date ranges for a region. Mechanic boundaries are derived from the data when the caller
    passes ``card_kind`` (card id -> kind bits); otherwise documented fallback dates are used."""
    from src.services.advisor import vocab as V
    firsts = {"synchro": "2008-08-01", "xyz": "2011-07-01", "pendulum": "2014-07-01", "link": "2017-07-01"}
    if card_kind:
        found: Dict[str, str] = {}
        for cid, kind in card_kind.items():
            d, conf, _ = ix.card_release(cid, region)
            if not d or conf != "verified":
                continue
            for name, bit in (("synchro", V.SYNCHRO), ("xyz", V.XYZ), ("pendulum", V.PENDULUM), ("link", V.LINK)):
                if kind & bit and (name not in found or d < found[name]):
                    found[name] = d
        firsts.update(found)

    def before(d: str) -> str:
        import datetime as _dt
        return (_dt.date.fromisoformat(d) - _dt.timedelta(days=1)).isoformat()

    return {
        "dm": (None, ERA_FIXED["dm_end"]),
        "gx": ("2005-08-01", before(firsts["synchro"])),
        "5ds": (firsts["synchro"], before(firsts["xyz"])),
        "zexal": (firsts["xyz"], before(firsts["pendulum"])),
        "arcv": (firsts["pendulum"], before(firsts["link"])),
        "vrains": (firsts["link"], ERA_FIXED["vrains_end"]),
        "modern": (None, None),
    }


@dataclass
class CardPoolRule:
    """Compiled filter: answers eligibility questions and keeps a transparent report."""
    spec: HistoryFilter
    lo: Optional[str]
    hi: Optional[str]
    only_editions: Optional[Set[int]]
    excluded_editions: Set[int]
    description: str
    errors: List[str] = field(default_factory=list)
    index: Optional[EditionIndex] = None

    def _date_ok(self, d: Optional[str]) -> bool:
        if d is None:
            return False
        if self.lo and d < self.lo:
            return False
        if self.hi and d > self.hi:
            return False
        return True

    def card_status(self, card_id: int) -> Tuple[bool, str, Optional[str]]:
        """(eligible, reason, release date) for a logical card."""
        if not self.spec.active:
            return True, "all", None
        ix = self.index
        if ix is None:
            return False, "no_edition_index", None
        region = self.spec.region
        if self.only_editions is not None or self.excluded_editions:
            dates = []
            for p in ix.card_printings(card_id, region):
                e = p["edition"]
                if e in self.excluded_editions:
                    continue
                if self.only_editions is not None and e not in self.only_editions:
                    continue
                conf = ix.editions[e]["conf"].get(region, "unknown")
                if conf == "inferred" and not self.spec.allow_inferred:
                    continue
                dates.append(ix.editions[e]["dates"].get(region))
            known = sorted(d for d in dates if d)
            if not known:
                return (self.spec.allow_unknown and bool(dates)), "unknown_date" if dates else "not_in_editions", None
            if self.spec.mode in ("only", "exclude", "all"):
                return True, "edition", known[0]
            ok = self._date_ok(known[0])
            return ok, "date" if ok else "outside_period", known[0]
        d, conf, _e = ix.card_release(card_id, region)
        if conf == "not_released":
            return False, "not_released_in_region", None
        if d is None:
            return self.spec.allow_unknown, "unknown_date", None
        if conf == "inferred" and not self.spec.allow_inferred:
            return False, "inferred_date_not_allowed", d
        ok = self._date_ok(d)
        return ok, ("inferred_date" if conf == "inferred" else "date") if ok else "outside_period", d

    def printing_ok(self, card_id: int, set_code: str, language: str) -> Tuple[bool, str, Optional[str]]:
        """Strict mode: is this physical printing inside the period / editions?"""
        if not self.spec.active:
            return True, "all", None
        ix = self.index
        if ix is None:
            return False, "no_edition_index", None
        d, conf = ix.printing_date(card_id, set_code, language, self.spec.region)
        if d is None:
            return self.spec.allow_unknown, "unknown_printing", None
        if self.only_editions is not None or self.excluded_editions:
            eds = {p["edition"] for p in ix.card_printings(card_id, self.spec.region)
                   if p["prefix"] and set_code.upper().startswith(p["prefix"])}
            if eds and eds <= self.excluded_editions:
                return False, "excluded_edition", d
            if self.only_editions is not None and not (eds & self.only_editions):
                return False, "not_in_editions", d
            if self.spec.mode in ("only", "exclude"):
                return True, conf, d
        ok = self._date_ok(d)
        return ok, conf if ok else "outside_period", d

    def eligible_cards(self, card_ids: Iterable[int]) -> Tuple[Set[int], Dict[str, int]]:
        ok: Set[int] = set()
        reasons: Dict[str, int] = {}
        for cid in card_ids:
            e, why, _ = self.card_status(cid)
            reasons[why] = reasons.get(why, 0) + 1
            if e:
                ok.add(int(cid))
        return ok, reasons


def compile_filter(spec: HistoryFilter, ix: Optional[EditionIndex],
                   card_kind: Optional[Dict[int, int]] = None) -> CardPoolRule:
    region = spec.region if spec.region in REGION_LABELS else "eu"
    spec.region = region
    errors: List[str] = []
    lo = hi = None
    only = None
    excluded: Set[int] = set()

    def ed_date(ref: Optional[str], what: str) -> Optional[str]:
        if not ref:
            errors.append(f"No {what} edition selected.")
            return None
        if ix is None:
            errors.append("The edition index is not available.")
            return None
        e = ix.edition(ref)
        if e is None:
            errors.append(f"Unknown edition {ref!r}.")
            return None
        d = e["dates"].get(region)
        if not d:
            errors.append(f"{e['name']} has no known {REGION_LABELS[region]} release date.")
        elif e["conf"].get(region) == "inferred" and not spec.allow_inferred:
            errors.append(f"{e['name']}: only an inferred {REGION_LABELS[region]} date is known.")
        return d

    def ids(refs: Iterable[str]) -> Set[int]:
        out = set()
        for r in refs or []:
            if ix is None:
                continue
            e = ix.edition(r)
            if e is None:
                errors.append(f"Unknown edition {r!r}.")
            else:
                out.add(ix.by_id[e["id"]])
        return out

    m = spec.mode
    if m == "upto":
        hi = ed_date(spec.edition_a, "cut-off")
    elif m == "from":
        lo = ed_date(spec.edition_a, "start")
    elif m == "between":
        lo, hi = ed_date(spec.edition_a, "start"), ed_date(spec.edition_b, "end")
        if lo and hi and lo > hi:
            lo, hi = hi, lo
    elif m == "before_date":
        hi = spec.date_b or spec.date_a
        if not hi:
            errors.append("No date selected.")
    elif m == "date_range":
        lo, hi = spec.date_a, spec.date_b
        if not (lo or hi):
            errors.append("No date range selected.")
    elif m == "only":
        only = ids(spec.editions)
        if not only:
            errors.append("No editions selected.")
    elif m == "era":
        if ix is None:
            errors.append("The edition index is not available.")
        else:
            rng = era_ranges(ix, region, card_kind).get(spec.era or "")
            if rng is None:
                if spec.era == "custom":
                    lo, hi = spec.date_a, spec.date_b
                else:
                    errors.append(f"Unknown era {spec.era!r}.")
            else:
                hi = spec.date_b or rng[1]
                lo = (spec.date_a or rng[0]) if spec.era_only else spec.date_a
    excluded = ids(spec.exclude_editions)
    desc = describe(spec, lo, hi, ix)
    if m != "all" and ix is None and "The edition index is not available." not in errors:
        errors.append("The edition index is not available.")
    return CardPoolRule(spec, lo, hi, only, excluded, desc, errors, ix)


def describe(spec: HistoryFilter, lo: Optional[str], hi: Optional[str], ix: Optional[EditionIndex]) -> str:
    region = REGION_LABELS.get(spec.region, spec.region)
    mode = spec.mode
    if mode == "all" and not spec.exclude_editions:
        return "All editions"
    parts = []
    if lo and hi:
        parts.append(f"released {lo} – {hi}")
    elif hi:
        parts.append(f"released on or before {hi}")
    elif lo:
        parts.append(f"released on or after {lo}")
    if mode == "upto" and spec.edition_a and ix is not None and ix.edition(spec.edition_a):
        parts[-1:] = [f"released up to {ix.edition(spec.edition_a)['name']} ({hi}, inclusive)"]
    if mode == "only":
        parts.append(f"only {len(spec.editions)} selected edition(s)")
    if spec.exclude_editions:
        parts.append(f"excluding {len(spec.exclude_editions)} edition(s)")
    if mode == "era" and spec.era:
        parts.insert(0, ERA_LABELS.get(spec.era, spec.era))
    mode_label = "strict physical printings" if spec.eligibility == "strict" else "original card availability"
    return f"{'; '.join(parts)} · {region} · {mode_label}"
