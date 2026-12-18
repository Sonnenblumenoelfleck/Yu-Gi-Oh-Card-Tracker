# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""ctypes bindings for the Project Ignis ocgcore shared library (C API 11.x).

One :class:`NativeDuel` wraps one ``OCG_Duel``. The card reader serves card data
from the bundle's SQLite ``.cdb`` files; the script reader only loads ``.lua``
files by base name from the bundle's whitelisted script directories (no user
scripts, no path traversal, unsafe Lua libraries disabled).
"""
from __future__ import annotations

import ctypes as C
import logging
import os
import re
import sqlite3
import struct
import threading
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import constants as K

log = logging.getLogger(__name__)


class CardData(C.Structure):
    _fields_ = [
        ("code", C.c_uint32), ("alias", C.c_uint32), ("setcodes", C.POINTER(C.c_uint16)),
        ("type", C.c_uint32), ("level", C.c_uint32), ("attribute", C.c_uint32), ("race", C.c_uint64),
        ("attack", C.c_int32), ("defense", C.c_int32), ("lscale", C.c_uint32), ("rscale", C.c_uint32),
        ("link_marker", C.c_uint32),
    ]


class PlayerOptions(C.Structure):
    _fields_ = [("startingLP", C.c_uint32), ("startingDrawCount", C.c_uint32), ("drawCountPerTurn", C.c_uint32)]


DataReader = C.CFUNCTYPE(None, C.c_void_p, C.c_uint32, C.POINTER(CardData))
DataReaderDone = C.CFUNCTYPE(None, C.c_void_p, C.POINTER(CardData))
ScriptReader = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p, C.c_char_p)
LogHandler = C.CFUNCTYPE(None, C.c_void_p, C.c_char_p, C.c_int)


class DuelOptions(C.Structure):
    _fields_ = [
        ("seed", C.c_uint64 * 4), ("flags", C.c_uint64), ("team1", PlayerOptions), ("team2", PlayerOptions),
        ("cardReader", DataReader), ("payload1", C.c_void_p), ("scriptReader", ScriptReader),
        ("payload2", C.c_void_p), ("logHandler", LogHandler), ("payload3", C.c_void_p),
        ("cardReaderDone", DataReaderDone), ("payload4", C.c_void_p), ("enableUnsafeLibraries", C.c_uint8),
    ]


class NewCardInfo(C.Structure):
    _fields_ = [
        ("team", C.c_uint8), ("duelist", C.c_uint8), ("code", C.c_uint32), ("con", C.c_uint8),
        ("loc", C.c_uint32), ("seq", C.c_uint32), ("pos", C.c_uint32),
    ]


class QueryInfo(C.Structure):
    _fields_ = [
        ("flags", C.c_uint32), ("con", C.c_uint8), ("loc", C.c_uint32), ("seq", C.c_uint32),
        ("overlay_seq", C.c_uint32),
    ]


DUEL_STATUS_END = 0
DUEL_STATUS_AWAITING = 1
DUEL_STATUS_CONTINUE = 2

CREATION_ERRORS = {
    1: "no output", 2: "not created", 3: "null data reader", 4: "null script reader",
    5: "incompatible Lua API", 6: "null RNG seed",
}


class EngineError(RuntimeError):
    """Raised for unrecoverable engine/library problems."""


_LIB_CACHE: Dict[str, C.CDLL] = {}
_LIB_LOCK = threading.Lock()


def load_library(path: str) -> C.CDLL:
    """Load and type the ocgcore library once per process."""
    path = os.path.abspath(path)
    with _LIB_LOCK:
        lib = _LIB_CACHE.get(path)
        if lib is not None:
            return lib
        if not os.path.isfile(path):
            raise EngineError(f"ocgcore library not found: {path}")
        lib = C.CDLL(path)
        lib.OCG_GetVersion.argtypes = [C.POINTER(C.c_int), C.POINTER(C.c_int)]
        lib.OCG_GetVersion.restype = None
        lib.OCG_CreateDuel.argtypes = [C.POINTER(C.c_void_p), C.POINTER(DuelOptions)]
        lib.OCG_CreateDuel.restype = C.c_int
        lib.OCG_DestroyDuel.argtypes = [C.c_void_p]
        lib.OCG_DestroyDuel.restype = None
        lib.OCG_DuelNewCard.argtypes = [C.c_void_p, C.POINTER(NewCardInfo)]
        lib.OCG_DuelNewCard.restype = None
        lib.OCG_StartDuel.argtypes = [C.c_void_p]
        lib.OCG_StartDuel.restype = None
        lib.OCG_DuelProcess.argtypes = [C.c_void_p]
        lib.OCG_DuelProcess.restype = C.c_int
        lib.OCG_DuelGetMessage.argtypes = [C.c_void_p, C.POINTER(C.c_uint32)]
        lib.OCG_DuelGetMessage.restype = C.c_void_p
        lib.OCG_DuelSetResponse.argtypes = [C.c_void_p, C.c_char_p, C.c_uint32]
        lib.OCG_DuelSetResponse.restype = None
        lib.OCG_LoadScript.argtypes = [C.c_void_p, C.c_char_p, C.c_uint32, C.c_char_p]
        lib.OCG_LoadScript.restype = C.c_int
        lib.OCG_DuelQueryCount.argtypes = [C.c_void_p, C.c_uint8, C.c_uint32]
        lib.OCG_DuelQueryCount.restype = C.c_uint32
        lib.OCG_DuelQuery.argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.POINTER(QueryInfo)]
        lib.OCG_DuelQuery.restype = C.c_void_p
        lib.OCG_DuelQueryLocation.argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.POINTER(QueryInfo)]
        lib.OCG_DuelQueryLocation.restype = C.c_void_p
        lib.OCG_DuelQueryField.argtypes = [C.c_void_p, C.POINTER(C.c_uint32)]
        lib.OCG_DuelQueryField.restype = C.c_void_p
        major, minor = C.c_int(), C.c_int()
        lib.OCG_GetVersion(C.byref(major), C.byref(minor))
        if major.value != K.OCG_API_MAJOR:
            raise EngineError(f"unsupported ocgcore API {major.value}.{minor.value}; need {K.OCG_API_MAJOR}.x")
        _LIB_CACHE[path] = lib
        return lib


def library_version(lib: C.CDLL) -> Tuple[int, int]:
    major, minor = C.c_int(), C.c_int()
    lib.OCG_GetVersion(C.byref(major), C.byref(minor))
    return major.value, minor.value


@dataclass(frozen=True)
class CardRecord:
    code: int
    alias: int
    setcodes: Tuple[int, ...]
    type: int
    level: int
    attribute: int
    race: int
    attack: int
    defense: int
    lscale: int
    rscale: int
    link_marker: int
    name: str
    desc: str
    strings: Tuple[str, ...]
    ot: int

    @property
    def is_extra_deck(self) -> bool:
        return bool(self.type & K.TYPES_EXTRA_DECK)


class CardDatabase:
    """Read-only access to one or more Project Ignis ``.cdb`` (SQLite) files.

    Later files override earlier ones (release/delta databases on top of cards.cdb).
    """

    def __init__(self, paths: Sequence[str]):
        self.paths = [p for p in paths if os.path.isfile(p)]
        if not self.paths:
            raise EngineError("no card database (.cdb) found")
        self._conns = [sqlite3.connect(f"file:{p}?mode=ro", uri=True, check_same_thread=False) for p in self.paths]
        self._cache: Dict[int, Optional[CardRecord]] = {}
        self._lock = threading.Lock()

    def close(self) -> None:
        for c in self._conns:
            c.close()
        self._conns = []

    @staticmethod
    def _row_to_record(row) -> CardRecord:
        (code, ot, alias, setcode, ctype, level, attribute, race, atk, deff, name, desc, *strs) = row
        setcode = int(setcode or 0)
        setcodes = tuple(c for c in ((setcode >> (16 * i)) & 0xFFFF for i in range(4)) if c)
        level = int(level or 0)
        ctype = int(ctype or 0)
        link_marker = 0
        defense = int(deff or 0)
        if ctype & K.TYPE_LINK:
            link_marker, defense = defense, 0
        return CardRecord(
            code=int(code), alias=int(alias or 0), setcodes=setcodes, type=ctype, level=level & 0xFF,
            attribute=int(attribute or 0), race=int(race or 0), attack=int(atk or 0), defense=defense,
            lscale=(level >> 24) & 0xFF, rscale=(level >> 16) & 0xFF, link_marker=link_marker,
            name=name or "", desc=desc or "", strings=tuple(s or "" for s in strs), ot=int(ot or 0),
        )

    _SQL = ("select d.id, d.ot, d.alias, d.setcode, d.type, d.level, d.attribute, d.race, d.atk, d.def, "
            "t.name, t.desc, " + ", ".join(f"t.str{i}" for i in range(1, 17)) +
            " from datas d join texts t on t.id = d.id")

    def get(self, code: int) -> Optional[CardRecord]:
        with self._lock:
            if code in self._cache:
                return self._cache[code]
            rec = None
            for conn in reversed(self._conns):
                row = conn.execute(self._SQL + " where d.id = ?", (int(code),)).fetchone()
                if row:
                    rec = self._row_to_record(row)
                    break
            self._cache[code] = rec
            return rec

    def iter_all(self) -> Iterable[CardRecord]:
        seen = set()
        for conn in reversed(self._conns):
            for row in conn.execute(self._SQL):
                if row[0] in seen:
                    continue
                seen.add(row[0])
                yield self._row_to_record(row)

    def describe(self, desc: int) -> str:
        """Text of an effect description id (``aux.Stringid(code, i)`` == code << 20 | i)."""
        code, idx = desc >> 20, desc & 0xFFFFF
        if code:
            rec = self.get(code)
            if rec and idx < len(rec.strings) and rec.strings[idx]:
                return rec.strings[idx]
        return ""


_SCRIPT_NAME = re.compile(r"^[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*\.lua$")


class ScriptStore:
    """Whitelisted, read-only Lua script lookup by base name."""

    def __init__(self, directories: Sequence[str]):
        self.directories = [os.path.realpath(d) for d in directories if os.path.isdir(d)]
        if not self.directories:
            raise EngineError("no card script directory found")
        self._cache: Dict[str, Optional[bytes]] = {}
        self.loaded: List[str] = []
        self.missing: List[str] = []

    def find(self, name: str) -> Optional[str]:
        base = os.path.basename(name.replace("\\", "/"))
        if not _SCRIPT_NAME.match(base):
            return None
        for d in self.directories:
            p = os.path.realpath(os.path.join(d, base))
            if os.path.dirname(p) == d and os.path.isfile(p):
                return p
        return None

    def read(self, name: str) -> Optional[bytes]:
        if name in self._cache:
            return self._cache[name]
        path = self.find(name)
        data = None
        if path:
            with open(path, "rb") as fh:
                data = fh.read()
        self._cache[name] = data
        return data


class NativeDuel:
    """One duel instance inside the native engine."""

    def __init__(self, lib: C.CDLL, cards: CardDatabase, scripts: ScriptStore, *, seed: Sequence[int],
                 flags: int, lp: Tuple[int, int] = (8000, 8000), hand: Tuple[int, int] = (5, 5),
                 draw: Tuple[int, int] = (1, 1), on_log: Optional[Callable[[int, str], None]] = None):
        self.lib, self.cards, self.scripts = lib, cards, scripts
        self._setcode_buffers: Dict[int, C.Array] = {}
        self._on_log = on_log
        self.missing_cards: List[int] = []
        self.script_errors: List[str] = []
        # Keep the ctypes callbacks referenced for the lifetime of the duel.
        self._card_reader = DataReader(self._read_card)
        self._card_reader_done = DataReaderDone(lambda _p, _d: None)
        self._script_reader = ScriptReader(self._read_script)
        self._log_handler = LogHandler(self._log)
        opts = DuelOptions()
        seed = list(seed)
        if len(seed) != 4 or not any(seed):
            raise EngineError("seed must be four 64-bit integers, not all zero")
        for i, v in enumerate(seed):
            opts.seed[i] = int(v) & 0xFFFFFFFFFFFFFFFF
        opts.flags = int(flags)
        opts.team1 = PlayerOptions(int(lp[0]), int(hand[0]), int(draw[0]))
        opts.team2 = PlayerOptions(int(lp[1]), int(hand[1]), int(draw[1]))
        opts.cardReader = self._card_reader
        opts.scriptReader = self._script_reader
        opts.logHandler = self._log_handler
        opts.cardReaderDone = self._card_reader_done
        opts.enableUnsafeLibraries = 0
        handle = C.c_void_p()
        status = lib.OCG_CreateDuel(C.byref(handle), C.byref(opts))
        if status != 0 or not handle.value:
            raise EngineError(f"OCG_CreateDuel failed: {CREATION_ERRORS.get(status, status)}")
        self.handle = handle
        self._destroyed = False
        for base in ("constant.lua", "utility.lua"):
            if not self.load_script(base):
                self.destroy()
                raise EngineError(f"failed to load core script {base}")

    # -- callbacks -------------------------------------------------------
    def _read_card(self, _payload, code, out):
        C.memset(out, 0, C.sizeof(CardData))
        data = out.contents
        data.code = code
        rec = self.cards.get(code)
        codes = list(rec.setcodes) if rec else []
        buf = (C.c_uint16 * (len(codes) + 1))(*codes, 0)
        self._setcode_buffers[code] = buf
        data.setcodes = C.cast(buf, C.POINTER(C.c_uint16))
        if rec is None:
            if code not in self.missing_cards:
                self.missing_cards.append(code)
            return
        data.alias, data.type, data.level = rec.alias, rec.type, rec.level
        data.attribute, data.race = rec.attribute, rec.race
        data.attack, data.defense = rec.attack, rec.defense
        data.lscale, data.rscale, data.link_marker = rec.lscale, rec.rscale, rec.link_marker

    def _read_script(self, _payload, duel, name):
        try:
            text = name.decode("utf-8", "replace")
            data = self.scripts.read(text)
            if data is None:
                return 0
            return self.lib.OCG_LoadScript(duel, data, len(data), name)
        except Exception:  # never let a Python exception cross the C boundary
            log.exception("script reader failed")
            return 0

    def _log(self, _payload, text, typ):
        msg = text.decode("utf-8", "replace") if text else ""
        if typ == 0:
            self.script_errors.append(msg)
        if self._on_log:
            try:
                self._on_log(typ, msg)
            except Exception:
                pass

    # -- API --------------------------------------------------------------
    def load_script(self, name: str) -> bool:
        data = self.scripts.read(name)
        if data is None:
            return False
        return bool(self.lib.OCG_LoadScript(self.handle, data, len(data), name.encode()))

    def new_card(self, team: int, code: int, loc: int, seq: int = 0, pos: int = K.POS_FACEDOWN_DEFENSE) -> None:
        info = NewCardInfo(team, 0, int(code), team, loc, seq, pos)
        self.lib.OCG_DuelNewCard(self.handle, C.byref(info))

    def start(self) -> None:
        self.lib.OCG_StartDuel(self.handle)

    def process(self) -> int:
        return self.lib.OCG_DuelProcess(self.handle)

    def get_messages(self) -> List[bytes]:
        length = C.c_uint32()
        ptr = self.lib.OCG_DuelGetMessage(self.handle, C.byref(length))
        if not ptr or not length.value:
            return []
        buf = C.string_at(ptr, length.value)
        out, off = [], 0
        while off < len(buf):
            if off + 4 > len(buf):
                raise EngineError("truncated message frame")
            (mlen,) = struct.unpack_from("<I", buf, off)
            off += 4
            if mlen == 0 or off + mlen > len(buf):
                raise EngineError("invalid message frame length")
            out.append(buf[off:off + mlen])
            off += mlen
        return out

    def set_response(self, data: bytes) -> None:
        self.lib.OCG_DuelSetResponse(self.handle, data, len(data))

    def query_location(self, con: int, loc: int, flags: int) -> bytes:
        length = C.c_uint32()
        info = QueryInfo(flags, con, loc, 0, 0)
        ptr = self.lib.OCG_DuelQueryLocation(self.handle, C.byref(length), C.byref(info))
        return C.string_at(ptr, length.value) if ptr and length.value else b""

    def query_field(self) -> bytes:
        length = C.c_uint32()
        ptr = self.lib.OCG_DuelQueryField(self.handle, C.byref(length))
        return C.string_at(ptr, length.value) if ptr and length.value else b""

    def query_count(self, con: int, loc: int) -> int:
        return int(self.lib.OCG_DuelQueryCount(self.handle, con, loc))

    def destroy(self) -> None:
        if not self._destroyed and getattr(self, "handle", None):
            self.lib.OCG_DestroyDuel(self.handle)
        self._destroyed = True

    def __del__(self):  # pragma: no cover - best effort
        try:
            self.destroy()
        except Exception:
            pass
