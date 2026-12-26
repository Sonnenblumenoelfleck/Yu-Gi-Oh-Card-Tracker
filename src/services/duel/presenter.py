"""What a page shows of an engine duel: the board in the shape of upstream's playtest board, the decisions the engine
asks for as labelled actions, and the log in words.

The engine view (``DuelSession.view``) is already redacted for the seat; nothing here adds information. A page sends
back the ``choice`` of the action it picked (``DuelSession.submit``); for selections of several cards, counters and
declarations it fills in the parts the panel describes. This is the logic the NiceGUI page had, without the web.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from src.services.duel.board_view import (LOC_DECK, LOC_EXTRA, LOC_GRAVE, LOC_HAND, LOC_MZONE, LOC_REMOVED, LOC_SZONE,
                                          CardText, _action_kind, card_id_for, fill_placeholders, log_lines)

POS_FACEDOWN, POS_DEFENSE = 0x2 | 0x8, 0x4 | 0x8
LOC_TEXT = {0x01: "Deck", 0x02: "Hand", 0x04: "Monster Zone", 0x08: "S/T Zone", 0x10: "GY", 0x20: "Banished",
            0x40: "Extra Deck", 0x80: "Xyz material"}
PHASES = {0x01: "DP", 0x02: "SP", 0x04: "MP1", 0x100: "MP2", 0x200: "EP"}
PHASE_NAMES = {"DP": "Draw Phase", "SP": "Standby Phase", "MP1": "Main Phase 1", "BP": "Battle Phase",
               "MP2": "Main Phase 2", "EP": "End Phase"}
RACES = ["Warrior", "Spellcaster", "Fairy", "Fiend", "Zombie", "Machine", "Aqua", "Pyro", "Rock", "Winged Beast",
         "Plant", "Insect", "Thunder", "Dragon", "Beast", "Beast-Warrior", "Dinosaur", "Fish", "Sea Serpent",
         "Reptile", "Psychic", "Divine-Beast", "Creator God", "Wyrm", "Cyberse", "Illusion"]
ATTRIBUTES = ["EARTH", "WATER", "FIRE", "WIND", "LIGHT", "DARK", "DIVINE"]
POSITIONS = ((1, "Face-up Attack"), (4, "Face-up Defense"), (2, "Face-down Attack"), (8, "Face-down Defense (Set)"))
IDLE = (("summonable", "summon", "Normal Summon"), ("spsummonable", "spsummon", "Special Summon"),
        ("activatable", "activate", "Activate"), ("msetable", "mset", "Set monster"),
        ("ssetable", "sset", "Set Spell/Trap"), ("repositionable", "repos", "Change position"))


def phase_of(state: Dict[str, Any]) -> str:
    phase = int(state.get("phase") or 0)
    return PHASES.get(phase, "BP" if phase else "DP")


# ---------------------------------------------------------------- board


def _kind(card: Dict[str, Any]) -> str:
    if card.get("hidden") or not card.get("code"):
        return "hidden"
    return _action_kind(int(card.get("type") or 0), "monster" if int(card.get("type") or 0) & 0x1 else "spell")


def _board_card(card: Dict[str, Any], con: int, loc: int, seq: int, side: Callable[[int], str], text: CardText,
                overlay: Optional[int] = None) -> Dict[str, Any]:
    code = int(card.get("code") or 0)
    pos = int(card.get("pos") or 0)
    hidden = bool(card.get("hidden")) or not code
    face_down = hidden or bool(pos & POS_FACEDOWN and loc & (LOC_MZONE | LOC_SZONE))
    monster = bool(int(card.get("type") or 0) & 0x1) and not hidden
    zone = {LOC_DECK: "MAIN_DECK", LOC_HAND: "HAND", LOC_GRAVE: "GY", LOC_REMOVED: "BANISHED", LOC_EXTRA: "EXTRA_DECK"}.get(loc)
    slot: Optional[int] = None
    if loc & LOC_MZONE:
        zone, slot = ("MMZ", seq) if seq < 5 else ("EMZ", seq - 5)
    elif loc & LOC_SZONE:
        zone, slot = ("STZ", seq) if seq < 5 else ("FIELD_ZONE", None)
    if overlay is not None:
        zone, slot = "XYZ_MATERIAL", overlay
    owner = side(int(card.get("owner", con)))
    return {
        "id": card_id_for(con, loc, seq, overlay), "card_id": None if hidden else code,
        "name": None if hidden else text.name(code), "kind": _kind(card), "zone": zone or "HAND", "slot": slot,
        "owner": owner, "controller": side(con), "face_down": face_down,
        "defense_position": bool(pos & POS_DEFENSE) and bool(loc & LOC_MZONE),
        "pendulum": bool(int(card.get("type") or 0) & 0x1000000) and not hidden,
        "atk": card.get("atk") if monster and not face_down and loc & LOC_MZONE else None,
        "defense": card.get("def") if monster and not face_down and loc & LOC_MZONE and not card.get("link") else None,
        "counters": {str(k): int(v) for k, v in (card.get("counters") or {}).items()},
        "materials": [_board_card({"code": m, "type": 0x1}, con, loc, seq, side, text, i)
                      for i, m in enumerate(card.get("overlay") or []) if overlay is None],
    }


def board(view: Dict[str, Any], text: CardText, deck_names: Dict[str, str]) -> Dict[str, Any]:
    """The seat's view in the shape of upstream's playtest board (``Duel``): the seat is p1 and sits at the bottom."""
    state = view.get("state") or {}
    me = int(view.get("engine_player") or 0)

    def side(player: int) -> str:
        return "p1" if player == me else "p2"

    sides: Dict[str, Dict[str, Any]] = {}
    extra_zones: List[Optional[Dict[str, Any]]] = [None, None]
    for player, data in enumerate(state.get("players") or []):
        name = side(player)

        def pile(cards: List[Dict[str, Any]], loc: int) -> List[Dict[str, Any]]:
            return [_board_card(c, player, loc, i, side, text) for i, c in enumerate(cards or [])]

        mzone = data.get("mzone") or []
        szone = data.get("szone") or []
        monsters = [(_board_card(c, player, LOC_MZONE, i, side, text) if c else None) for i, c in enumerate(mzone[:5])]
        for seq in (5, 6):
            c = mzone[seq] if len(mzone) > seq else None
            if c:
                left = (seq == 5) == (player == me)  # seq 5 is the left one from its controller's side: mirrored for the other
                card = _board_card(c, player, LOC_MZONE, seq, side, text)
                card["slot"] = 0 if left else 1
                extra_zones[0 if left else 1] = card
        spells = [(_board_card(c, player, LOC_SZONE, i, side, text) if c else None) for i, c in enumerate(szone[:5])]
        spells += [None] * (5 - len(spells))
        for seq in (6, 7):  # separate Pendulum Zones (older Master Rules), shown in the first and the last column
            column = 0 if seq == 6 else 4
            if len(szone) > seq and szone[seq] and spells[column] is None:
                spells[column] = _board_card(szone[seq], player, LOC_SZONE, seq, side, text)
                spells[column]["zone"], spells[column]["slot"] = "STZ", column
        sides[name] = {
            "deck_name": deck_names.get(name), "lp": int(data.get("lp") or 0), "searched": False,
            "hand": pile(data.get("hand"), LOC_HAND),
            "monsters": monsters + [None] * (5 - len(monsters)),
            "spells": spells,
            "field": _board_card(szone[5], player, LOC_SZONE, 5, side, text) if len(szone) > 5 and szone[5] else None,
            "deck": [{"id": f"e{player}-1-{i}", "card_id": None, "name": None, "kind": "hidden", "zone": "MAIN_DECK",
                      "slot": None, "owner": name, "controller": name, "face_down": True, "defense_position": False,
                      "pendulum": False, "atk": None, "defense": None, "counters": {}, "materials": []}
                     for i in range(int(data.get("deck_count") or 0))],
            "extra": pile(data.get("extra"), LOC_EXTRA),
            "grave": list(reversed(pile(data.get("grave"), LOC_GRAVE))),  # the newest on top
            "banished": list(reversed(pile(data.get("removed"), LOC_REMOVED))),
        }
    phase = phase_of(state)
    return {"id": str(view.get("id") or ""), "version": len(view.get("log") or []),
            "setup": {"you": {"filename": f"{deck_names.get('p1') or 'deck'}.ydk", "folder": "main"}, "first": "p1", "view": "p1"}, "seed": "",
            "view": "p1", "turn": int(state.get("turn") or 0), "active": side(int(state.get("turn_player") or 0)),
            "phase": phase, "can_undo": False, "can_redo": False, "coin": None, "die": None, "extra_zones": extra_zones,
            "p1": sides.get("p1") or _empty("p1"), "p2": sides.get("p2") or _empty("p2"), "revealed": None, "log": []}


def _empty(name: str) -> Dict[str, Any]:
    return {"deck_name": None, "lp": 0, "searched": False, "hand": [], "monsters": [None] * 5, "spells": [None] * 5,
            "field": None, "deck": [], "extra": [], "grave": [], "banished": []}


# ---------------------------------------------------------------- the panel


class Labels:
    def __init__(self, text: CardText, me: int):
        self.text, self.me = text, me

    def card(self, ref: Dict[str, Any]) -> str:
        code = int(ref.get("code") or 0)
        name = self.text.name(code) if code else "Face-down card"
        loc = LOC_TEXT.get(int(ref.get("loc") or 0) & 0x7F, "")
        whose = ""
        if "con" in ref:
            whose = "your " if ref["con"] == self.me else "opponent's "
        return f"{name} ({whose}{loc})" if loc else name


def _ref(ref: Dict[str, Any]) -> Optional[str]:
    if "con" in ref and "loc" in ref and "seq" in ref:
        return card_id_for(int(ref["con"]), int(ref["loc"]), int(ref["seq"]))
    return None


def _action(label: str, choice: Dict[str, Any], primary: bool = False, card: Optional[Dict[str, Any]] = None,
            danger: bool = False) -> Dict[str, Any]:
    return {"label": label, "choice": choice, "primary": primary, "danger": danger,
            "card": _ref(card) if card else None}


def prompt_panel(prompt: Dict[str, Any], labels: Labels) -> Dict[str, Any]:
    """A decision of the engine as a title, actions with their choices, and for some kinds a form."""
    t = prompt["type"]
    hint = prompt.get("hint_text") or ""
    out: Dict[str, Any] = {"type": t, "seq": prompt["seq"], "title": "", "actions": [], "pick": None, "counters": None,
                           "announce_card": False}
    acts: List[Dict[str, Any]] = out["actions"]
    if t == "idle":
        out["title"] = "Your move: choose an action, or a card on the board"
        for key, action, verb in IDLE:
            for i, c in enumerate(prompt.get(key) or []):
                label = f"{verb}: {labels.card(c)}"
                if action == "activate" and c.get("desc_text"):
                    label += f" – {c['desc_text']}"
                if action == "spsummon" and c.get("loc") == 0x08:
                    label = f"Pendulum Summon (scale {labels.text.name(int(c['code']))})"
                acts.append(_action(label, {"action": action, "index": i}, card=c))
        if prompt.get("can_battle"):
            acts.append(_action("Battle Phase", {"action": "battle"}, danger=True))
        if prompt.get("can_end"):
            acts.append(_action("End Turn", {"action": "end"}, primary=True))
        if prompt.get("can_shuffle"):
            acts.append(_action("Shuffle hand", {"action": "shuffle"}))
    elif t == "battle":
        out["title"] = "Battle Phase: attack or go on"
        for i, c in enumerate(prompt.get("attackable") or []):
            acts.append(_action(f"Attack with {labels.card(c)}" + (" (direct possible)" if c.get("direct") else ""),
                                {"action": "attack", "index": i}, primary=True, card=c, danger=True))
        for i, c in enumerate(prompt.get("activatable") or []):
            acts.append(_action(f"Activate {labels.card(c)}" + (f" – {c['desc_text']}" if c.get("desc_text") else ""),
                                {"action": "activate", "index": i}, card=c))
        if prompt.get("can_main2"):
            acts.append(_action("Main Phase 2", {"action": "main2"}))
        if prompt.get("can_end"):
            acts.append(_action("End Turn", {"action": "end"}, primary=True))
    elif t in ("effect_yn", "yes_no"):
        what = prompt.get("desc_text") or hint or "Use this effect?"
        card = prompt.get("card") if t == "effect_yn" else None
        if card:
            raw = prompt.get("desc_text") or hint or ""
            what = fill_placeholders(what, [labels.text.name(int(card.get("code") or 0)), LOC_TEXT.get(int(card.get("loc") or 0) & 0x7F, "")])
            if "%" not in raw and card.get("code"):
                what = f"{labels.card(card)}: {what}"
        else:
            what = fill_placeholders(what, [])
        out["title"] = what
        acts += [_action("Yes", {"yes": True}, primary=True, card=card), _action("No", {"yes": False})]
    elif t == "option":
        out["title"] = hint or "Choose an option"
        for i, text in enumerate(prompt.get("option_texts") or []):
            acts.append(_action(text or f"Option {i + 1}", {"index": i}, primary=i == 0))
    elif t in ("select_card", "select_tribute", "select_sum"):
        lo, hi = prompt.get("min", 1), prompt.get("max", 1)
        rule = f"select {lo}" + (f" to {hi}" if hi != lo else "")
        if t == "select_tribute":
            rule = f"tribute value {lo}"
        if t == "select_sum":
            rule = f"total {'exactly' if prompt.get('exact') else 'at least'} {prompt.get('acc')}"
        out["title"] = f"{hint or 'Select cards'} ({rule})"
        out["pick"] = {"cards": [{"index": i, "label": labels.card(c), "card": _ref(c)} for i, c in enumerate(prompt.get("cards") or [])],
                       "min": int(lo), "max": int(hi if t != "select_sum" else len(prompt.get("cards") or [])), "rule": rule}
        if prompt.get("cancelable"):
            acts.append(_action("Cancel", {"cancel": True}))
    elif t == "select_unselect":
        out["title"] = hint or f"Select cards ({prompt.get('min')} to {prompt.get('max')})"
        for i, c in enumerate(prompt.get("cards") or []):
            acts.append(_action(labels.card(c), {"index": i}, card=c))
        offset = len(prompt.get("cards") or [])
        for j, c in enumerate(prompt.get("unselect") or []):
            acts.append(_action(f"✓ {labels.card(c)} (take back)", {"index": offset + j}, card=c))
        if prompt.get("finishable"):
            acts.append(_action("Finish the selection", {"finish": True}, primary=True))
        if prompt.get("cancelable"):
            acts.append(_action("Cancel", {"cancel": True}))
    elif t == "select_chain":
        out["title"] = hint or ("You must activate an effect" if prompt.get("forced") else "Respond with a chain?")
        for i, c in enumerate(prompt.get("chains") or []):
            acts.append(_action(f"Activate {labels.card(c)}" + (f" – {c['desc_text']}" if c.get("desc_text") else ""),
                                {"index": i}, primary=True, card=c))
        if not prompt.get("forced"):
            acts.append(_action("Pass (no response)", {"pass": True}))
    elif t in ("select_place", "select_disfield"):
        need = max(1, int(prompt.get("count") or 1))
        out["title"] = hint or f"Choose {need} zone{'s' if need > 1 else ''}"
        places = prompt.get("places") or []
        if need == 1:
            for player, loc, seq in places:
                whose = "Your" if player == labels.me else "Opponent's"
                zone = ("Monster Zone" if seq < 5 else "Extra Monster Zone") if loc == 0x04 else \
                    ("S/T Zone" if seq < 5 else ("Field Zone" if seq == 5 else "Pendulum Zone"))
                acts.append(_action(f"{whose} {zone}{f' {seq + 1}' if seq < 5 else ''}", {"places": [[player, loc, seq]]}))
        else:
            acts.append(_action("Use the first free zones", {"places": places[:need]}, primary=True))
    elif t == "select_position":
        out["title"] = f"Choose a battle position for {labels.text.name(int(prompt.get('code') or 0))}"
        for bit, label in POSITIONS:
            if int(prompt.get("positions") or 0) & bit:
                acts.append(_action(label, {"position": bit}, primary=bit == 1))
    elif t in ("sort_card", "sort_chain"):
        cards = prompt.get("cards") or []
        out["title"] = (hint or "Order these cards") + ": " + ", ".join(labels.card(c) for c in cards)
        acts.append(_action("Keep this order", {"order": list(range(len(cards)))}, primary=True))
        acts.append(_action("Reverse the order", {"order": list(reversed(range(len(cards))))}))
    elif t == "select_counter":
        out["title"] = f"Remove {prompt.get('count')} counter(s)"
        out["counters"] = {"count": int(prompt.get("count") or 0),
                           "cards": [{"label": labels.card(c), "has": int(c.get("counters") or 0)} for c in prompt.get("cards") or []]}
    elif t in ("announce_race", "announce_attrib"):
        names = RACES if t == "announce_race" else ATTRIBUTES
        count = int(prompt.get("count") or 1)
        out["title"] = hint or f"Declare {count}"
        offered = [1 << b for b in range(len(names)) if int(prompt.get("available") or 0) & (1 << b)]
        if count == 1:
            acts += [_action(names[value.bit_length() - 1], {"value": value}) for value in offered]
        else:
            acts.append(_action("Declare the first ones offered", {"value": sum(offered[:count])}, primary=True))
    elif t == "announce_card":
        out["title"] = hint or "Declare a card name"
        out["announce_card"] = True
    elif t == "announce_number":
        out["title"] = hint or "Declare a number"
        acts += [_action(str(n), {"index": i}) for i, n in enumerate(prompt.get("numbers") or [])]
    elif t == "rps":
        out["title"] = "Rock, paper, scissors"
        acts += [_action(label, {"value": value}) for value, label in ((2, "Rock"), (3, "Paper"), (1, "Scissors"))]
    else:
        out["title"] = f"This decision ({t}) cannot be shown"
    return out


def panel(session: Any, seat: int, text: CardText, now: Optional[float] = None) -> Dict[str, Any]:
    """The head of the duel and, if this seat must decide, the decision."""
    view = session.view(seat)
    state = view.get("state") or {}
    me = int(view.get("engine_player") or 0)
    labels = Labels(text, me)
    now = time.time() if now is None else now
    timers = []
    for s in session.seats:
        if s.time_left is not None:
            left = float(s.time_left)
            if view.get("waiting_for") == s.index and getattr(session, "prompt_since", None):
                left -= now - session.prompt_since
            timers.append({"seat": s.index, "name": s.name, "seconds": max(0, int(left))})
    # Only a seat whose grace time runs (as check_timers counts it); one that has not asked yet is not "gone".
    disconnected = [s.name for s in session.seats
                    if s.kind == "human" and session.mode == "multiplayer" and s.connections <= 0 and s.disconnected_at]
    chain = [{"label": text.name(int(c.get("code") or 0)), "mine": c.get("con") == me, "text": c.get("desc_text") or ""}
             for c in state.get("chain") or []]
    out: Dict[str, Any] = {
        "status": session.status, "format": session.format.label, "turn": int(state.get("turn") or 0),
        "my_turn": state.get("turn_player") == me, "phase": PHASE_NAMES.get(phase_of(state), "") if state else "",
        "seat": seat, "seats": [s.public() for s in session.seats], "timers": timers, "disconnected": disconnected,
        "disconnect_grace": int(getattr(session, "disconnect_grace", 0) or 0), "chain": chain, "result": None,
        "error": session.error if session.status == "error" else None, "waiting_for": None, "prompt": None,
    }
    if session.status == "finished":
        res = session.result or {}
        winner = res.get("winner_seat")
        out["result"] = {"winner_seat": winner, "winner": None if winner is None else session.seats[winner].name,
                         "reason": res.get("reason_text", ""), "turns": res.get("turns")}
        return out
    prompt = view.get("prompt")
    if prompt is None:
        waiting = view.get("waiting_for")
        out["waiting_for"] = None if waiting is None else session.seats[waiting].name
        return out
    out["prompt"] = prompt_panel(prompt, labels)
    return out


def log(view: Dict[str, Any], text: CardText, names: Dict[int, str]) -> List[Dict[str, Any]]:
    """The duel in words, the newest first: ``text``, ``turn`` (``T3``) and who did it (``p1`` is the seat, ``p2`` the other)."""
    return [{"text": str(line.get("message", "")), "turn": str(line.get("turn_label") or ""), "actor": line.get("actor")}
            for line in log_lines(view.get("log") or [], int(view.get("engine_player") or 0), text, names)]
