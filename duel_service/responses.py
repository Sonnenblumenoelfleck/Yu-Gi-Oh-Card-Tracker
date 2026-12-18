# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Validate a client's choice against the pending prompt and encode the engine response.

Choices are small JSON objects (documented in docs/DuelProtocol.md). Anything that
does not match the pending prompt is rejected with :class:`InvalidChoice` before it
reaches the engine; the engine itself remains the final authority (MSG_RETRY).
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Sequence

from . import constants as K


class InvalidChoice(ValueError):
    pass


def _i32(*vals: int) -> bytes:
    return b"".join(struct.pack("<i", int(v)) for v in vals)


def _int(choice: Dict[str, Any], key: str) -> int:
    v = choice.get(key)
    if isinstance(v, bool) or not isinstance(v, int):
        raise InvalidChoice(f"'{key}' must be an integer")
    return v


def _indices(choice: Dict[str, Any], n: int, key: str = "indices") -> List[int]:
    v = choice.get(key)
    if not isinstance(v, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in v):
        raise InvalidChoice(f"'{key}' must be a list of integers")
    if len(set(v)) != len(v):
        raise InvalidChoice("duplicate selection")
    if any(i < 0 or i >= n for i in v):
        raise InvalidChoice("selection index out of range")
    return v


def _card_list_response(indices: Sequence[int]) -> bytes:
    return _i32(0, len(indices), *indices)


IDLE_ACTIONS = {
    "summon": (0, "summonable"), "spsummon": (1, "spsummonable"), "repos": (2, "repositionable"),
    "mset": (3, "msetable"), "sset": (4, "ssetable"), "activate": (5, "activatable"),
}
BATTLE_ACTIONS = {"activate": (0, "activatable"), "attack": (1, "attackable")}


def available_places(prompt: Dict[str, Any]) -> List[List[int]]:
    """Zones selectable in a select_place/select_disfield prompt as [player, location, sequence]."""
    player, flag = prompt["player"], prompt["flag"]
    out = []
    for bit in range(32):
        if flag & (1 << bit):
            continue  # bit set = zone not available
        side = player if bit < 16 else 1 - player
        b = bit % 16
        if b < 7:
            out.append([side, K.LOCATION_MZONE, b])
        elif 8 <= b < 16:
            out.append([side, K.LOCATION_SZONE, b - 8])
    return out


