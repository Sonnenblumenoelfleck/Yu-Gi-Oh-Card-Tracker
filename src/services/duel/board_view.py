"""Convert a seat's redacted engine view into the upstream /playtest board payload.

The upstream visual board (``playtest_board_assets.py``) renders a payload produced by
``serialize_playtest_state``. Engine duels reuse that renderer unchanged: this module
produces the same payload shape from engine state, plus an ``engine`` block (legal cards,
selectable zones, chain) that the engine-mode adapter uses for highlighting.

Only already-redacted data is used here; hidden cards arrive with ``code == 0``.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional, Tuple

LOC_DECK, LOC_HAND, LOC_MZONE, LOC_SZONE, LOC_GRAVE, LOC_REMOVED, LOC_EXTRA, LOC_OVERLAY = (
    0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80)
POS_FU_ATK, POS_FD_ATK, POS_FU_DEF, POS_FD_DEF = 1, 2, 4, 8
TYPE_MONSTER, TYPE_SPELL, TYPE_TRAP, TYPE_NORMAL, TYPE_FUSION, TYPE_RITUAL = 0x1, 0x2, 0x4, 0x10, 0x40, 0x80
TYPE_SYNCHRO, TYPE_TOKEN, TYPE_XYZ, TYPE_PENDULUM, TYPE_LINK = 0x2000, 0x4000, 0x800000, 0x1000000, 0x4000000
TYPE_FIELD = 0x80000
PHASES = {0x01: "DP", 0x02: "SP", 0x04: "MP1", 0x08: "BP", 0x10: "BP", 0x20: "BP", 0x40: "BP", 0x80: "BP",
          0x100: "MP2", 0x200: "EP"}
PHASE_ORDER = ["DP", "SP", "MP1", "BP", "MP2", "EP"]
PHASE_LABELS = {"DP": "DP", "SP": "SP", "MP1": "M1", "BP": "BP", "MP2": "M2", "EP": "EP"}
PHASE_NAMES = {"DP": "Draw Phase", "SP": "Standby Phase", "MP1": "Main Phase 1", "BP": "Battle Phase",
               "MP2": "Main Phase 2", "EP": "End Phase"}
ATTRIBUTES = {1: "EARTH", 2: "WATER", 4: "FIRE", 8: "WIND", 16: "LIGHT", 32: "DARK", 64: "DIVINE"}
LOCATION_LABELS = {LOC_DECK: "Deck", LOC_HAND: "hand", LOC_MZONE: "Monster Zone", LOC_SZONE: "Spell & Trap Zone",
                   LOC_GRAVE: "GY", LOC_REMOVED: "banishment", LOC_EXTRA: "Extra Deck", LOC_OVERLAY: "Xyz material"}


class CardText:
    """Localized display data for engine codes (OpenYuGi database first, engine database second)."""

    def __init__(self, api_lookup: Callable[[int], Any], engine_lookup: Callable[[int], Any],
                 images_dir: str = os.path.join("data", "images"), image_url: Optional[Callable[[int], str]] = None):
        self.api_lookup, self.engine_lookup, self.images_dir = api_lookup, engine_lookup, images_dir
        self.image_url = image_url or (lambda cid: f"/images/{cid}.jpg")
        self._cache: Dict[int, Dict[str, Any]] = {}

    def info(self, code: int) -> Dict[str, Any]:
        if code in self._cache:
            return self._cache[code]
        api = None
        try:
            api = self.api_lookup(code) if code else None
        except Exception:
            api = None
        eng = self.engine_lookup(code) if code else None
        d = {
            "name": getattr(api, "name", None) or getattr(eng, "name", None) or (f"#{code}" if code else "Card"),
            "desc": getattr(api, "desc", None) or getattr(eng, "desc", None) or "",
            "api_type": getattr(api, "type", None) or "",
            "race": getattr(api, "race", None),
            "frame_type": getattr(api, "frameType", None),
            "typeline": getattr(api, "typeline", None),
            "img": None,
        }
        for cid in (code, getattr(api, "id", None)):
            if cid and os.path.exists(os.path.join(self.images_dir, f"{cid}.jpg")):
                d["img"] = self.image_url(int(cid))
                break
        self._cache[code] = d
        return d

    def name(self, code: int) -> str:
        return self.info(code)["name"] if code else "a hidden card"


def fill_placeholders(text: str, values) -> str:
    """Fill EDOPro string placeholders (%ls, %d, %s) in order; drop unused ones."""
    import re as _re
    vals = list(values)

    def repl(_m):
        return str(vals.pop(0)) if vals else ""
    return _re.sub(r"%l?[sd]", repl, text or "")


def card_id_for(con: int, loc: int, seq: int, overlay: Optional[int] = None) -> str:
    base = f"e{con}-{loc}-{seq}"
    return base if overlay is None else f"{base}-o{overlay}"


def _action_kind(ctype: int, kind: str) -> str:
    """Card kind as the upstream board's context menu classifies it."""
    if ctype & TYPE_TOKEN:
        return "token"
    if ctype & TYPE_SPELL:
        return "field_spell" if ctype & TYPE_FIELD else "spell"
    if ctype & TYPE_TRAP:
        return "trap"
    if ctype & (TYPE_FUSION | TYPE_SYNCHRO | TYPE_XYZ | TYPE_LINK):
        return "extra_monster"
    return "monster"


