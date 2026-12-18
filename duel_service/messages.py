# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Decoder for ocgcore 11.x engine messages.

Every message the engine emits is framed (length-prefixed) by ``NativeDuel``.
Messages listed in ``DECODERS`` are decoded completely and validated: the decoder
must consume exactly the message length, otherwise :class:`ProtocolError` is
raised. Unknown or purely cosmetic messages are returned as ``{"type": "raw"}``
with their id, without interpretation.
"""
from __future__ import annotations

import struct
from typing import Any, Callable, Dict, List

from . import constants as K


class ProtocolError(ValueError):
    pass


class Reader:
    __slots__ = ("buf", "pos")

    def __init__(self, buf: bytes, pos: int = 0):
        self.buf, self.pos = buf, pos

    def _take(self, fmt: str) -> Any:
        size = struct.calcsize("<" + fmt)
        if self.pos + size > len(self.buf):
            raise ProtocolError(f"message truncated at byte {self.pos} (need {size})")
        (v,) = struct.unpack_from("<" + fmt, self.buf, self.pos)
        self.pos += size
        return v

    def u8(self) -> int: return self._take("B")
    def i8(self) -> int: return self._take("b")
    def u16(self) -> int: return self._take("H")
    def i16(self) -> int: return self._take("h")
    def u32(self) -> int: return self._take("I")
    def i32(self) -> int: return self._take("i")
    def u64(self) -> int: return self._take("Q")

    def loc_info(self) -> Dict[str, int]:
        return {"con": self.u8(), "loc": self.u8(), "seq": self.u32(), "pos": self.u32()}

    def count(self, limit: int = 4096) -> int:
        n = self.u32()
        if n > limit:
            raise ProtocolError(f"implausible element count {n}")
        return n

    @property
    def remaining(self) -> int:
        return len(self.buf) - self.pos


def _card(r: Reader, seq_fmt: str = "u32", with_pos: bool = False) -> Dict[str, int]:
    code, con, loc = r.u32(), r.u8(), r.u8()
    seq = r.u8() if seq_fmt == "u8" else r.u32()
    d = {"code": code, "con": con, "loc": loc, "seq": seq}
    if with_pos:
        d["pos"] = r.u32()
    return d


def _card_li(r: Reader) -> Dict[str, int]:
    code = r.u32()
    d = r.loc_info()
    d["code"] = code
    return d


def _chain_option(r: Reader) -> Dict[str, int]:
    d = _card(r)
    d["desc"] = r.u64()
    d["client_mode"] = r.u8()
    return d


# ----------------------------------------------------------------- selections
def _idlecmd(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8()}
    d["summonable"] = [_card(r) for _ in range(r.count())]
    d["spsummonable"] = [_card(r) for _ in range(r.count())]
    d["repositionable"] = [_card(r, "u8") for _ in range(r.count())]
    d["msetable"] = [_card(r) for _ in range(r.count())]
    d["ssetable"] = [_card(r) for _ in range(r.count())]
    d["activatable"] = [_chain_option(r) for _ in range(r.count())]
    d["can_battle"] = bool(r.u8())
    d["can_end"] = bool(r.u8())
    d["can_shuffle"] = bool(r.u8())
    return d


def _battlecmd(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8()}
    d["activatable"] = [_chain_option(r) for _ in range(r.count())]
    attackers = []
    for _ in range(r.count()):
        c = _card(r, "u8")
        c["direct"] = bool(r.u8())
        attackers.append(c)
    d["attackable"] = attackers
    d["can_main2"] = bool(r.u8())
    d["can_end"] = bool(r.u8())
    return d


def _effectyn(r: Reader) -> Dict[str, Any]:
    d = {"player": r.u8()}
    d["card"] = _card_li(r)
    d["desc"] = r.u64()
    return d


def _yesno(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "desc": r.u64()}


def _option(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    n = r.u8()
    return {"player": p, "options": [r.u64() for _ in range(n)]}


def _select_card(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8(), "cancelable": bool(r.u8()), "min": r.u32(), "max": r.u32()}
    d["cards"] = [_card_li(r) for _ in range(r.count())]
    return d


def _select_tribute(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8(), "cancelable": bool(r.u8()), "min": r.u32(), "max": r.u32()}
    cards = []
    for _ in range(r.count()):
        c = _card(r)
        c["release_param"] = r.u8()
        cards.append(c)
    d["cards"] = cards
    return d


def _select_chain(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8(), "spe_count": r.u8(), "forced": bool(r.u8()),
                         "hint_timing": r.u32(), "other_timing": r.u32()}
    opts = []
    for _ in range(r.count()):
        c = _card_li(r)
        c["desc"] = r.u64()
        c["client_mode"] = r.u8()
        opts.append(c)
    d["chains"] = opts
    return d


def _select_place(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "count": r.u8(), "flag": r.u32()}


def _select_position(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "code": r.u32(), "positions": r.u8()}


def _sort(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8()}
    cards = []
    for _ in range(r.count()):
        code, con, loc, seq = r.u32(), r.u8(), r.u32(), r.u32()
        cards.append({"code": code, "con": con, "loc": loc, "seq": seq})
    d["cards"] = cards
    return d


def _select_counter(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8(), "counter_type": r.u16(), "count": r.u16()}
    cards = []
    for _ in range(r.count()):
        c = _card(r, "u8")
        c["counters"] = r.u16()
        cards.append(c)
    d["cards"] = cards
    return d


def _select_sum(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8(), "exact": r.u8() == 0, "acc": r.u32(), "min": r.u32(), "max": r.u32()}
    must = []
    for _ in range(r.count()):
        c = _card_li(r)
        c["param"] = r.u32()
        must.append(c)
    cards = []
    for _ in range(r.count()):
        c = _card_li(r)
        c["param"] = r.u32()
        cards.append(c)
    d["must"], d["cards"] = must, cards
    return d


def _select_unselect(r: Reader) -> Dict[str, Any]:
    d: Dict[str, Any] = {"player": r.u8(), "finishable": bool(r.u8()), "cancelable": bool(r.u8()),
                         "min": r.u32(), "max": r.u32()}
    d["cards"] = [_card_li(r) for _ in range(r.count())]
    d["unselect"] = [_card_li(r) for _ in range(r.count())]
    return d


def _announce_race(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "count": r.u8(), "available": r.u64()}


def _announce_attrib(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "count": r.u8(), "available": r.u32()}


def _announce_card(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    n = r.u8()
    return {"player": p, "opcodes": [r.u64() for _ in range(n)]}


def _announce_number(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    n = r.u8()
    return {"player": p, "numbers": [r.u64() for _ in range(n)]}


def _rps(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8()}


# --------------------------------------------------------------- information
def _hint(r: Reader) -> Dict[str, Any]:
    return {"hint": r.u8(), "player": r.u8(), "data": r.u64()}


def _win(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "reason": r.u8()}


def _new_turn(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8()}


def _new_phase(r: Reader) -> Dict[str, Any]:
    return {"phase": r.u16()}


def _move(r: Reader) -> Dict[str, Any]:
    code = r.u32()
    return {"code": code, "from": r.loc_info(), "to": r.loc_info(), "reason": r.u32()}


def _pos_change(r: Reader) -> Dict[str, Any]:
    return {"code": r.u32(), "con": r.u8(), "loc": r.u8(), "seq": r.u8(), "prev_pos": r.u8(), "pos": r.u8()}


def _card_at(r: Reader) -> Dict[str, Any]:
    return _card_li(r)


def _swap(r: Reader) -> Dict[str, Any]:
    return {"first": _card_li(r), "second": _card_li(r)}


def _chaining(r: Reader) -> Dict[str, Any]:
    d = _card_li(r)
    d.update({"tcon": r.u8(), "tloc": r.u8(), "tseq": r.u32(), "desc": r.u64(), "chain_count": r.u32()})
    return d


def _chain_count(r: Reader) -> Dict[str, Any]:
    return {"chain_count": r.u8()}


def _empty(r: Reader) -> Dict[str, Any]:
    return {}


def _draw(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    cards = []
    for _ in range(r.count(64)):
        code, pos = r.u32(), r.u32()
        cards.append({"code": code, "pos": pos})
    return {"player": p, "cards": cards}


def _player_amount(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "amount": r.u32()}


def _two_locs(r: Reader) -> Dict[str, Any]:
    return {"card": r.loc_info(), "target": r.loc_info()}


def _become_target(r: Reader) -> Dict[str, Any]:
    return {"cards": [r.loc_info() for _ in range(r.count())]}


def _counter(r: Reader) -> Dict[str, Any]:
    return {"counter_type": r.u16(), "con": r.u8(), "loc": r.u8(), "seq": r.u8(), "count": r.u16()}


def _attack(r: Reader) -> Dict[str, Any]:
    return {"attacker": r.loc_info(), "target": r.loc_info()}


def _battle(r: Reader) -> Dict[str, Any]:
    a = r.loc_info()
    aa, ad, ab = r.u32(), r.u32(), r.u8()
    t = r.loc_info()
    da, dd, db = r.u32(), r.u32(), r.u8()
    return {"attacker": a, "attacker_atk": aa, "attacker_def": ad, "attacker_destroyed": bool(ab),
            "target": t, "target_atk": da, "target_def": dd, "target_destroyed": bool(db)}


def _coin_dice(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    n = r.u8()
    return {"player": p, "results": [r.u8() for _ in range(n)]}


def _confirm_cards(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    return {"player": p, "cards": [_card(r) for _ in range(r.count())]}


def _confirm_top(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    cards = []
    for _ in range(r.count()):
        cards.append(_card(r))
    return {"player": p, "cards": cards}


def _shuffle_hand(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    return {"player": p, "codes": [r.u32() for _ in range(r.count())]}


def _player_only(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8()}


def _deck_top(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "seq": r.u32(), "code": r.u32(), "pos": r.u32()}


def _card_hint(r: Reader) -> Dict[str, Any]:
    d = r.loc_info()
    d.update({"hint": r.u8(), "value": r.u64()})
    return d


def _field_disabled(r: Reader) -> Dict[str, Any]:
    return {"flag": r.u32()}


def _shuffle_set(r: Reader) -> Dict[str, Any]:
    loc = r.u8()
    n = r.u8()
    old = [r.loc_info() for _ in range(n)]
    new = [r.loc_info() for _ in range(n)]
    return {"loc": loc, "old": old, "new": new}


def _hand_res(r: Reader) -> Dict[str, Any]:
    return {"results": r.u8()}


def _player_hint(r: Reader) -> Dict[str, Any]:
    return {"player": r.u8(), "hint": r.u8(), "value": r.u64()}


def _card_selected(r: Reader) -> Dict[str, Any]:
    return {"cards": [r.loc_info() for _ in range(r.count())]}


def _random_selected(r: Reader) -> Dict[str, Any]:
    p = r.u8()
    return {"player": p, "cards": [r.loc_info() for _ in range(r.count())]}


def _start(r: Reader) -> Dict[str, Any]:
    # MSG_START is produced by servers, not by the core; accept any payload.
    r.pos = len(r.buf)
    return {}


DECODERS: Dict[int, Callable[[Reader], Dict[str, Any]]] = {
    K.MSG_SELECT_IDLECMD: _idlecmd,
    K.MSG_SELECT_BATTLECMD: _battlecmd,
    K.MSG_SELECT_EFFECTYN: _effectyn,
    K.MSG_SELECT_YESNO: _yesno,
    K.MSG_SELECT_OPTION: _option,
    K.MSG_SELECT_CARD: _select_card,
    K.MSG_SELECT_TRIBUTE: _select_tribute,
    K.MSG_SELECT_CHAIN: _select_chain,
    K.MSG_SELECT_PLACE: _select_place,
    K.MSG_SELECT_DISFIELD: _select_place,
    K.MSG_SELECT_POSITION: _select_position,
    K.MSG_SORT_CHAIN: _sort,
    K.MSG_SORT_CARD: _sort,
    K.MSG_SELECT_COUNTER: _select_counter,
    K.MSG_SELECT_SUM: _select_sum,
    K.MSG_SELECT_UNSELECT_CARD: _select_unselect,
    K.MSG_ANNOUNCE_RACE: _announce_race,
    K.MSG_ANNOUNCE_ATTRIB: _announce_attrib,
    K.MSG_ANNOUNCE_CARD: _announce_card,
    K.MSG_ANNOUNCE_NUMBER: _announce_number,
    K.MSG_ROCK_PAPER_SCISSORS: _rps,
    K.MSG_HINT: _hint,
    K.MSG_WIN: _win,
    K.MSG_NEW_TURN: _new_turn,
    K.MSG_NEW_PHASE: _new_phase,
    K.MSG_MOVE: _move,
    K.MSG_POS_CHANGE: _pos_change,
    K.MSG_SET: _card_at,
    K.MSG_SWAP: _swap,
    K.MSG_SUMMONING: _card_at,
    K.MSG_SUMMONED: _empty,
    K.MSG_SPSUMMONING: _card_at,
    K.MSG_SPSUMMONED: _empty,
    K.MSG_FLIPSUMMONING: _card_at,
    K.MSG_FLIPSUMMONED: _empty,
    K.MSG_CHAINING: _chaining,
    K.MSG_CHAINED: _chain_count,
    K.MSG_CHAIN_SOLVING: _chain_count,
    K.MSG_CHAIN_SOLVED: _chain_count,
    K.MSG_CHAIN_END: _empty,
    K.MSG_CHAIN_NEGATED: _chain_count,
    K.MSG_CHAIN_DISABLED: _chain_count,
    K.MSG_DRAW: _draw,
    K.MSG_DAMAGE: _player_amount,
    K.MSG_RECOVER: _player_amount,
    K.MSG_LPUPDATE: _player_amount,
    K.MSG_PAY_LPCOST: _player_amount,
    K.MSG_EQUIP: _two_locs,
    K.MSG_CARD_TARGET: _two_locs,
    K.MSG_CANCEL_TARGET: _two_locs,
    K.MSG_BECOME_TARGET: _become_target,
    K.MSG_ADD_COUNTER: _counter,
    K.MSG_REMOVE_COUNTER: _counter,
    K.MSG_ATTACK: _attack,
    K.MSG_BATTLE: _battle,
    K.MSG_ATTACK_DISABLED: _empty,
    K.MSG_DAMAGE_STEP_START: _empty,
    K.MSG_DAMAGE_STEP_END: _empty,
    K.MSG_TOSS_COIN: _coin_dice,
    K.MSG_TOSS_DICE: _coin_dice,
    K.MSG_CONFIRM_CARDS: _confirm_cards,
    K.MSG_CONFIRM_DECKTOP: _confirm_top,
    K.MSG_CONFIRM_EXTRATOP: _confirm_top,
    K.MSG_SHUFFLE_HAND: _shuffle_hand,
    K.MSG_SHUFFLE_EXTRA: _shuffle_hand,
    K.MSG_SHUFFLE_DECK: _player_only,
    K.MSG_REVERSE_DECK: _empty,
    K.MSG_DECK_TOP: _deck_top,
    K.MSG_CARD_HINT: _card_hint,
    K.MSG_FIELD_DISABLED: _field_disabled,
    K.MSG_SHUFFLE_SET_CARD: _shuffle_set,
    K.MSG_HAND_RES: _hand_res,
    K.MSG_PLAYER_HINT: _player_hint,
    K.MSG_CARD_SELECTED: _card_selected,
    K.MSG_RANDOM_SELECTED: _random_selected,
    K.MSG_RETRY: _empty,
    K.MSG_WAITING: _empty,
    K.MSG_START: _start,
}

TYPE_NAMES = {
    K.MSG_SELECT_IDLECMD: "idle", K.MSG_SELECT_BATTLECMD: "battle", K.MSG_SELECT_EFFECTYN: "effect_yn",
    K.MSG_SELECT_YESNO: "yes_no", K.MSG_SELECT_OPTION: "option", K.MSG_SELECT_CARD: "select_card",
    K.MSG_SELECT_TRIBUTE: "select_tribute", K.MSG_SELECT_CHAIN: "select_chain", K.MSG_SELECT_PLACE: "select_place",
    K.MSG_SELECT_DISFIELD: "select_disfield", K.MSG_SELECT_POSITION: "select_position",
    K.MSG_SORT_CHAIN: "sort_chain", K.MSG_SORT_CARD: "sort_card", K.MSG_SELECT_COUNTER: "select_counter",
    K.MSG_SELECT_SUM: "select_sum", K.MSG_SELECT_UNSELECT_CARD: "select_unselect",
    K.MSG_ANNOUNCE_RACE: "announce_race", K.MSG_ANNOUNCE_ATTRIB: "announce_attrib",
    K.MSG_ANNOUNCE_CARD: "announce_card", K.MSG_ANNOUNCE_NUMBER: "announce_number",
    K.MSG_ROCK_PAPER_SCISSORS: "rps", K.MSG_HINT: "hint", K.MSG_WIN: "win", K.MSG_NEW_TURN: "new_turn",
    K.MSG_NEW_PHASE: "new_phase", K.MSG_MOVE: "move", K.MSG_POS_CHANGE: "pos_change", K.MSG_SET: "set",
    K.MSG_SWAP: "swap", K.MSG_SUMMONING: "summoning", K.MSG_SUMMONED: "summoned",
    K.MSG_SPSUMMONING: "spsummoning", K.MSG_SPSUMMONED: "spsummoned", K.MSG_FLIPSUMMONING: "flipsummoning",
    K.MSG_FLIPSUMMONED: "flipsummoned", K.MSG_CHAINING: "chaining", K.MSG_CHAINED: "chained",
    K.MSG_CHAIN_SOLVING: "chain_solving", K.MSG_CHAIN_SOLVED: "chain_solved", K.MSG_CHAIN_END: "chain_end",
    K.MSG_CHAIN_NEGATED: "chain_negated", K.MSG_CHAIN_DISABLED: "chain_disabled", K.MSG_DRAW: "draw",
    K.MSG_DAMAGE: "damage", K.MSG_RECOVER: "recover", K.MSG_LPUPDATE: "lp_update", K.MSG_PAY_LPCOST: "pay_lp_cost",
    K.MSG_EQUIP: "equip", K.MSG_CARD_TARGET: "card_target", K.MSG_CANCEL_TARGET: "cancel_target",
    K.MSG_BECOME_TARGET: "become_target", K.MSG_ADD_COUNTER: "add_counter", K.MSG_REMOVE_COUNTER: "remove_counter",
    K.MSG_ATTACK: "attack", K.MSG_BATTLE: "battle_result", K.MSG_ATTACK_DISABLED: "attack_disabled",
    K.MSG_DAMAGE_STEP_START: "damage_step_start", K.MSG_DAMAGE_STEP_END: "damage_step_end",
    K.MSG_TOSS_COIN: "toss_coin", K.MSG_TOSS_DICE: "toss_dice", K.MSG_CONFIRM_CARDS: "confirm_cards",
    K.MSG_CONFIRM_DECKTOP: "confirm_decktop", K.MSG_CONFIRM_EXTRATOP: "confirm_extratop",
    K.MSG_SHUFFLE_HAND: "shuffle_hand", K.MSG_SHUFFLE_EXTRA: "shuffle_extra", K.MSG_SHUFFLE_DECK: "shuffle_deck",
    K.MSG_REVERSE_DECK: "reverse_deck", K.MSG_DECK_TOP: "deck_top", K.MSG_CARD_HINT: "card_hint",
    K.MSG_FIELD_DISABLED: "field_disabled", K.MSG_SHUFFLE_SET_CARD: "shuffle_set_card", K.MSG_HAND_RES: "hand_res",
    K.MSG_PLAYER_HINT: "player_hint", K.MSG_CARD_SELECTED: "card_selected",
    K.MSG_RANDOM_SELECTED: "random_selected", K.MSG_RETRY: "retry", K.MSG_WAITING: "waiting", K.MSG_START: "start",
}


def decode(raw: bytes, strict: bool = True) -> Dict[str, Any]:
    """Decode one framed message (first byte = message id)."""
    if not raw:
        raise ProtocolError("empty message")
    msg_id = raw[0]
    decoder = DECODERS.get(msg_id)
    if decoder is None:
        return {"type": "raw", "msg": msg_id, "size": len(raw) - 1}
    r = Reader(raw, 1)
    data = decoder(r)
    if strict and r.remaining != 0:
        raise ProtocolError(f"{TYPE_NAMES.get(msg_id, msg_id)}: {r.remaining} unconsumed bytes")
    data["type"] = TYPE_NAMES[msg_id]
    data["msg"] = msg_id
    return data


def decode_all(raws: List[bytes], strict: bool = True) -> List[Dict[str, Any]]:
    return [decode(m, strict) for m in raws]