def encode(prompt: Dict[str, Any], choice: Dict[str, Any]) -> bytes:
    if not isinstance(choice, dict):
        raise InvalidChoice("choice must be an object")
    t = prompt["type"]

    if t == "idle":
        action = choice.get("action")
        if action in IDLE_ACTIONS:
            code, key = IDLE_ACTIONS[action]
            idx = _int(choice, "index")
            if not 0 <= idx < len(prompt[key]):
                raise InvalidChoice("action index out of range")
            return _i32((idx << 16) | code)
        if action == "battle":
            if not prompt["can_battle"]:
                raise InvalidChoice("cannot enter the Battle Phase now")
            return _i32(6)
        if action == "end":
            if not prompt["can_end"]:
                raise InvalidChoice("cannot end the turn now")
            return _i32(7)
        if action == "shuffle":
            if not prompt["can_shuffle"]:
                raise InvalidChoice("cannot shuffle the hand now")
            return _i32(8)
        raise InvalidChoice(f"unknown idle action {action!r}")

    if t == "battle":
        action = choice.get("action")
        if action in BATTLE_ACTIONS:
            code, key = BATTLE_ACTIONS[action]
            idx = _int(choice, "index")
            if not 0 <= idx < len(prompt[key]):
                raise InvalidChoice("action index out of range")
            return _i32((idx << 16) | code)
        if action == "main2":
            if not prompt["can_main2"]:
                raise InvalidChoice("cannot enter Main Phase 2 now")
            return _i32(2)
        if action == "end":
            if not prompt["can_end"]:
                raise InvalidChoice("cannot end the turn now")
            return _i32(3)
        raise InvalidChoice(f"unknown battle action {action!r}")

    if t in ("effect_yn", "yes_no"):
        yes = choice.get("yes")
        if not isinstance(yes, bool):
            raise InvalidChoice("'yes' must be true or false")
        return _i32(1 if yes else 0)

    if t == "option":
        idx = _int(choice, "index")
        if not 0 <= idx < len(prompt["options"]):
            raise InvalidChoice("option index out of range")
        return _i32(idx)

    if t in ("select_card", "select_tribute"):
        if choice.get("cancel"):
            if not prompt["cancelable"]:
                raise InvalidChoice("this selection cannot be cancelled")
            return _i32(-1)
        idx = _indices(choice, len(prompt["cards"]))
        if t == "select_card" and not prompt["min"] <= len(idx) <= prompt["max"]:
            raise InvalidChoice(f"select between {prompt['min']} and {prompt['max']} cards")
        if t == "select_tribute":
            total = sum(max(1, prompt["cards"][i]["release_param"]) for i in idx)
            if total < prompt["min"] or len(idx) > prompt["max"]:
                raise InvalidChoice(f"tribute value {total} must reach {prompt['min']}")
        return _card_list_response(idx)

    if t == "select_chain":
        if choice.get("pass"):
            if prompt["forced"]:
                raise InvalidChoice("an effect must be activated")
            return _i32(-1)
        idx = _int(choice, "index")
        if not 0 <= idx < len(prompt["chains"]):
            raise InvalidChoice("chain option out of range")
        return _i32(idx)

    if t in ("select_place", "select_disfield"):
        places = choice.get("places")
        allowed = available_places(prompt)
        need = max(1, prompt["count"])
        if not isinstance(places, list) or len(places) != need:
            raise InvalidChoice(f"select exactly {need} zone(s)")
        seen = set()
        out = b""
        for p in places:
            if not (isinstance(p, list) and len(p) == 3 and p in allowed):
                raise InvalidChoice("zone not available")
            key = tuple(p)
            if key in seen:
                raise InvalidChoice("duplicate zone")
            seen.add(key)
            out += bytes(p)
        return out

    if t == "select_position":
        pos = _int(choice, "position")
        if pos not in (1, 2, 4, 8) or not (pos & prompt["positions"]):
            raise InvalidChoice("position not allowed")
        return _i32(pos)

    if t in ("sort_chain", "sort_card"):
        if choice.get("default", False):
            return struct.pack("<b", -1)
        order = _indices(choice, len(prompt["cards"]), "order")
        if len(order) != len(prompt["cards"]):
            raise InvalidChoice("order must contain every card once")
        return bytes(order)

    if t == "select_counter":
        counts = choice.get("counts")
        cards = prompt["cards"]
        if not isinstance(counts, list) or len(counts) != len(cards):
            raise InvalidChoice("one count per card required")
        if any((not isinstance(c, int)) or c < 0 or c > cards[i]["counters"] for i, c in enumerate(counts)):
            raise InvalidChoice("invalid counter count")
        if sum(counts) != prompt["count"]:
            raise InvalidChoice(f"remove exactly {prompt['count']} counters")
        return b"".join(struct.pack("<h", c) for c in counts)

    if t == "select_sum":
        idx = _indices(choice, len(prompt["cards"]))
        vals = [m["param"] for m in prompt["must"]] + [prompt["cards"][i]["param"] for i in idx]
        if not sum_ok(vals, prompt["acc"], prompt["exact"]):
            raise InvalidChoice("selected values do not match the required total")
        return _card_list_response(idx)

    if t == "select_unselect":
        if choice.get("finish"):
            if not prompt["finishable"]:
                raise InvalidChoice("selection cannot be finished yet")
            return _i32(-1)
        if choice.get("cancel"):
            if not prompt["cancelable"]:
                raise InvalidChoice("selection cannot be cancelled")
            return _i32(-1)
        idx = _int(choice, "index")
        total = len(prompt["cards"]) + len(prompt["unselect"])
        if not 0 <= idx < total:
            raise InvalidChoice("selection index out of range")
        return _i32(1, idx)

    if t in ("announce_race", "announce_attrib"):
        value = _int(choice, "value")
        if value <= 0 or value & ~prompt["available"] or bin(value).count("1") != prompt["count"]:
            raise InvalidChoice(f"declare exactly {prompt['count']} of the offered values")
        fmt = "<Q" if t == "announce_race" else "<I"
        return struct.pack(fmt, value)

    if t == "announce_card":
        code = _int(choice, "code")
        if code <= 0:
            raise InvalidChoice("card code required")
        return _i32(code)

    if t == "announce_number":
        idx = _int(choice, "index")
        if not 0 <= idx < len(prompt["numbers"]):
            raise InvalidChoice("number index out of range")
        return _i32(idx)

    if t == "rps":
        v = _int(choice, "value")
        if v not in (1, 2, 3):
            raise InvalidChoice("value must be 1 (scissors), 2 (rock) or 3 (paper)")
        return _i32(v)

    raise InvalidChoice(f"no response possible for prompt type {t!r}")


def _sum_split(param: int):
    lo, hi = param & 0xFFFF, param >> 16
    return (lo, hi) if hi else (lo,)


def sum_ok(params: Sequence[int], acc: int, exact: bool) -> bool:
    """Mirror of the core's select_sum checks (each param may carry two values)."""
    if not params:
        return False
    if exact:
        totals = {0}
        for p in params:
            totals = {t + v for t in totals for v in _sum_split(p)}
        return acc in totals
    total_min = total_max = 0
    smallest = None
    for p in params:
        lo, hi = p & 0xFFFF, p >> 16
        mn = hi if (hi and hi < lo) else lo
        total_min += mn
        total_max += max(lo, hi)
        smallest = mn if smallest is None else min(smallest, mn)
    return total_max >= acc and total_min - (smallest or 0) < acc
