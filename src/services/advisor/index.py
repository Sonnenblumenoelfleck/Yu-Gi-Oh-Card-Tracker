"""Precomputed card relationship index for the Deck Advisor.

The index is built once from the English card database (and, when installed, the
duel resources' static card facts) by :mod:`src.services.advisor.builder` in a
separate process, stored as versioned gzip JSON under ``data/advisor/`` and loaded
into compact numpy arrays:

* per card: kind bits, attribute, race, level/rank, Link rating, ATK/DEF, flags;
* archetype membership lists (engine setcodes when available, names otherwise);
* interned *predicates* ("1 Level 4 or lower FIRE monster") with their global match
  count, used to weight how specific a relationship is;
* an action table (card, action, part, predicate, location) describing what each
  card's text does and what it reacts to;
* Summoning material requirements and Special Summon restrictions;
* explicit mentions (card text names and CardScripts ``listed_names``).

Predicate matching is vectorised: matching one predicate against all ~14k cards takes
tens of microseconds, against a 60-card deck a few microseconds.
"""
from __future__ import annotations

import gzip
import json
import math
import os
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from . import vocab as V

INDEX_FORMAT = "openyugi-advisor-index"
INDEX_VERSION = 5           # bump when the parser or the file layout changes
SRC_TEXT = 1
SRC_SCRIPT = 2


def default_dir() -> str:
    return os.environ.get("OPENYUGI_ADVISOR_DIR") or os.path.join(os.getcwd(), "data", "advisor")


def index_path(directory: Optional[str] = None) -> str:
    return os.path.join(directory or default_dir(), "index.json.gz")


def _pred_from_json(p: Any) -> tuple:
    if p[0] == "self":
        return ("self",)
    if p[0] == "any":
        return ("any",) + tuple(_pred_from_json(x) for x in p[1:])
    (_, names, arch, mentions, attrs, races, kinds, req, excl, lo, hi, exc, whose, al, ah, dl, dh) = p
    return ("p", tuple(names), tuple(arch), tuple(mentions), attrs, races, kinds, req, excl, lo, hi, tuple(exc),
            whose, al, ah, dl, dh)


class _LRU(OrderedDict):
    def __init__(self, size: int):
        super().__init__()
        self.size = size

    def get_or(self, key, fn):
        if key in self:
            self.move_to_end(key)
            return self[key]
        val = fn()
        self[key] = val
        if len(self) > self.size:
            self.popitem(last=False)
        return val