def _frame(ctype: int) -> Tuple[str, str]:
    if ctype & TYPE_TOKEN:
        return "token", "token"
    if ctype & TYPE_SPELL:
        return "spell", "spell"
    if ctype & TYPE_TRAP:
        return "trap", "trap"
    for bit, name in ((TYPE_LINK, "link"), (TYPE_XYZ, "xyz"), (TYPE_SYNCHRO, "synchro"), (TYPE_FUSION, "fusion"),
                      (TYPE_RITUAL, "ritual")):
        if ctype & bit:
            return name, "monster"
    if ctype & TYPE_NORMAL:
        return "normal", "monster"
    return "effect", "monster"


def _position_name(pos: int, loc: int) -> str:
    if loc & LOC_SZONE:
        return "FACE_DOWN_ST" if pos & (POS_FD_ATK | POS_FD_DEF) else "ATK"
    names = {POS_FU_ATK: "ATK", POS_FU_DEF: "DEF", POS_FD_ATK: "FACE_DOWN_ATK", POS_FD_DEF: "FACE_DOWN_DEF"}
    return names.get(pos, "ATK")


class BoardBuilder:
    def __init__(self, text: CardText, side_names: Dict[str, str]):
        self.text = text
        self.side_names = side_names

    def side(self, con: int, me: int) -> str:
        return "p1" if con == me else "p2"

    def _card(self, c: Dict[str, Any], me: int, zone: str, slot: Optional[int]) -> Dict[str, Any]:
        con, loc, seq = c.get("con", 0), c.get("loc", 0), c.get("seq", 0)
        cid = card_id_for(con, loc, seq)
        pos = c.get("pos", POS_FD_DEF)
        hidden = bool(c.get("hidden")) or not c.get("code")
        face_down = bool(pos & (POS_FD_ATK | POS_FD_DEF)) if loc & (LOC_MZONE | LOC_SZONE | LOC_REMOVED) else False
        controller = self.side(con, me)
        base = {
            "id": cid, "owner": self.side(c.get("owner", con), me), "controller": controller, "zone": zone,
            "slot_index": slot, "position": _position_name(pos, loc),
            "is_def": bool(pos & (POS_FU_DEF | POS_FD_DEF)) and bool(loc & LOC_MZONE),
            "xyz_count": len(c.get("overlay") or []) or c.get("overlay_count", 0),
            "counters": {f"Counter {k}": v for k, v in (c.get("counters") or {}).items()},
            "total_counters": sum((c.get("counters") or {}).values()),
        }
        if hidden:
            label = "Hidden card" if loc & (LOC_HAND | LOC_EXTRA | LOC_DECK) else "Face-down card"
            base.update({"card_id": 0, "name": label, "accessible_label": label, "face_down": True, "hidden": True,
                         "is_token": False, "frame": "back", "card_type": "hidden", "api_type": "", "attribute": None,
                         "race": None, "level": None, "linkval": None, "scale": None, "atk": None, "def_": None,
                         "desc": "", "img": None, "fallback_img": None, "xyz_materials": [], "peek": None,
                         "kind": "hidden", "is_pendulum": False, "typeline": None, "img_large": None})
            return base
        code = c["code"]
        info = self.text.info(code)
        ctype = int(c.get("type", 0))
        frame, kind = _frame(ctype)
        is_link = bool(ctype & TYPE_LINK)
        details = {
            "card_id": code, "name": info["name"], "accessible_label": info["name"],
            "is_token": bool(ctype & TYPE_TOKEN),
            "frame": frame, "card_type": "token" if ctype & TYPE_TOKEN else kind,
            "api_type": info["api_type"] or kind.title(), "attribute": ATTRIBUTES.get(c.get("attribute", 0)),
            "race": info["race"], "level": c.get("rank") or c.get("level") or None,
            "linkval": c.get("link") if is_link else None,
            "scale": c.get("lscale") if ctype & TYPE_PENDULUM else None,
            "atk": c.get("atk") if kind == "monster" else None,
            "def_": (None if is_link else c.get("def")) if kind == "monster" else None,
            "desc": info["desc"], "img": info["img"], "fallback_img": None, "img_large": None,
            "kind": _action_kind(ctype, kind), "is_pendulum": bool(ctype & TYPE_PENDULUM),
            "typeline": info.get("typeline"),
            "xyz_materials": [self._material(m, con, loc, seq, i) for i, m in enumerate(c.get("overlay") or [])],
        }
        if face_down and con == me:
            # own face-down card: board shows the back; the inspector may peek
            base.update({"card_id": 0, "name": "Face-down card", "accessible_label": "Face-down card",
                         "face_down": True, "hidden": True, "is_token": details["is_token"], "frame": "back",
                         "card_type": details["card_type"], "api_type": "", "attribute": None, "race": None,
                         "level": None, "linkval": None, "scale": None, "atk": None, "def_": None, "desc": "",
                         "img": None, "fallback_img": None, "xyz_materials": details["xyz_materials"],
                         "kind": details["kind"], "is_pendulum": details["is_pendulum"], "typeline": None,
                         "img_large": None, "peek": details})
            return base
        base.update(details)
        base.update({"face_down": False, "hidden": False, "peek": None})
        return base

    def _material(self, code: int, con: int, loc: int, seq: int, idx: int) -> Dict[str, Any]:
        info = self.text.info(code)
        return {"id": card_id_for(con, loc, seq, idx), "card_id": code, "name": info["name"], "frame": "effect",
                "img": info["img"], "fallback_img": None, "atk": None, "def_": None}

    def build(self, view: Dict[str, Any], highlights: Optional[Dict[str, Any]] = None,
              log_lines: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        state = view.get("state") or {}
        me = view.get("engine_player")
        me = 0 if me is None else me
        players = state.get("players") or []
        out_players: Dict[str, Any] = {}
        emz: List[Optional[Dict[str, Any]]] = [None, None]
        for con, pdata in enumerate(players):
            side = self.side(con, me)
            mz = pdata.get("mzone") or [None] * 7
            sz = pdata.get("szone") or [None] * 8
            mmz = [self._card(c, me, "MMZ", i) if c else None for i, c in enumerate(mz[:5])]
            for i in (5, 6):
                c = mz[i] if len(mz) > i else None
                if c:
                    # seq 5 is the left EMZ from its controller's view; mirror for the opponent
                    left = (i == 5) == (con == me)
                    emz[0 if left else 1] = self._card(c, me, "EMZ", 0 if left else 1)
            stz = [self._card(c, me, "STZ", i) if c else None for i, c in enumerate(sz[:5])]
            field = self._card(sz[5], me, "FIELD_ZONE", None) if len(sz) > 5 and sz[5] else None
            for i in (6, 7):  # separate Pendulum Zones (older Master Rules) shown in S/T columns 1 and 5
                if len(sz) > i and sz[i] and stz[0 if i == 6 else 4] is None:
                    stz[0 if i == 6 else 4] = self._card(sz[i], me, "STZ", 0 if i == 6 else 4)
            hand = [self._card(c, me, "HAND", None) for c in pdata.get("hand") or []]
            gy = [self._card(c, me, "GY", None) for c in reversed(pdata.get("grave") or [])]
            ban = [self._card(c, me, "BANISHED", None) for c in reversed(pdata.get("removed") or [])]
            extra = [self._card(c, me, "EXTRA_DECK", None) for c in pdata.get("extra") or []]
            out_players[side] = {
                "player_id": side, "deck_name": self.side_names.get(side, side.upper()), "lp": pdata.get("lp", 0),
                "deck_searched": False, "hand": hand, "mmz": mmz, "stz": stz, "field_zone": field,
                "counts": {"main_deck": pdata.get("deck_count", 0), "extra_deck": len(extra), "gy": len(gy),
                           "banished": len(ban), "hand": len(hand)},
                "gy_top": gy[0] if gy else None, "banished_top": ban[0] if ban else None,
                "piles": {"MAIN_DECK": [], "EXTRA_DECK": extra, "GY": gy, "BANISHED": ban},
            }
        for side in ("p1", "p2"):
            out_players.setdefault(side, {"player_id": side, "deck_name": "", "lp": 0, "deck_searched": False,
                                          "hand": [], "mmz": [None] * 5, "stz": [None] * 5, "field_zone": None,
                                          "counts": {"main_deck": 0, "extra_deck": 0, "gy": 0, "banished": 0,
                                                     "hand": 0}, "gy_top": None, "banished_top": None,
                                          "piles": {"MAIN_DECK": [], "EXTRA_DECK": [], "GY": [], "BANISHED": []}})
        turn_player = state.get("turn_player", 0)
        return {
            "turn": state.get("turn", 0), "active_player": self.side(turn_player, me),
            "phase": PHASES.get(state.get("phase", 0), "DP"), "phase_order": PHASE_ORDER,
            "phase_labels": PHASE_LABELS, "phase_names": PHASE_NAMES, "is_solo": False,
            "perspective": "p1", "top_player": "p2", "bottom_player": "p1", "can_undo": False, "can_redo": False,
            "last_coin": None, "last_die": None, "selected_id": (highlights or {}).get("focus"),
            "emz": emz, "players": out_players, "excavated": None, "log": log_lines or [],
            "engine": {"mode": True, **(highlights or {}), "chain": self.chain(state, me)},
        }

    def chain(self, state: Dict[str, Any], me: int) -> List[Dict[str, Any]]:
        out = []
        for i, ch in enumerate(state.get("chain") or []):
            out.append({"link": i + 1, "name": self.text.name(ch.get("code", 0)),
                        "side": self.side(ch.get("con", 0), me),
                        "text": ch.get("desc_text") or ""})
        return out


# ------------------------------------------------------------------ prompt -> highlights
def ref_id(ref: Dict[str, Any]) -> str:
    loc = ref.get("loc", 0)
    if loc & LOC_OVERLAY:
        return card_id_for(ref.get("con", 0), loc & ~LOC_OVERLAY, ref.get("seq", 0), ref.get("pos", 0))
    return card_id_for(ref.get("con", 0), loc, ref.get("seq", 0))


PROMPT_CARD_LISTS = {
    "idle": ("summonable", "spsummonable", "repositionable", "msetable", "ssetable", "activatable"),
    "battle": ("attackable", "activatable"),
    "select_card": ("cards",), "select_tribute": ("cards",), "select_sum": ("cards",),
    "select_unselect": ("cards", "unselect"), "select_chain": ("chains",), "select_counter": ("cards",),
    "sort_card": ("cards",), "sort_chain": ("cards",),
}


def highlights_for(prompt: Optional[Dict[str, Any]], me: int, selected: Optional[List[int]] = None,
                   focus: Optional[str] = None) -> Dict[str, Any]:
    if not prompt:
        return {"legal": [], "selected": [], "zones": [], "focus": focus}
    legal, sel_ids = [], []
    for key in PROMPT_CARD_LISTS.get(prompt["type"], ()):
        for ref in prompt.get(key) or []:
            if isinstance(ref, dict) and "loc" in ref:
                legal.append(ref_id(ref))
    if selected:
        cards = prompt.get("cards") or []
        sel_ids = [ref_id(cards[i]) for i in selected if 0 <= i < len(cards)]
    zones = []
    if prompt["type"] in ("select_place", "select_disfield"):
        for player, loc, seq in prompt.get("places") or []:
            side = "p1" if player == me else "p2"
            if loc == LOC_MZONE:
                if seq < 5:
                    zones.append({"player": side, "zone": "MMZ", "slot": seq})
                else:
                    left = (seq == 5) == (player == me)
                    zones.append({"player": "p1", "zone": "EMZ", "slot": 0 if left else 1,
                                  "engine": [player, loc, seq]})
                    continue
            elif loc == LOC_SZONE:
                if seq < 5:
                    zones.append({"player": side, "zone": "STZ", "slot": seq})
                elif seq == 5:
                    zones.append({"player": side, "zone": "FIELD_ZONE", "slot": None})
                else:
                    zones.append({"player": side, "zone": "STZ", "slot": 0 if seq == 6 else 4})
            zones[-1]["engine"] = [player, loc, seq]
    return {"legal": sorted(set(legal)), "selected": sel_ids, "zones": zones, "focus": focus}


# ------------------------------------------------------------------ log lines
def _who(player: int, me: int, names: Dict[int, str]) -> str:
    return names.get(player, "You" if player == me else "Opponent")


def describe_event(ev: Dict[str, Any], me: int, text: CardText, names: Dict[int, str]) -> Optional[str]:
    t = ev.get("type")
    n = text.name
    if t == "new_turn":
        return f"Turn {ev.get('turn', '')}: {_who(ev['player'], me, names)}"
    if t == "new_phase":
        return {0x01: "Draw Phase", 0x02: "Standby Phase", 0x04: "Main Phase 1", 0x08: "Battle Phase",
                0x100: "Main Phase 2", 0x200: "End Phase"}.get(ev.get("phase"))
    if t == "draw":
        cards = ev.get("cards") or []
        shown = [n(c["code"]) for c in cards if c.get("code")]
        who = _who(ev["player"], me, names)
        return f"{who} drew {len(cards)} card(s)" + (f": {', '.join(shown)}" if shown else "")
    if t in ("summoning", "spsummoning", "flipsummoning"):
        verb = {"summoning": "Normal/Tribute Summoned", "spsummoning": "Special Summoned",
                "flipsummoning": "Flip Summoned"}[t]
        return f"{_who(ev.get('con', 0), me, names)} {verb} {n(ev.get('code', 0))}"
    if t == "set":
        return f"{_who(ev.get('con', 0), me, names)} Set {n(ev.get('code', 0)) if ev.get('code') else 'a card'}"
    if t == "chaining":
        extra = f" – {ev['desc_text']}" if ev.get("desc_text") else ""
        return f"Chain Link {ev.get('chain_count')}: {_who(ev.get('con', 0), me, names)} activated " \
               f"{n(ev.get('code', 0))}{extra}"
    if t == "chain_solved":
        return f"Chain Link {ev.get('chain_count')} resolved"
    if t in ("chain_negated", "chain_disabled"):
        return f"Chain Link {ev.get('chain_count')} was negated" + (" (activation)" if t == "chain_negated" else "")
    if t == "damage":
        return f"{_who(ev['player'], me, names)} took {ev['amount']} damage"
    if t == "recover":
        return f"{_who(ev['player'], me, names)} gained {ev['amount']} LP"
    if t == "pay_lp_cost":
        return f"{_who(ev['player'], me, names)} paid {ev['amount']} LP"
    if t == "attack":
        a, tg = ev.get("attacker", {}), ev.get("target", {})
        tgt = "directly" if not tg.get("loc") else "a monster"
        return f"{_who(a.get('con', 0), me, names)} attacked {tgt}"
    if t == "battle_result":
        return f"Battle: {ev.get('attacker_atk')} ATK vs " + (
            f"{ev.get('target_atk')} ATK / {ev.get('target_def')} DEF" if ev.get("target", {}).get("loc") else "direct")
    if t == "move":
        dst, src = ev.get("to", {}), ev.get("from", {})
        code = ev.get("code", 0)
        if not code or not dst.get("loc") or not src.get("loc"):
            return None
        reason = ev.get("reason", 0)
        if dst["loc"] & LOC_GRAVE and reason & 0x1:
            return f"{n(code)} was destroyed"
        if dst["loc"] & LOC_REMOVED:
            return f"{n(code)} was banished"
        if dst["loc"] & LOC_HAND and src["loc"] & (LOC_DECK | LOC_GRAVE | LOC_REMOVED):
            return f"{n(code)} was added to the hand from the {LOCATION_LABELS.get(src['loc'], 'field')}"
        if dst["loc"] & LOC_GRAVE and src["loc"] & LOC_HAND and reason & 0x4000:
            return f"{n(code)} was discarded"
        if dst["loc"] & LOC_DECK and src["loc"] & (LOC_MZONE | LOC_SZONE):
            return f"{n(code)} was returned to the Deck"
        return None
    if t == "add_counter":
        return f"{ev.get('count')} counter(s) placed"
    if t == "toss_coin":
        return "Coin toss: " + ", ".join("Heads" if r else "Tails" for r in ev.get("results", []))
    if t == "toss_dice":
        return "Die roll: " + ", ".join(str(r) for r in ev.get("results", []))
    if t == "win":
        return f"Duel over – {_who(ev['player'], me, names) if ev.get('player', 2) < 2 else 'draw'}"
    if t == "rejected":
        return "The engine rejected that choice"
    return None


def log_lines(events: List[Dict[str, Any]], me: int, text: CardText, names: Dict[int, str],
              limit: int = 120) -> List[Dict[str, Any]]:
    out = []
    turn = 0
    for ev in events:
        if ev.get("type") == "new_turn":
            turn = ev.get("turn", turn)
        line = describe_event(ev, me, text, names)
        if line:
            actor = None
            for key in ("player", "con"):
                if key in ev and ev[key] in (0, 1):
                    actor = "p1" if ev[key] == me else "p2"
                    break
            out.append({"turn_label": f"T{turn}" if turn else "", "message": line, "actor": actor})
    return list(reversed(out[-limit:]))
