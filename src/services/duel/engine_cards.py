"""Read-only view of the duel engine's card pool (bundle data files only).

The application reads the installed bundle's manifest, card databases (SQLite)
and script file listing as data. It never imports or loads engine code.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

TYPE_MONSTER = 0x1
TYPE_SPELL = 0x2
TYPE_TRAP = 0x4
TYPE_NORMAL = 0x10
TYPE_TOKEN = 0x4000
TYPE_PENDULUM = 0x1000000
TYPE_SKILL = 0x8000000
TYPES_EXTRA = 0x40 | 0x2000 | 0x800000 | 0x4000000  # Fusion, Synchro, Xyz, Link
OT_RUSH = 0x200


@dataclass(frozen=True)
class EngineCard:
    code: int
    alias: int
    type: int
    name: str
    ot: int
    level: int
    atk: int
    defense: int
    race: int
    attribute: int
    desc: str

    @property
    def is_extra(self) -> bool:
        return bool(self.type & TYPES_EXTRA) and bool(self.type & TYPE_MONSTER)

    @property
    def base_code(self) -> int:
        """Code shared by all artworks of the same card (alternate arts carry an alias)."""
        if self.alias and abs(self.alias - self.code) < 10:
            return self.alias
        return self.code

    @property
    def needs_script(self) -> bool:
        if self.type & TYPE_TOKEN:
            return False
        return not (self.type & TYPE_MONSTER and self.type & TYPE_NORMAL and not self.type & TYPE_PENDULUM)


def default_duel_root() -> str:
    return os.environ.get("OPENYUGI_DUEL_DIR") or os.path.join(os.getcwd(), "data", "duel")


def read_state(root: Optional[str] = None) -> Dict:
    root = root or default_duel_root()
    try:
        with open(os.path.join(root, "state.json")) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def current_bundle(root: Optional[str] = None) -> Optional[str]:
    root = root or default_duel_root()
    bid = read_state(root).get("current")
    if not bid or "/" in bid or bid.startswith("."):
        return None
    path = os.path.join(root, "bundles", bid)
    return path if os.path.isfile(os.path.join(path, "manifest.json")) else None


def read_manifest(bundle_dir: Optional[str]) -> Dict:
    if not bundle_dir:
        return {}
    try:
        with open(os.path.join(bundle_dir, "manifest.json")) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


class EngineCardIndex:
    """Card data of one bundle, loaded once (about 15k rows)."""

    def __init__(self, bundle_dir: str, script_set: str = "official"):
        self.bundle_dir = bundle_dir
        self.cards: Dict[int, EngineCard] = {}
        self.by_name: Dict[str, List[int]] = {}
        cdb_dir = os.path.join(bundle_dir, "cdb")
        names = sorted(n for n in os.listdir(cdb_dir) if n.endswith(".cdb")) if os.path.isdir(cdb_dir) else []
        names.sort(key=lambda n: (n != "cards.cdb", n))
        if script_set != "goat":
            names = [n for n in names if not n.startswith("goat-")]
        for name in names:
            conn = sqlite3.connect(f"file:{os.path.join(cdb_dir, name)}?mode=ro", uri=True)
            try:
                for row in conn.execute("select d.id, d.alias, d.type, t.name, d.ot, d.level, d.atk, d.def, d.race, "
                                        "d.attribute, t.desc from datas d join texts t on t.id = d.id"):
                    code, alias, ctype, cname, ot, level, atk, deff, race, attr, desc = row
                    self.cards[int(code)] = EngineCard(int(code), int(alias or 0), int(ctype or 0), cname or "",
                                                       int(ot or 0), int(level or 0) & 0xFF, int(atk or 0),
                                                       int(deff or 0), int(race or 0), int(attr or 0), desc or "")
            finally:
                conn.close()
        for code, c in self.cards.items():
            self.by_name.setdefault(c.name.casefold(), []).append(code)
        self.scripts: Set[str] = set()
        sdirs = {"official": ["", "official"], "goat": ["goat", "", "official"]}.get(script_set, ["", "official"])
        for d in sdirs:
            path = os.path.join(bundle_dir, "scripts", d) if d else os.path.join(bundle_dir, "scripts")
            if os.path.isdir(path):
                self.scripts.update(n for n in os.listdir(path) if n.endswith(".lua"))

    def get(self, code: int) -> Optional[EngineCard]:
        return self.cards.get(int(code))

    def playable(self, code: int) -> bool:
        c = self.get(code)
        if c is None or c.type & TYPE_SKILL or c.ot & OT_RUSH:
            return False
        return not c.needs_script or f"c{c.base_code}.lua" in self.scripts

    def stats(self) -> Dict[str, int]:
        total = playable = 0
        for code, c in self.cards.items():
            if c.type & TYPE_SKILL or c.ot & OT_RUSH:
                continue
            total += 1
            playable += 1 if self.playable(code) else 0
        return {"cards": total, "playable": playable, "missing_scripts": total - playable}


_INDEX_CACHE: Dict[tuple, EngineCardIndex] = {}
_INDEX_LOCK = threading.Lock()


def card_index(bundle_dir: str, script_set: str = "official") -> EngineCardIndex:
    key = (os.path.realpath(bundle_dir), script_set)
    with _INDEX_LOCK:
        idx = _INDEX_CACHE.get(key)
        if idx is None:
            idx = EngineCardIndex(bundle_dir, script_set)
            # keep at most two bundles in memory
            if len(_INDEX_CACHE) >= 2:
                _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
            _INDEX_CACHE[key] = idx
        return idx