class AdvisorIndex:
    """Read-only, memory-compact view of an index file."""

    def __init__(self, data: Dict[str, Any]):
        self.meta: Dict[str, Any] = data["meta"]
        c = data["cards"]
        self.ids = np.asarray(c["id"], dtype=np.int64)
        self.reprints = np.asarray(c["reprints"], dtype=np.uint16)
        self.n = int(self.ids.size)
        self.names: List[str] = c["name"]
        self.kind = np.asarray(c["kind"], dtype=np.uint32)
        self.attr = np.asarray(c["attr"], dtype=np.uint8)
        self.race = np.asarray(c["race"], dtype=np.uint32)
        self.level = np.asarray(c["level"], dtype=np.int8)
        self.link = np.asarray(c["link"], dtype=np.int8)
        self.atk = np.asarray(c["atk"], dtype=np.int32)
        self.deff = np.asarray(c["def"], dtype=np.int32)
        self.flags = np.asarray(c["flags"], dtype=np.uint32)
        self.id_to_idx: Dict[int, int] = {int(i): k for k, i in enumerate(self.ids.tolist())}
        # cards sharing a name (alternate passwords stored as separate entries) are one card for deck rules
        self.canonical = np.arange(self.n, dtype=np.int32)
        by_name: Dict[str, int] = {}
        for k in sorted(range(self.n), key=lambda k: (-int(self.reprints[k]), int(self.ids[k]))):
            first = by_name.setdefault(self.names[k], k)
            if first != k:
                self.canonical[k] = first
                self.id_to_idx[int(self.ids[k])] = first
        for alt, base in (data.get("alt_ids") or {}).items():
            if int(base) in self.id_to_idx:
                self.id_to_idx.setdefault(int(alt), self.id_to_idx[int(base)])
        # archetypes
        self.arch_names: List[str] = data["arch"]["names"]
        self.arch_index: Dict[str, int] = {a: i for i, a in enumerate(self.arch_names)}
        self.arch_members: List[np.ndarray] = [np.asarray(m, dtype=np.int32) for m in data["arch"]["members"]]
        card_arch: List[List[int]] = [[] for _ in range(self.n)]
        for ai, members in enumerate(self.arch_members):
            for idx in members.tolist():
                card_arch[idx].append(ai)
        self.card_arch: List[Tuple[int, ...]] = [tuple(x) for x in card_arch]
        # predicates
        self.preds: List[tuple] = [_pred_from_json(p) for p in data["preds"]["list"]]
        self.pred_count = np.asarray(data["preds"]["count"], dtype=np.int32)
        self.pred_id: Dict[tuple, int] = {p: i for i, p in enumerate(self.preds)}
        # actions
        a = data["actions"]
        self.a_card = np.asarray(a["card"], dtype=np.int32)
        self.a_code = np.asarray(a["code"], dtype=np.uint8)
        self.a_part = np.asarray(a["part"], dtype=np.uint8)
        self.a_pred = np.asarray(a["pred"], dtype=np.int32)
        self.a_loc = np.asarray(a["loc"], dtype=np.uint8)
        self.a_opp = np.asarray(a["opp"], dtype=bool)
        self.card_actions = self._csr(self.a_card)
        # materials / restrictions
        m = data["materials"]
        self.m_card = np.asarray(m["card"], dtype=np.int32)
        self.m_pred = np.asarray(m["pred"], dtype=np.int32)
        self.m_min = np.asarray(m["min"], dtype=np.int16)
        self.m_max = np.asarray(m["max"], dtype=np.int16)
        self.card_materials = self._csr(self.m_card)
        r = data["restrictions"]
        self.r_card = np.asarray(r["card"], dtype=np.int32)
        self.r_scope = np.asarray(r["scope"], dtype=np.uint8)
        self.r_pred = np.asarray(r["pred"], dtype=np.int32)
        self.r_temporal = np.asarray(r["temporal"], dtype=np.uint8)
        self.card_restrictions = self._csr(self.r_card)
        # mentions (text + script); value = (ids, source bits)
        self.mentions: Dict[int, List[Tuple[int, int]]] = {
            int(k): [(int(x), int(s)) for x, s in v] for k, v in data["mentions"].items()}
        self.mentioned_by: Dict[int, List[int]] = {}
        for src_idx, targets in self.mentions.items():
            for target_id, _ in targets:
                self.mentioned_by.setdefault(target_id, []).append(src_idx)
        self.series_refs: Dict[int, List[int]] = {int(k): v for k, v in (data.get("series_refs") or {}).items()}
        self.arch_refs: Dict[int, List[int]] = {int(k): v for k, v in (data.get("arch_refs") or {}).items()}
        self.arch_referenced_by: Dict[int, List[int]] = {}
        for src_idx, archs in list(self.arch_refs.items()) + list(self.series_refs.items()):
            for ai in archs:
                lst = self.arch_referenced_by.setdefault(ai, [])
                if src_idx not in lst:
                    lst.append(src_idx)
        # pred -> action rows (for reverse lookups by archetype / name)
        self.pred_actions = self._csr(self.a_pred, size=len(self.preds))
        self._mask_cache = _LRU(384)
        self.is_monster = (self.kind & V.MONSTER) != 0
        self.is_extra = (self.kind & V.EXTRA) != 0
        self.monster_count = int(self.is_monster.sum())

    # ------------------------------------------------------------------ helpers
    def _csr(self, owner: np.ndarray, size: Optional[int] = None) -> List[np.ndarray]:
        size = self.n if size is None else size
        order = np.argsort(owner, kind="stable")
        counts = np.bincount(owner, minlength=size) if owner.size else np.zeros(size, dtype=np.int64)
        bounds = np.concatenate([[0], np.cumsum(counts)])
        return [order[bounds[i]:bounds[i + 1]] for i in range(size)]

    @classmethod
    def load(cls, path: Optional[str] = None) -> "AdvisorIndex":
        with gzip.open(path or index_path(), "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("meta", {}).get("format") != INDEX_FORMAT or data["meta"].get("version") != INDEX_VERSION:
            raise ValueError("incompatible advisor index; rebuild required")
        return cls(data)

    def idx(self, card_id: int) -> Optional[int]:
        """Index of the canonical entry for a card id (alternate passwords resolve to their card)."""
        return self.id_to_idx.get(int(card_id))

    def is_canonical(self, idx: int) -> bool:
        return int(self.canonical[idx]) == idx

    def name(self, idx: int) -> str:
        return self.names[idx]

    def archetypes_of(self, idx: int) -> List[str]:
        return [self.arch_names[a] for a in self.card_arch[idx]]

    # ------------------------------------------------------------------ predicates
    def specificity(self, pred_id: int) -> float:
        """1.0 for a predicate that matches one card, ~0 for one that matches every card."""
        cnt = max(1, int(self.pred_count[pred_id]))
        return max(0.0, min(1.0, math.log(self.n / cnt) / math.log(self.n)))

    def _sel(self, names: Sequence[int], arch: Sequence[str], mentions: Sequence[int]) -> np.ndarray:
        sel = np.zeros(self.n, dtype=bool)
        for cid in names:
            i = self.id_to_idx.get(int(cid))
            if i is not None:
                sel[i] = True
        for a in arch:
            ai = self.arch_index.get(a)
            if ai is not None:
                sel[self.arch_members[ai]] = True
        for cid in mentions:
            for i in self.mentioned_by.get(int(cid), ()):
                sel[i] = True
        return sel

    def mask(self, pred: tuple) -> np.ndarray:
        """Boolean mask over all cards (cached)."""
        return self._mask_cache.get_or(pred, lambda: self._mask(pred, None))

    def match_idx(self, pred: tuple, idx: np.ndarray) -> np.ndarray:
        """Boolean array: which of the cards ``idx`` match ``pred`` (no caching, for deck-sized sets)."""
        if idx.size == 0:
            return np.zeros(0, dtype=bool)
        return self._mask(pred, idx)

    def _mask(self, pred: tuple, idx: Optional[np.ndarray]) -> np.ndarray:
        size = self.n if idx is None else int(idx.size)
        if pred[0] == "self":
            return np.zeros(size, dtype=bool)
        if pred[0] == "any":
            out = np.zeros(size, dtype=bool)
            for p in pred[1:]:
                out |= self._mask(p, idx)
            return out
        (_, names, arch, mentions, attrs, races, kinds, req, excl, lo, hi, exc, _whose, al, ah, dl, dh) = pred

        def col(arr: np.ndarray) -> np.ndarray:
            return arr if idx is None else arr[idx]

        m = np.ones(size, dtype=bool)
        if names == (-1,):
            return np.zeros(size, dtype=bool)
        if names or arch or mentions:
            if idx is None:
                m &= self._sel(names, arch, mentions)
            else:
                ids = self.ids[idx]
                sel = np.isin(ids, np.asarray(names, dtype=np.int64)) if names else np.zeros(size, dtype=bool)
                if arch:
                    want = {self.arch_index[a] for a in arch if a in self.arch_index}
                    sel |= np.fromiter((bool(want.intersection(self.card_arch[i])) for i in idx.tolist()),
                                       dtype=bool, count=size)
                if mentions:
                    ment = set()
                    for cid in mentions:
                        ment.update(self.mentioned_by.get(int(cid), ()))
                    sel |= np.fromiter((i in ment for i in idx.tolist()), dtype=bool, count=size)
                m &= sel
        if attrs:
            m &= (col(self.attr) & attrs) != 0
        if races:
            m &= (col(self.race) & races) != 0
        k = col(self.kind)
        if kinds:
            m &= (k & kinds) != 0
        if req:
            m &= (k & req) == req
        if excl:
            m &= (k & excl) == 0
        if lo:
            lv = col(self.level)
            m &= (lv >= lo) & (lv <= hi) & ((k & V.LINK) == 0)
        if al != -1:
            m &= col(self.atk) >= al
        if ah != -1:
            m &= (col(self.atk) <= ah) & (col(self.atk) >= 0)
        if dl != -1:
            m &= col(self.deff) >= dl
        if dh != -1:
            m &= (col(self.deff) <= dh) & (col(self.deff) >= 0) & ((k & V.LINK) == 0)
        if exc:
            ex_idx = [self.id_to_idx[c] for c in exc if c in self.id_to_idx]
            if ex_idx:
                if idx is None:
                    m[ex_idx] = False
                else:
                    m &= ~np.isin(idx, np.asarray(ex_idx))
        return m

    def stats(self) -> Dict[str, Any]:
        codes, counts = np.unique(self.a_code, return_counts=True)
        return {
            "cards": self.n,
            "archetypes": sum(1 for m in self.arch_members if m.size),
            "predicates": len(self.preds),
            "actions": int(self.a_code.size),
            "actions_by_type": {V.ACTION_NAMES.get(int(c), str(c)): int(n) for c, n in zip(codes, counts, strict=True)},
            "materials": int(self.m_card.size),
            "restrictions": int(self.r_card.size),
            "explicit_mentions": sum(len(v) for v in self.mentions.values()),
            "script_mentions": sum(1 for v in self.mentions.values() for _, s in v if s & SRC_SCRIPT),
        }


def iter_set_bits(mask: np.ndarray) -> Iterable[int]:
    return np.flatnonzero(mask).tolist()
