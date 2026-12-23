"""Collection availability index: owned logical cards and physical printings, kept current.

* Per collection file it stores (size, mtime_ns) and a SHA-1 of the content. A refresh
  re-reads only files whose stat changed *and* whose content hash differs, so adding another
  copy of a card costs one collection parse, never a card-database analysis.
* A persistent ``collection_revision`` increases whenever the owned inventory changes; it
  survives restarts (``data/advisor/sync_state.json``) and is part of every ownership-
  dependent cache key.
* Printing records (set code, rarity, language, storage, quantity) support strict historical
  printing mode and storage filters. Alternate artworks keep their logical card identity via
  the caller's ``canon`` function.
* Collections are separate physical inventories: quantities from different collection files
  are added; selecting the same file twice never counts it twice.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

COLLECTION_EXT = (".json", ".yaml", ".yml")


@dataclass
class Printing:
    card_id: int
    set_code: str
    rarity: str
    language: str
    storage: Optional[str]
    quantity: int
    collection: str


@dataclass
class CollectionData:
    filename: str
    name: str
    sig: Tuple[int, int]
    sha: str
    cards: Dict[int, int] = field(default_factory=dict)
    printings: List[Printing] = field(default_factory=list)
    loaded_at: float = 0.0


def _parse(path: str) -> Dict[str, Any]:
    if path.endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    import yaml
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _digest(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class InventoryIndex:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.collections: Dict[str, CollectionData] = {}
        self.revision = 0
        self.lock = threading.RLock()
        self.last_refresh: Optional[float] = None
        self.last_duration_ms: Optional[float] = None

    @property
    def directory(self) -> str:
        return os.path.join(self.data_dir, "collections")

    def files(self) -> List[str]:
        try:
            return sorted(f for f in os.listdir(self.directory) if f.endswith(COLLECTION_EXT))
        except OSError:
            return []

    def stat_changes(self) -> Tuple[List[str], List[str]]:
        """Cheap check: (files whose stat differs or are new, files that disappeared)."""
        changed, present = [], set()
        for f in self.files():
            present.add(f)
            try:
                st = os.stat(os.path.join(self.directory, f))
            except OSError:
                continue
            cur = self.collections.get(f)
            if cur is None or cur.sig != (st.st_size, st.st_mtime_ns):
                changed.append(f)
        gone = [f for f in self.collections if f not in present]
        return changed, gone

    def refresh(self, force: bool = False, known: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Re-read changed collections. ``known`` = persisted {file: sha} from the last run."""
        t0 = time.perf_counter()
        with self.lock:
            changed, gone = self.stat_changes() if not force else (self.files(), [])
            updated, unchanged = [], []
            for f in changed:
                path = os.path.join(self.directory, f)
                try:
                    st = os.stat(path)
                    sha = _digest(path)
                except OSError:
                    continue
                prev = self.collections.get(f)
                prev_sha = prev.sha if prev else (known or {}).get(f)
                if prev is not None and prev.sha == sha:
                    prev.sig = (st.st_size, st.st_mtime_ns)
                    unchanged.append(f)
                    continue
                try:
                    data = _parse(path)
                except Exception as exc:  # keep the last valid state of this collection
                    updated.append({"file": f, "error": str(exc)})
                    continue
                cd = CollectionData(f, data.get("name") or f.rsplit(".", 1)[0], (st.st_size, st.st_mtime_ns), sha,
                                    loaded_at=time.time())
                for card in data.get("cards") or []:
                    cid = int(card.get("card_id") or 0)
                    for v in card.get("variants") or []:
                        for e in v.get("entries") or []:
                            q = int(e.get("quantity") or 0)
                            if q <= 0:
                                continue
                            cd.cards[cid] = cd.cards.get(cid, 0) + q
                            cd.printings.append(Printing(cid, str(v.get("set_code") or ""), str(v.get("rarity") or ""),
                                                         str(e.get("language") or "EN"), e.get("storage_location"),
                                                         q, f))
                self.collections[f] = cd
                if prev_sha != sha:
                    updated.append({"file": f, "cards": len(cd.cards)})
            for f in gone:
                self.collections.pop(f, None)
            if any("error" not in u for u in updated) or gone:
                self.revision += 1
            self.last_refresh = time.time()
            self.last_duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {"updated": updated, "removed": gone, "unchanged": unchanged, "revision": self.revision,
                    "ms": self.last_duration_ms}

    def shas(self) -> Dict[str, str]:
        with self.lock:
            return {f: c.sha for f, c in self.collections.items()}

    # ------------------------------------------------------------------ queries
    def selected(self, names: Optional[Sequence[str]]) -> List[CollectionData]:
        with self.lock:
            if not names:
                return list(self.collections.values())
            want = []
            for n in dict.fromkeys(names):     # the same file never counts twice
                f = n if n in self.collections else (n + ".json" if n + ".json" in self.collections else None)
                if f:
                    want.append(self.collections[f])
            return want

    def owned(self, names: Optional[Sequence[str]] = None, canon: Optional[Callable[[int], int]] = None,
              storage: Optional[str] = None,
              printing_ok: Optional[Callable[[Printing], bool]] = None) -> Dict[int, int]:
        """Owned copies per logical card, optionally restricted to a storage and/or eligible printings."""
        out: Dict[int, int] = {}
        for c in self.selected(names):
            if storage is None and printing_ok is None:
                items: Iterable[Tuple[int, int]] = c.cards.items()
            else:
                items = ((p.card_id, p.quantity) for p in c.printings
                         if (storage is None or (p.storage or None) == (None if storage == "__UNASSIGNED__" else storage))
                         and (printing_ok is None or printing_ok(p)))
            for cid, q in items:
                k = canon(cid) if canon else cid
                if k is None:
                    continue
                out[k] = out.get(k, 0) + q
        return out

    def printings(self, names: Optional[Sequence[str]] = None) -> List[Printing]:
        out: List[Printing] = []
        for c in self.selected(names):
            out.extend(c.printings)
        return out

    def summary(self) -> Dict[str, Any]:
        with self.lock:
            return {"revision": self.revision, "collections": {f: {"name": c.name, "cards": len(c.cards),
                                                                  "copies": sum(c.cards.values())}
                                                              for f, c in self.collections.items()},
                    "last_refresh": self.last_refresh, "last_duration_ms": self.last_duration_ms}


def reserved_cards(deck_files: Iterable[str], parse_ydk: Callable[[str], Any],
                   canon: Optional[Callable[[int], int]] = None) -> Dict[int, int]:
    """Copies used by existing decks (to reserve them for simultaneous building)."""
    out: Dict[int, int] = {}
    for path in deck_files:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                d = parse_ydk(fh.read())
        except OSError:
            continue
        for cid in list(d.main) + list(d.extra) + list(d.side):
            k = canon(cid) if canon else cid
            if k is not None:
                out[k] = out.get(k, 0) + 1
    return out


def subtract(owned: Dict[int, int], used: Dict[int, int]) -> Dict[int, int]:
    return {k: v - used.get(k, 0) for k, v in owned.items() if v - used.get(k, 0) > 0}


def multiset(cards: Iterable[int]) -> Dict[int, int]:
    out: Dict[int, int] = {}
    for c in cards:
        out[int(c)] = out.get(int(c), 0) + 1
    return out


def unique_ids(values: Iterable[int]) -> Set[int]:
    return {int(v) for v in values}
