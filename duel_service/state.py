# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Authoritative board snapshot built from ocgcore queries.

The snapshot contains complete information for the server. Main Deck contents are
never queried (only counts), so deck order cannot leak; per-viewer redaction of
hands, face-down cards and Extra Decks happens in the consuming application.
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional

from . import constants as K
from .messages import ProtocolError, Reader

CARD_QUERY = (
    K.QUERY_CODE | K.QUERY_POSITION | K.QUERY_ALIAS | K.QUERY_TYPE | K.QUERY_LEVEL | K.QUERY_RANK
    | K.QUERY_ATTRIBUTE | K.QUERY_RACE | K.QUERY_ATTACK | K.QUERY_DEFENSE | K.QUERY_BASE_ATTACK
    | K.QUERY_BASE_DEFENSE | K.QUERY_OVERLAY_CARD | K.QUERY_COUNTERS | K.QUERY_OWNER | K.QUERY_IS_PUBLIC
    | K.QUERY_LSCALE | K.QUERY_RSCALE | K.QUERY_LINK | K.QUERY_EQUIP_CARD | K.QUERY_TARGET_CARD
)

_U32_FIELDS = {
    K.QUERY_CODE: "code", K.QUERY_POSITION: "pos", K.QUERY_ALIAS: "alias", K.QUERY_TYPE: "type",
    K.QUERY_LEVEL: "level", K.QUERY_RANK: "rank", K.QUERY_ATTRIBUTE: "attribute", K.QUERY_ATTACK: "atk",
    K.QUERY_DEFENSE: "def", K.QUERY_BASE_ATTACK: "base_atk", K.QUERY_BASE_DEFENSE: "base_def",
    K.QUERY_REASON: "reason", K.QUERY_COVER: "cover", K.QUERY_STATUS: "status", K.QUERY_LSCALE: "lscale",
    K.QUERY_RSCALE: "rscale",
}


def parse_card_query(r: Reader) -> Optional[Dict[str, Any]]:
    """Parse one card's TLV query records; returns None for an empty slot."""
    card: Dict[str, Any] = {}
    first = True
    while True:
        size = r.u16()
        if size == 0 and first:
            return None
        first = False
        if size < 4 or size > r.remaining:
            raise ProtocolError(f"bad query record size {size}")
        end = r.pos + size
        flag = r.u32()
        if flag == K.QUERY_END:
            r.pos = end
            return card
        if flag in _U32_FIELDS:
            v = r.u32()
            if flag in (K.QUERY_ATTACK, K.QUERY_DEFENSE, K.QUERY_BASE_ATTACK, K.QUERY_BASE_DEFENSE):
                v = struct.unpack("<i", struct.pack("<I", v))[0]
            card[_U32_FIELDS[flag]] = v
        elif flag == K.QUERY_RACE:
            card["race"] = r.u64()
        elif flag == K.QUERY_OWNER:
            card["owner"] = r.u8()
        elif flag == K.QUERY_IS_PUBLIC:
            card["public"] = bool(r.u8())
        elif flag == K.QUERY_IS_HIDDEN:
            card["hidden_effect"] = bool(r.u8())
        elif flag == K.QUERY_OVERLAY_CARD:
            card["overlay"] = [r.u32() for _ in range(r.count(64))]
        elif flag == K.QUERY_COUNTERS:
            counters = {}
            for _ in range(r.count(64)):
                v = r.u32()
                counters[str(v & 0xFFFF)] = v >> 16
            card["counters"] = counters
        elif flag == K.QUERY_LINK:
            card["link"] = r.u32()
            card["link_marker"] = r.u32()
        elif flag in (K.QUERY_EQUIP_CARD, K.QUERY_REASON_CARD):
            con, loc, seq, pos = r.u8(), r.u8(), r.u32(), r.u32()
            key = "equip_target" if flag == K.QUERY_EQUIP_CARD else "reason_card"
            card[key] = {"con": con, "loc": loc, "seq": seq, "pos": pos} if loc else None
        elif flag == K.QUERY_TARGET_CARD:
            targets = []
            for _ in range(r.count(64)):
                targets.append({"con": r.u8(), "loc": r.u8(), "seq": r.u32(), "pos": r.u32()})
            card["targets"] = targets
        r.pos = end  # tolerate unknown/extended records


def parse_location(buf: bytes) -> List[Optional[Dict[str, Any]]]:
    if not buf:
        return []
    r = Reader(buf)
    total = r.u32()
    if total != len(buf) - 4:
        raise ProtocolError("query location length mismatch")
    out = []
    while r.remaining:
        out.append(parse_card_query(r))
    return out


def parse_field(buf: bytes) -> Dict[str, Any]:
    r = Reader(buf)
    options = r.u32()
    players = []
    for _ in range(2):
        lp = r.i32()  # LP is a signed int in the core and can drop below 0
        mz, sz = [], []
        for _ in range(7):
            if r.u8():
                mz.append({"pos": r.u8(), "overlay_count": r.u32()})
            else:
                mz.append(None)
        for _ in range(8):
            if r.u8():
                sz.append({"pos": r.u8(), "overlay_count": r.u32()})
            else:
                sz.append(None)
        counts = {k: r.u32() for k in ("deck", "hand", "grave", "removed", "extra", "extra_p")}
        players.append({"lp": lp, "mzone": mz, "szone": sz, "counts": counts})
    chain = []
    for _ in range(r.count(256)):
        code = r.u32()
        con, loc, seq, pos = r.u8(), r.u8(), r.u32(), r.u32()
        tcon, tloc, tseq, desc = r.u8(), r.u8(), r.u32(), r.u64()
        chain.append({"code": code, "con": con, "loc": loc, "seq": seq, "pos": pos,
                      "tcon": tcon, "tloc": tloc, "tseq": tseq, "desc": desc})
    if r.remaining:
        raise ProtocolError("query field has trailing bytes")
    return {"options": options, "players": players, "chain": chain}


SNAPSHOT_LOCATIONS = (
    ("mzone", K.LOCATION_MZONE), ("szone", K.LOCATION_SZONE), ("hand", K.LOCATION_HAND),
    ("grave", K.LOCATION_GRAVE), ("removed", K.LOCATION_REMOVED), ("extra", K.LOCATION_EXTRA),
)


def build_snapshot(native, turn: int, turn_player: int, phase: int) -> Dict[str, Any]:
    field = parse_field(native.query_field())
    players = []
    for p in range(2):
        pdata: Dict[str, Any] = {"lp": field["players"][p]["lp"], "deck_count": field["players"][p]["counts"]["deck"],
                                 "extra_p_count": field["players"][p]["counts"]["extra_p"]}
        for name, loc in SNAPSHOT_LOCATIONS:
            cards = parse_location(native.query_location(p, loc, CARD_QUERY))
            for seq, c in enumerate(cards):
                if c is not None:
                    c["con"], c["loc"], c["seq"] = p, loc, seq
            if loc not in (K.LOCATION_MZONE, K.LOCATION_SZONE):
                cards = [c for c in cards if c is not None]
            pdata[name] = cards
        players.append(pdata)
    return {"turn": turn, "turn_player": turn_player, "phase": phase,
            "phase_name": K.PHASE_NAMES.get(phase, ""), "players": players, "chain": field["chain"]}
