"""Engine-driven duel modes on the /playtest page (automated, solo practice, AI, multiplayer).

The manual sandbox (upstream ``src/ui/playtest.py``) stays untouched and is the
"Manual Playtest" mode. Engine modes reuse the same visual board renderer through
``duel_board_adapter``; every action is an engine prompt answer and is validated by
the duel session and the native engine.
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from nicegui import app, run, ui
from src.ui.components.page_timer import page_timer

from src.core.config import config_manager
from src.services.duel import history as duel_history
from src.services.duel.board_view import (
    BoardBuilder,
    CardText,
    fill_placeholders,
    highlights_for,
    log_lines,
    ref_id,
)
from src.services.duel.decks import DeckList, load_banlist, load_saved_deck, owned_counter, parse_ydk, validate_deck
from src.services.duel.engine_cards import card_index, current_bundle
from src.services.duel.formats import FORMATS, UNSUPPORTED_FORMATS, get_format
from src.services.duel.identity import IdentityResolver
from src.services.duel.manager import Room, duel_manager
from src.services.duel.session import DuelSession, Seat, SessionError
from src.services.ygo_api import ygo_service
from src.ui.components.duel_board_adapter import DUEL_BOARD_CSS, DUEL_BOARD_JS
from src.ui.components.playtest_board_assets import PLAYTEST_BOARD_CSS, PLAYTEST_BOARD_JS
from src.ui.playtest import _list_all_decks_sync, decode_deck_key, encode_deck_key, format_deck_option_label

logger = logging.getLogger(__name__)

MODES = [
    ("manual", "Manual Playtest", "pan_tool"),
    ("auto", "Automated Duel", "gavel"),
    ("solo", "Solo Practice", "science"),
    ("ai", "AI Duel", "smart_toy"),
    ("multiplayer", "Multiplayer", "groups"),
    ("history", "Duel History", "history"),
]
STORE_KEY = "duel_sessions"          # app.storage.user: {mode: {"id": ..., "token": ...}}
ROOM_KEY = "duel_room"               # app.storage.user: {"code": ..., "token": ...}
PHASE_LABEL = {"DP": "Draw Phase", "SP": "Standby Phase", "MP1": "Main Phase 1", "BP": "Battle Phase",
               "MP2": "Main Phase 2", "EP": "End Phase"}
LOC_TEXT = {0x01: "Deck", 0x02: "Hand", 0x04: "Monster Zone", 0x08: "S/T Zone", 0x10: "GY", 0x20: "Banished",
            0x40: "Extra Deck", 0x80: "Xyz material"}
RACES = ["Warrior", "Spellcaster", "Fairy", "Fiend", "Zombie", "Machine", "Aqua", "Pyro", "Rock", "Winged Beast",
         "Plant", "Insect", "Thunder", "Dragon", "Beast", "Beast-Warrior", "Dinosaur", "Fish", "Sea Serpent",
         "Reptile", "Psychic", "Divine-Beast", "Creator God", "Wyrm", "Cyberse", "Illusion"]
ATTRS = ["EARTH", "WATER", "FIRE", "WIND", "LIGHT", "DARK", "DIVINE"]


def add_board_assets() -> None:
    """Board renderer + engine adapter. Must run while the page is first built (not after load)."""
    ui.add_head_html(PLAYTEST_BOARD_CSS)
    ui.add_head_html(DUEL_BOARD_CSS)
    ui.add_body_html(PLAYTEST_BOARD_JS)
    ui.add_body_html(DUEL_BOARD_JS)


def mode_tabs(current: str) -> None:
    with ui.row().classes("w-full items-center gap-1.5 flex-wrap mb-1"):
        for key, label, icon in MODES:
            active = key == current
            ui.button(label, icon=icon, on_click=lambda _=None, k=key: ui.navigate.to(
                "/playtest" if k == "manual" else f"/playtest?mode={k}")).props(
                ("dense no-caps color=secondary" if active else "dense outline no-caps color=white")).classes(
                "oy-subnav-btn" + (" btn-accent" if active else ""))


def _lang() -> str:
    return (config_manager.get_language() or "en").lower()


async def _load_cards() -> None:
    try:
        await ygo_service.load_card_database(_lang())
    except Exception as exc:
        logger.warning("duel page could not load card names: %s", exc)


def _api_lookup(code: int):
    try:
        return ygo_service.lookup_card_by_id_or_image(int(code), _lang())
    except Exception:
        return None


async def _download_images(codes: List[int]) -> None:
    from src.services.image_manager import image_manager
    url_map = {}
    for code in set(codes):
        api = _api_lookup(code)
        if api and api.card_images:
            img = next((i for i in api.card_images if i.id == code), api.card_images[0])
            url_map[img.id] = img.image_url_small
    if url_map:
        try:
            await image_manager.download_batch(url_map, concurrency=5)
        except Exception as exc:
            logger.warning("card image download failed: %s", exc)


# ---------------------------------------------------------------- deck preparation
class DeckPreparer:
    def __init__(self, format_key: str, bundle: str):
        self.fmt = get_format(format_key)
        self.index = card_index(bundle, self.fmt.script_set)
        self.resolver = IdentityResolver(self.index, api_lookup=_api_lookup)

    def check(self, deck: DeckList, owned_collection: Optional[str] = None) -> Dict[str, Any]:
        banlist = load_banlist(self.fmt.banlist_prefix)
        owned = None
        if owned_collection:
            from src.core.persistence import persistence
            try:
                coll = persistence.load_collection(owned_collection)
                owned = owned_counter(coll, normalize=lambda cid: getattr(_api_lookup(cid), "id", cid))
            except Exception as exc:
                return {"ok": False, "errors": [f"collection could not be loaded: {exc}"], "warnings": []}
        rep = validate_deck(deck, self.fmt, self.index, self.resolver, banlist=banlist, owned_counts=owned)
        out = rep.to_dict()
        out["deck"] = {"name": deck.name, "main": rep.main, "extra": rep.extra}
        if self.fmt.banlist_prefix and not banlist:
            out["warnings"].append(f"No {self.fmt.banlist_prefix} banlist downloaded yet; banlist not checked "
                                   "(Deck Builder → Banlists).")
        return out


def _deck_options() -> Dict[str, str]:
    return {key: format_deck_option_label(group, fname) for key, group, fname in _list_all_decks_sync()}


def _load_deck_key(key: str) -> DeckList:
    group, fname = decode_deck_key(key)
    return load_saved_deck(fname, group)


def _event_detail(args: Any) -> Dict[str, Any]:
    """NiceGUI passes CustomEvent data as {'detail': {...}} (or the detail itself)."""
    if isinstance(args, dict):
        inner = args.get("detail")
        return inner if isinstance(inner, dict) else args
    return {}


# ---------------------------------------------------------------- duel view (one browser client)
class DuelView:
    """Renders one seat's view of a session and turns clicks into engine choices."""

    def __init__(self, session: DuelSession, seat: int, *, hot_seat: bool = False, image_url=None,
                 on_exit=None):
        self.session = session
        self.seat = seat
        self.hot_seat = hot_seat
        self.on_exit = on_exit
        self.client = ui.context.client
        self.selected: List[int] = []
        self.focus: Optional[str] = None
        self.message: Optional[str] = None
        self.counter_values: Dict[int, int] = {}
        self.announce_search = ""
        self.text = CardText(_api_lookup, session.card_info, image_url=image_url)
        self.listener_key: Optional[int] = None
        self._last_prompt_seq = None
        self._busy = False

    # -- seat handling -------------------------------------------------
    def current_seat(self) -> int:
        if self.hot_seat and self.session.prompt:
            return self.session.seat_of_engine_player(self.session.prompt["player"])
        return self.seat

    def mount(self) -> None:
        self.root = ui.column().classes("w-full max-w-[1580px] gap-2 min-w-0 oy-engine-mode").props(
            'id="oy-playtest-root"')
        self.root.on("duel_card", lambda e: self.on_card(_event_detail(e.args).get("card_id")), args=["detail"])
        self.root.on("duel_zone", lambda e: self.on_zone(_event_detail(e.args)), args=["detail"])
        with self.root:
            self.panel_container = ui.column().classes("w-full gap-2 oy-duel-panel")
            with self.panel_container:
                self.panel()
            ui.element("div").classes("w-full min-w-0").props('id="oy-playtest-board-mount"')
        self.listener_key = self.session.add_listener(self._on_session_update)
        if not self.hot_seat:
            self.session.connect(self.seat)
        self.client.on_disconnect(self._on_disconnect)
        ui.timer(0.1, self.refresh, once=True)
        page_timer(1.0, self._tick)

    def _on_disconnect(self) -> None:
        if self.listener_key:
            self.session.remove_listener(self.listener_key)
            self.listener_key = None
        if not self.hot_seat:
            self.session.disconnect(self.seat)

    def _on_session_update(self, _session) -> None:
        prompt = self.session.prompt
        seq = prompt["seq"] if prompt else None
        if seq != self._last_prompt_seq:
            self._last_prompt_seq = seq
            self.selected, self.counter_values = [], {}
        try:
            with self.root:
                self.refresh()
        except Exception:
            logger.debug("duel view refresh skipped (client gone)")

    def _tick(self) -> None:
        if self.session.time_bank and self.session.status == "active":
            self.panel.refresh()

    # -- rendering ------------------------------------------------------
    def refresh(self) -> None:
        self.panel.refresh()
        self.render_board()

    def render_board(self) -> None:
        seat = self.current_seat()
        view = self.session.view(seat)
        me = view["engine_player"]
        my_prompt = view["prompt"]
        names = {}
        for s in self.session.seats:
            names[self.session.engine_player(s.index)] = "You" if s.index == seat else s.name
        hl = highlights_for(my_prompt, me, self.selected, self.focus)
        lines = log_lines(view["log"], me, self.text, names)
        side_names = {"p1": f"{self.session.seats[seat].name} · {self.session.seats[seat].deck_name}",
                      "p2": f"{self.session.seats[1 - seat].name} · {self.session.seats[1 - seat].deck_name}"}
        payload = BoardBuilder(self.text, side_names).build(view, hl, lines)
        encoded = json.dumps(payload, separators=(",", ":"))
        if self.client.has_socket_connection:  # a page that is being left gets no more drawing calls
            self.client.run_javascript(f"window.OpenYuGiDuel && window.OpenYuGiDuel.render({encoded});")

    def card_label(self, ref: Dict[str, Any]) -> str:
        code = ref.get("code", 0)
        name = self.text.name(code) if code else "Face-down card"
        loc = LOC_TEXT.get(ref.get("loc", 0) & 0x7F, "")
        side = ""
        view_me = self.session.engine_player(self.current_seat())
        if "con" in ref:
            side = "your " if ref["con"] == view_me else "opponent's "
        return f"{name} ({side}{loc})" if loc else name

    @ui.refreshable
    def panel(self) -> None:
        s = self.session
        seat = self.current_seat()
        view = s.view(seat)
        state = view["state"] or {}
        prompt = view["prompt"]
        with ui.card().classes("w-full px-3 py-2"):
            with ui.row().classes("w-full items-center justify-between gap-2 flex-wrap"):
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    ui.label(f"{s.format.label}").classes(
                        "text-xs font-bold px-2 py-0.5 rounded-full bg-purple-500/15 text-purple-200 "
                        "border border-purple-400/40")
                    if state:
                        whose = "Your" if state.get("turn_player") == view["engine_player"] else "Opponent's"
                        phase = {0x01: "DP", 0x02: "SP", 0x04: "MP1", 0x100: "MP2", 0x200: "EP"}.get(
                            state.get("phase", 0), "BP" if state.get("phase", 0) else "")
                        ui.label(f"Turn {state.get('turn', 0)} · {whose} turn · {PHASE_LABEL.get(phase, '')}").classes(
                            "text-sm font-semibold")
                    if self.hot_seat:
                        ui.label(f"Hot seat: {s.seats[seat].name} decides").classes("text-xs oy-text-muted")
                    for st in s.seats:
                        if st.time_left is not None:
                            left = st.time_left
                            if prompt is not None or view["waiting_for"] == st.index:
                                if view["waiting_for"] == st.index and s.prompt_since:
                                    import time as _t
                                    left -= _t.time() - s.prompt_since
                            ui.label(f"⏱ {st.name}: {max(0, int(left))} s").classes("text-xs")
                    for st in s.seats:
                        if st.kind == "human" and not st.public()["connected"] and s.mode == "multiplayer":
                            ui.label(f"{st.name} disconnected – waiting {s.disconnect_grace} s").classes(
                                "text-xs text-amber-300")
                with ui.row().classes("items-center gap-1.5"):
                    if s.status == "active":
                        ui.button("Surrender", icon="flag", on_click=self.surrender).props(
                            "dense outline no-caps color=negative")
                    if self.on_exit:
                        ui.button("New duel" if s.status != "active" else "Leave", icon="logout",
                                  on_click=self.on_exit).props("dense outline no-caps color=white")
            chain = (state.get("chain") or [])
            if chain:
                with ui.element("div").classes("oy-duel-chain mt-1"):
                    for i, ch in enumerate(chain):
                        who = "You" if ch.get("con") == view["engine_player"] else "Opp."
                        ui.html(f"<span>Chain {i + 1}: {self.text.name(ch.get('code', 0))} ({who})"
                                f"{' – ' + ch['desc_text'] if ch.get('desc_text') else ''}</span>")
            if self.message:
                ui.label(self.message).classes("text-sm text-amber-300 mt-1")
            if s.status == "finished":
                res = s.result or {}
                ws = res.get("winner_seat")
                outcome = "Draw" if ws is None else ("You won!" if ws == seat and not self.hot_seat
                                                     else f"{s.seats[ws].name} won")
                ui.label(f"{outcome} – {res.get('reason_text', '')} (turn {res.get('turns', '?')})").classes(
                    "text-lg font-bold mt-1")
                return
            if s.status == "error":
                ui.label(f"The duel stopped: {s.error}").classes("text-negative mt-1")
                return
            if prompt is None:
                waiting = view["waiting_for"]
                if waiting is not None:
                    ui.label(f"Waiting for {s.seats[waiting].name} …").classes("text-sm oy-text-muted mt-1")
                return
            self.render_prompt(prompt)

    def _btn(self, label: str, choice: Dict[str, Any], primary: bool = False, color: str = "secondary"):
        props = f"dense no-caps color={color}" if primary else f"dense outline no-caps color={color}"
        return ui.button(label, on_click=lambda _=None, c=choice: self.answer(c)).props(props)

    def render_prompt(self, p: Dict[str, Any]) -> None:
        t = p["type"]
        hint = p.get("hint_text") or ""
        with ui.column().classes("w-full gap-1.5 mt-1"):
            if t == "idle":
                ui.label("Your move: choose an action (or click a highlighted card)").classes("text-sm font-semibold")
                self._idle_actions(p)
            elif t == "battle":
                ui.label("Battle Phase: attack or continue").classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for i, c in enumerate(p["attackable"]):
                        label = f"Attack with {self.card_label(c)}" + (" (direct possible)" if c.get("direct") else "")
                        self._btn(label, {"action": "attack", "index": i}, primary=True, color="negative")
                    for i, c in enumerate(p["activatable"]):
                        self._btn(f"Activate {self.card_label(c)}" + (f" – {c['desc_text']}" if c.get("desc_text")
                                                                     else ""), {"action": "activate", "index": i})
                    if p["can_main2"]:
                        self._btn("Main Phase 2", {"action": "main2"})
                    if p["can_end"]:
                        self._btn("End Turn", {"action": "end"}, primary=True)
            elif t in ("effect_yn", "yes_no"):
                what = p.get("desc_text") or hint or "Use this effect?"
                if t == "effect_yn" and p.get("card"):
                    c = p["card"]
                    what = fill_placeholders(what, [self.text.name(c.get("code", 0)),
                                                    LOC_TEXT.get(c.get("loc", 0) & 0x7F, "")])
                    if "%" not in (p.get("desc_text") or hint or "") and c.get("code"):
                        what = f"{self.card_label(c)}: {what}"
                else:
                    what = fill_placeholders(what, [])
                ui.label(what).classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5"):
                    self._btn("Yes", {"yes": True}, primary=True)
                    self._btn("No", {"yes": False})
            elif t == "option":
                ui.label(hint or "Choose an option").classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for i, text in enumerate(p.get("option_texts") or []):
                        self._btn(text or f"Option {i + 1}", {"index": i}, primary=(i == 0))
            elif t in ("select_card", "select_tribute", "select_sum"):
                self._multi_select(p, hint)
            elif t == "select_unselect":
                ui.label(hint or f"Select cards ({p['min']}–{p['max']})").classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for i, c in enumerate(p["cards"]):
                        self._btn(self.card_label(c), {"index": i})
                    for j, c in enumerate(p["unselect"]):
                        self._btn(f"✓ {self.card_label(c)} (deselect)", {"index": len(p["cards"]) + j}, color="warning")
                    if p["finishable"]:
                        self._btn("Finish selection", {"finish": True}, primary=True)
                    if p["cancelable"]:
                        self._btn("Cancel", {"cancel": True}, color="white")
            elif t == "select_chain":
                ui.label(hint or ("You must activate an effect" if p["forced"] else "Respond with a chain?")).classes(
                    "text-sm font-semibold")
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for i, c in enumerate(p["chains"]):
                        self._btn(f"Activate {self.card_label(c)}" + (f" – {c['desc_text']}" if c.get("desc_text")
                                                                     else ""), {"index": i}, primary=True)
                    if not p["forced"]:
                        self._btn("Pass (no response)", {"pass": True})
            elif t in ("select_place", "select_disfield"):
                ui.label(hint or f"Choose {max(1, p['count'])} zone(s) – click a highlighted zone").classes(
                    "text-sm font-semibold")
                if max(1, p["count"]) == 1:
                    me = self.session.engine_player(self.current_seat())
                    with ui.row().classes("gap-1.5 flex-wrap"):
                        for player, loc, seq in p["places"]:
                            side = "Your" if player == me else "Opponent's"
                            zone = ("Monster Zone" if seq < 5 else "Extra Monster Zone") if loc == 0x04 else \
                                ("S/T Zone" if seq < 5 else ("Field Zone" if seq == 5 else "Pendulum Zone"))
                            num = f" {seq + 1}" if seq < 5 else ""
                            self._btn(f"{side} {zone}{num}", {"places": [[player, loc, seq]]})
                else:
                    self._btn("Use the first free zones", {"places": p["places"][: p["count"]]}, primary=True)
            elif t == "select_position":
                ui.label(f"Choose a battle position for {self.text.name(p.get('code', 0))}").classes(
                    "text-sm font-semibold")
                with ui.row().classes("gap-1.5"):
                    for bit, label in ((1, "Face-up Attack"), (4, "Face-up Defense"), (2, "Face-down Attack"),
                                       (8, "Face-down Defense (Set)")):
                        if p["positions"] & bit:
                            self._btn(label, {"position": bit}, primary=(bit == 1))
            elif t in ("sort_card", "sort_chain"):
                ui.label(hint or "Order these cards").classes("text-sm font-semibold")
                ui.label(", ".join(self.card_label(c) for c in p["cards"])).classes("text-xs oy-text-muted")
                self._btn("Keep this order", {"order": list(range(len(p["cards"])))}, primary=True)
                self._btn("Reverse order", {"order": list(reversed(range(len(p["cards"]))))})
            elif t == "select_counter":
                ui.label(f"Remove {p['count']} counter(s)").classes("text-sm font-semibold")
                for i, c in enumerate(p["cards"]):
                    ui.number(f"{self.card_label(c)} (has {c['counters']})", value=self.counter_values.get(i, 0),
                              min=0, max=c["counters"], step=1,
                              on_change=lambda e, i=i: self.counter_values.__setitem__(i, int(e.value or 0)))
                ui.button("Confirm", on_click=lambda: self.answer(
                    {"counts": [self.counter_values.get(i, 0) for i in range(len(p["cards"]))]})).props(
                    "dense no-caps color=secondary")
            elif t in ("announce_race", "announce_attrib"):
                names = RACES if t == "announce_race" else ATTRS
                ui.label(hint or f"Declare {p['count']}").classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for b in range(len(names)):
                        if p["available"] & (1 << b) and p["count"] == 1:
                            self._btn(names[b], {"value": 1 << b})
                if p["count"] > 1:
                    chosen = [1 << b for b in range(len(names)) if p["available"] & (1 << b)][: p["count"]]
                    self._btn("Declare the first options", {"value": sum(chosen)}, primary=True)
            elif t == "announce_card":
                ui.label(hint or "Declare a card name").classes("text-sm font-semibold")
                self._announce_card()
            elif t == "announce_number":
                ui.label(hint or "Declare a number").classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for i, n in enumerate(p["numbers"]):
                        self._btn(str(n), {"index": i})
            elif t == "rps":
                ui.label("Rock, paper, scissors").classes("text-sm font-semibold")
                with ui.row().classes("gap-1.5"):
                    for v, label in ((2, "Rock"), (3, "Paper"), (1, "Scissors")):
                        self._btn(label, {"value": v})
            else:
                ui.label(f"Unsupported prompt {t}").classes("text-negative")

    def _idle_actions(self, p: Dict[str, Any]) -> None:
        groups = [("summonable", "summon", "Normal Summon"), ("spsummonable", "spsummon", "Special Summon"),
                  ("activatable", "activate", "Activate"), ("msetable", "mset", "Set monster"),
                  ("ssetable", "sset", "Set Spell/Trap"), ("repositionable", "repos", "Change position")]
        focus_actions, all_actions = [], []
        for key, action, verb in groups:
            for i, c in enumerate(p[key]):
                label = f"{verb}: {self.card_label(c)}"
                if action == "activate" and c.get("desc_text"):
                    label += f" – {c['desc_text']}"
                if action == "spsummon" and c.get("loc") == 0x08:
                    label = f"Pendulum Summon (scale {self.text.name(c['code'])})"
                entry = (label, {"action": action, "index": i})
                all_actions.append(entry)
                if self.focus and ref_id(c) == self.focus:
                    focus_actions.append(entry)
        with ui.row().classes("gap-1.5 flex-wrap"):
            for label, choice in focus_actions:
                self._btn(label, choice, primary=True)
            if p["can_battle"]:
                self._btn("Battle Phase", {"action": "battle"}, color="negative")
            if p["can_end"]:
                self._btn("End Turn", {"action": "end"}, primary=not focus_actions)
            if p["can_shuffle"]:
                self._btn("Shuffle hand", {"action": "shuffle"})
        if all_actions:
            with ui.expansion(f"All available actions ({len(all_actions)})", value=not focus_actions).classes(
                    "w-full text-sm"):
                with ui.row().classes("gap-1.5 flex-wrap"):
                    for label, choice in all_actions:
                        self._btn(label, choice)

    def _multi_select(self, p: Dict[str, Any], hint: str) -> None:
        t = p["type"]
        lo, hi = p.get("min", 1), p.get("max", 1)
        rule = f"select {lo}" + (f"–{hi}" if hi != lo else "")
        if t == "select_tribute":
            rule = f"tribute value {lo}"
        if t == "select_sum":
            rule = f"total {'exactly' if p['exact'] else 'at least'} {p['acc']}"
        ui.label(f"{hint or 'Select cards'} ({rule})").classes("text-sm font-semibold")
        with ui.row().classes("gap-1.5 flex-wrap"):
            for i, c in enumerate(p["cards"]):
                chosen = i in self.selected
                ui.button(("✓ " if chosen else "") + self.card_label(c),
                          on_click=lambda _=None, i=i: self.toggle(i)).props(
                    "dense no-caps " + ("color=warning" if chosen else "outline color=white")).classes(
                    "oy-duel-choice" + (" oy-duel-chosen" if chosen else ""))
        with ui.row().classes("gap-1.5"):
            ui.button(f"Confirm ({len(self.selected)})", on_click=lambda: self.answer(
                {"indices": list(self.selected)})).props("dense no-caps color=secondary")
            if p.get("cancelable"):
                self._btn("Cancel", {"cancel": True}, color="white")

    def _announce_card(self) -> None:
        idx = self.session._cards
        results = []
        q = self.announce_search.strip().casefold()
        if len(q) >= 3:
            for code, c in idx.cards.items():
                if q in c.name.casefold() and c.base_code == code:
                    results.append((c.name, code))
                    if len(results) >= 20:
                        break
        inp = ui.input("Card name (min. 3 letters)", value=self.announce_search).classes("w-72")
        inp.on("keydown.enter", lambda: self._set_search(inp.value))
        ui.button("Search", on_click=lambda: self._set_search(inp.value)).props("dense no-caps outline")
        with ui.row().classes("gap-1.5 flex-wrap"):
            for name, code in sorted(results):
                self._btn(name, {"code": code})

    def _set_search(self, value: str) -> None:
        self.announce_search = value or ""
        self.panel.refresh()

    # -- interaction ----------------------------------------------------
    def toggle(self, i: int) -> None:
        if i in self.selected:
            self.selected.remove(i)
        else:
            self.selected.append(i)
        self.refresh()

    def on_card(self, card_id: Optional[str]) -> None:
        if not card_id:
            return
        p = self.session.view(self.current_seat())["prompt"]
        if p and p["type"] in ("select_card", "select_tribute", "select_sum"):
            for i, c in enumerate(p["cards"]):
                if ref_id(c) == card_id:
                    self.toggle(i)
                    return
        if p and p["type"] == "select_unselect":
            for i, c in enumerate(p["cards"] + p["unselect"]):
                if ref_id(c) == card_id:
                    asyncio.get_running_loop().create_task(self.answer({"index": i}))
                    return
        if p and p["type"] == "select_chain":
            for i, c in enumerate(p["chains"]):
                if ref_id(c) == card_id:
                    asyncio.get_running_loop().create_task(self.answer({"index": i}))
                    return
        if p and p["type"] == "battle":
            for i, c in enumerate(p["attackable"]):
                if ref_id(c) == card_id:
                    asyncio.get_running_loop().create_task(self.answer({"action": "attack", "index": i}))
                    return
        self.focus = None if self.focus == card_id else card_id
        self.refresh()

    def on_zone(self, z: Dict[str, Any]) -> None:
        p = self.session.view(self.current_seat())["prompt"]
        if not p or p["type"] not in ("select_place", "select_disfield"):
            return
        me = self.session.engine_player(self.current_seat())
        for zone in highlights_for(p, me)["zones"]:
            if zone["player"] == z.get("player") and zone["zone"] == z.get("zone") and \
                    (zone["slot"] == z.get("slot") or zone["zone"] == "FIELD_ZONE"):
                if max(1, p["count"]) == 1:
                    asyncio.get_running_loop().create_task(self.answer({"places": [zone["engine"]]}))
                return

    async def answer(self, choice: Dict[str, Any]) -> None:
        p = self.session.prompt
        if not p or self._busy:
            return
        self._busy = True
        self.message = None
        try:
            await self.session.submit(self.current_seat(), p["seq"], choice)
            self.focus = None
        except SessionError as exc:
            self.message = str(exc)
            with self.root:
                self.refresh()
        finally:
            self._busy = False

    async def surrender(self) -> None:
        await self.session.surrender(self.current_seat())


# ---------------------------------------------------------------- page
class DuelPage:
    def __init__(self, mode: str, deck_key: Optional[str] = None):
        self.mode = mode if mode in dict((m[0], m) for m in MODES) else "auto"
        self.initial_deck = deck_key
        self.container = None
        self.report: Dict[str, Any] = {}
        self.bundle = current_bundle()
        st = app.storage.user.get(STORE_KEY) or {}
        self.settings: Dict[str, Any] = {
            "format": "tcg" if self.mode != "solo" else "unrestricted", "first": "me", "seed": "",
            "deck1": deck_key, "deck2": None, "ai_kind": "basic", "owned_only": False, "owned_collection": None,
            "time_bank": 300, "host_name": "Host", "share_decks": [],
            "ydk2": "",
        }
        self.saved = st

    def build(self) -> None:
        add_board_assets()
        mode_tabs(self.mode)
        self.container = ui.column().classes("w-full gap-2")
        with self.container:
            self.render()
        ui.link("Duel engine: source code & licences (AGPL-3.0)", "/duel/licenses").classes("text-xs mt-2")

    def _store_session(self, session: DuelSession, seat: int) -> None:
        st = dict(app.storage.user.get(STORE_KEY) or {})
        st[self.mode] = {"id": session.id, "token": session.seats[seat].token, "seat": seat}
        app.storage.user[STORE_KEY] = st

    def _current_session(self):
        info = (app.storage.user.get(STORE_KEY) or {}).get(self.mode)
        if not info:
            return None, None
        s = duel_manager.get(info.get("id"))
        if s is None:
            return None, None
        seat = s.seat_for_token(info.get("token"))
        if seat is None and self.mode in ("auto", "ai", "solo"):
            seat = s.seats[info.get("seat", 0)]
        return s, seat

    def _forget_session(self) -> None:
        st = dict(app.storage.user.get(STORE_KEY) or {})
        st.pop(self.mode, None)
        app.storage.user[STORE_KEY] = st
        self.container.clear()
        with self.container:
            self.render()

    def render(self) -> None:
        if self.mode == "history":
            self.render_history()
            return
        if not self.bundle:
            self.render_engine_missing()
            return
        if self.mode == "multiplayer":
            MultiplayerHost(self).render()
            return
        s, seat = self._current_session()
        if s is not None and seat is not None:
            view = DuelView(s, seat.index, hot_seat=(self.mode == "auto"), on_exit=self._leave)
            view.mount()
            return
        self.render_setup()

    async def _leave(self) -> None:
        s, seat = self._current_session()
        if s and s.status == "active" and seat:
            await s.surrender(seat.index)
        self._forget_session()

    def render_engine_missing(self) -> None:
        with ui.card().classes("w-full"):
            ui.label("The duel engine is not installed").classes("text-lg font-bold")
            ui.label("Automated duels need the Project Ignis engine, card scripts and card database. Install them in "
                     "Settings → Duel Engine, or run: python -m duel_service.resources install").classes("text-sm")
            ui.button("Open Settings", on_click=lambda: ui.navigate.to("/settings")).props("no-caps color=secondary")

    # -- setup ------------------------------------------------------------
    def render_setup(self) -> None:
        decks = _deck_options()
        explain = {
            "auto": "Two players at this device (hot seat). The engine enforces every rule; the board shows the view "
                    "of whoever must decide.",
            "solo": "Test your deck against a passive opponent: draw opening hands, try combos, inspect chains. "
                    "Restart with a new seed at any time.",
            "ai": "Duel against a computer opponent controlled by the built-in Basic AI.",
        }[self.mode]
        with ui.card().classes("w-full"):
            ui.label(dict((m[0], m[1]) for m in MODES)[self.mode]).classes("text-lg font-bold")
            ui.label(explain).classes("text-sm oy-text-muted")
            if not decks:
                ui.label("No saved decks yet – create one in the Deck Builder first.").classes("text-amber-300")
                return
            with ui.row().classes("w-full gap-3 flex-wrap items-end"):
                fmt_opts = {k: f.label + ("" if f.status == "supported" else f" [{f.status}]")
                            for k, f in FORMATS.items()}
                ui.select(fmt_opts, value=self.settings["format"], label="Format",
                          on_change=lambda e: self.settings.__setitem__("format", e.value)).classes("min-w-[260px]")
                ui.select(decks, value=self.settings["deck1"] if self.settings["deck1"] in decks else None,
                          label="Your deck" if self.mode != "auto" else "Player 1 deck", with_input=True,
                          on_change=lambda e: self.settings.__setitem__("deck1", e.value)).classes("min-w-[240px]")
                if self.mode in ("auto", "ai", "solo"):
                    label = {"auto": "Player 2 deck", "ai": "AI deck", "solo": "Opponent deck"}[self.mode]
                    ui.select(decks, value=self.settings["deck2"], label=label, with_input=True,
                              on_change=lambda e: self.settings.__setitem__("deck2", e.value)).classes("min-w-[240px]")
                ui.select({"me": "I go first" if self.mode != "auto" else "Player 1 first",
                           "opponent": "Opponent first" if self.mode != "auto" else "Player 2 first",
                           "random": "Random"}, value=self.settings["first"], label="Starting player",
                          on_change=lambda e: self.settings.__setitem__("first", e.value)).classes("min-w-[160px]")
                if self.mode in ("solo", "auto", "ai"):
                    ui.input("Seed (empty = random)", value=self.settings["seed"],
                             on_change=lambda e: self.settings.__setitem__("seed", e.value or "")).classes("w-44")
            with ui.row().classes("w-full gap-3 items-center flex-wrap"):
                ui.switch("Only cards I own", value=self.settings["owned_only"],
                          on_change=lambda e: self.settings.__setitem__("owned_only", e.value)).tooltip(
                    "Optional: only allow cards physically owned in the selected collection (off by default)")
                from src.core.persistence import persistence
                colls = persistence.list_collections()
                ui.select(colls, value=self.settings["owned_collection"] or (colls[0] if colls else None),
                          label="Collection for ownership check",
                          on_change=lambda e: self.settings.__setitem__("owned_collection", e.value)).classes(
                    "min-w-[220px]")
            if UNSUPPORTED_FORMATS:
                ui.label("Not supported: " + "; ".join(UNSUPPORTED_FORMATS.values())).classes("text-xs oy-text-muted")
            self.report_area = ui.column().classes("w-full gap-1")
            with ui.row().classes("gap-2 mt-1"):
                ui.button("Check decks", icon="fact_check", on_click=self.check_decks).props("no-caps outline")
                ui.button("Start duel", icon="play_arrow", on_click=self.start).props(
                    "no-caps color=secondary").classes("btn-accent")

    def _decks_for_mode(self) -> List[Optional[str]]:
        return [self.settings["deck1"], self.settings["deck2"]]

    async def check_decks(self) -> Optional[List[Dict[str, Any]]]:
        keys = self._decks_for_mode()
        if not keys[0]:
            ui.notify("Choose your deck", type="warning")
            return None
        prep = DeckPreparer(self.settings["format"], self.bundle)
        reports = []
        for i, key in enumerate(keys):
            if key is None:
                if self.mode == "solo" and i == 1:
                    reports.append({"ok": True, "errors": [], "warnings": [], "deck": {
                        "name": "Passive dummy", "main": [15025844] * 40, "extra": []}})
                    continue
                ui.notify("Choose both decks", type="warning")
                return None
            try:
                deck = await run.io_bound(_load_deck_key, key)
            except Exception as exc:
                reports.append({"ok": False, "errors": [f"deck could not be loaded: {exc}"], "warnings": []})
                continue
            owned = self.settings["owned_collection"] if (self.settings["owned_only"] and i == 0) else None
            reports.append(await run.io_bound(prep.check, deck, owned))
        self.report_area.clear()
        with self.report_area:
            for i, rep in enumerate(reports):
                name = (rep.get("deck") or {}).get("name", f"Deck {i + 1}")
                if rep["ok"]:
                    ui.label(f"✓ {name}: valid ({len(rep['deck']['main'])} main, {len(rep['deck']['extra'])} extra)"
                             ).classes("text-sm text-green-300")
                for e in rep["errors"]:
                    ui.label(f"✗ {name}: {e}").classes("text-sm text-red-300")
                for w in rep.get("warnings", []):
                    ui.label(f"! {name}: {w}").classes("text-xs text-amber-300")
        return reports

    async def start(self) -> None:
        reports = await self.check_decks()
        if not reports or not all(r["ok"] for r in reports):
            ui.notify("Fix the deck problems first", type="negative")
            return
        await _load_cards()
        first = {"me": 0, "opponent": 1, "random": secrets.randbelow(2)}[self.settings["first"]]
        seed = None
        if self.settings["seed"].strip():
            try:
                base = int(self.settings["seed"].strip())
                seed = [base & 0xFFFFFFFFFFFFFFFF or 1, base * 3 + 1, base * 7 + 3, base * 11 + 5]
            except ValueError:
                ui.notify("Seed must be a number", type="warning")
                return
        names = {"auto": ("Player 1", "Player 2"), "solo": ("You", "Dummy"), "ai": ("You", "Basic AI")}[self.mode]
        kind2 = {"auto": "human", "solo": "passive", "ai": self.settings["ai_kind"]}[self.mode]
        seats = [Seat(0, "human", names[0], reports[0]["deck"]["name"]),
                 Seat(1, kind2, names[1], reports[1]["deck"]["name"])]
        try:
            session = await duel_manager.create_session(mode=self.mode, format_key=self.settings["format"],
                                                        seats=seats, decks=[r["deck"] for r in reports],
                                                        first_player=first, seed=seed)
        except SessionError as exc:
            ui.notify(str(exc), type="negative")
            return
        for s in session.seats:
            if s.kind == "human":
                s.auto_pass = True
        codes = [c for r in reports for c in r["deck"]["main"] + r["deck"]["extra"]]
        asyncio.get_running_loop().create_task(_download_images(codes))
        self._store_session(session, 0)
        self.container.clear()
        with self.container:
            self.render()

    # -- history ----------------------------------------------------------
    def render_history(self) -> None:
        rows = duel_history.list_duels(200)
        with ui.card().classes("w-full"):
            ui.label("Completed duels").classes("text-lg font-bold")
            if not rows:
                ui.label("No duels recorded yet.").classes("text-sm oy-text-muted")
                return
            cols = [{"name": k, "label": label, "field": k, "align": "left"} for k, label in (
                ("date", "Date"), ("mode", "Mode"), ("format", "Format"), ("players", "Participants"),
                ("decks", "Decks"), ("winner", "Winner"), ("reason", "Result"), ("turns", "Turns"),
                ("duration", "Duration"), ("versions", "Engine / scripts / DB"))]
            import datetime as dt
            data = []
            for r in rows:
                data.append({
                    "id": r["id"],
                    "date": dt.datetime.fromtimestamp(r.get("ended") or r.get("started") or 0).strftime(
                        "%Y-%m-%d %H:%M"),
                    "mode": r.get("mode"), "format": r.get("format"),
                    "players": " vs ".join(p["name"] for p in r.get("participants", [])),
                    "decks": " vs ".join(p.get("deck") or "?" for p in r.get("participants", [])),
                    "winner": r.get("winner") or "–", "reason": r.get("reason") or "", "turns": r.get("turns"),
                    "duration": f"{int(r.get('duration_s', 0) // 60)} min {int(r.get('duration_s', 0) % 60)} s",
                    "versions": f"{r.get('engine_version', '')[:8]} / {r.get('scripts_version', '')[:8]} / "
                                f"{r.get('database_version', '')[:8]}",
                })
            ui.table(columns=cols, rows=data, row_key="id").classes("w-full").props("dense flat")
            ui.label("Replays are stored with the seed, both deck lists, all decisions and the exact engine, "
                     "script and database versions. They are kept on the server only.").classes("text-xs oy-text-muted")
            self.replay_out = ui.column()
            with ui.row().classes("items-end gap-2"):
                sel = ui.select({r["id"]: f"{r['id']} – " + " vs ".join(p['name'] for p in r.get('participants', []))
                                 for r in rows}, label="Verify replay").classes("min-w-[320px]")
                ui.button("Re-run replay", icon="replay", on_click=lambda: self.verify_replay(sel.value)).props(
                    "no-caps outline")

    async def verify_replay(self, duel_id: Optional[str]) -> None:
        if not duel_id:
            return
        rep = duel_history.load_replay(duel_id)
        self.replay_out.clear()
        with self.replay_out:
            if not rep or not rep.get("record"):
                ui.label("No replay record stored for this duel.").classes("text-amber-300")
                return
            from src.services.duel.engine_client import DuelWorker, WorkerError
            summary = rep.get("summary", {})
            bundle_id = summary.get("engine_bundle")
            import os

            from src.services.duel.engine_cards import default_duel_root
            bdir = os.path.join(default_duel_root(), "bundles", bundle_id or "")
            if not bundle_id or not os.path.isdir(bdir):
                ui.label(f"Replay needs engine bundle {bundle_id}, which is no longer installed. "
                         "Install the same versions to replay it.").classes("text-amber-300")
                return
            w = DuelWorker(bdir, get_format(summary.get("format", "tcg")).script_set)
            try:
                await w.start()
                out = await w.request("replay", record=rep["record"], timeout=60)
                ok = out.get("matches")
                res = out.get("result") or {}
                ending = (f"engine result: {res.get('reason_text')}" if res
                          else f"ended outside the engine ({summary.get('reason') or 'stopped'})")
                ui.label(f"Replay {'reproduces' if ok else 'does NOT reproduce'} the recorded duel: "
                         f"{out.get('applied')} decisions re-applied, {out.get('turns')} turns, identical final "
                         f"board state: {'yes' if ok else 'no'}; {ending}.").classes(
                    "text-green-300" if ok else "text-red-300")
            except WorkerError as exc:
                ui.label(f"Replay failed: {exc}").classes("text-red-300")
            finally:
                await w.close()


# ---------------------------------------------------------------- multiplayer
def _invite_url(room: Room) -> str:
    return f"/duel/join/{room.code}?{urlencode({'t': room.guest_token})}"


class MultiplayerHost:
    def __init__(self, page: DuelPage):
        self.page = page

    def render(self) -> None:
        info = app.storage.user.get(ROOM_KEY) or {}
        room = duel_manager.room(info.get("code"))
        if room is None or room.role_for_token(info.get("token")) != "host":
            self.render_create()
            return
        RoomPanel(room, "host", on_close=self.close_room).mount()

    def close_room(self) -> None:
        info = app.storage.user.get(ROOM_KEY) or {}
        duel_manager.rooms.pop(info.get("code", ""), None)
        app.storage.user[ROOM_KEY] = {}
        self.page._forget_session()

    def render_create(self) -> None:
        decks = _deck_options()
        st = self.page.settings
        with ui.card().classes("w-full"):
            ui.label("Multiplayer duel").classes("text-lg font-bold")
            ui.label("Create a private room and send the invitation link to your opponent. Guests get a duel-only "
                     "session: no access to your collections, decks, prices or settings.").classes(
                "text-sm oy-text-muted")
            with ui.row().classes("w-full gap-3 flex-wrap items-end"):
                ui.select({k: f.label for k, f in FORMATS.items() if k in ("tcg", "ocg", "casual", "goat")},
                          value="tcg", label="Format", on_change=lambda e: st.__setitem__("format", e.value)).classes(
                    "min-w-[260px]")
                st["format"] = "tcg"
                ui.select({0: "No timer", 180: "3 min per turn", 300: "5 min per turn", 600: "10 min per turn"},
                          value=st["time_bank"], label="Turn timer",
                          on_change=lambda e: st.__setitem__("time_bank", e.value)).classes("min-w-[160px]")
                ui.select({"host": "I go first", "guest": "Guest goes first", "random": "Random"}, value="random",
                          label="Starting player", on_change=lambda e: st.__setitem__("first", e.value)).classes(
                    "min-w-[160px]")
                st["first"] = "random"
                ui.input("Your name", value=st["host_name"],
                         on_change=lambda e: st.__setitem__("host_name", e.value or "Host")).classes("w-40")
            ui.select(decks, value=[], multiple=True, label="Decks the guest may use (optional; guests can also "
                      "paste a YDK list)", on_change=lambda e: st.__setitem__("share_decks", list(e.value or []))
                      ).classes("w-full")
            ui.button("Create room", icon="add", on_click=self.create).props("no-caps color=secondary").classes(
                "btn-accent mt-1")

    def create(self) -> None:
        st = self.page.settings
        room = duel_manager.create_room(format_key=st["format"], time_bank=int(st["time_bank"] or 0),
                                        first_player=st["first"] if st["first"] in ("host", "guest", "random")
                                        else "random", host_name=st["host_name"],
                                        allowed_guest_decks=st.get("share_decks") or [])
        app.storage.user[ROOM_KEY] = {"code": room.code, "token": room.host_token}
        self.page.container.clear()
        with self.page.container:
            self.page.render()


class RoomPanel:
    """Lobby + duel for one participant of a multiplayer room (host or guest)."""

    def __init__(self, room: Room, role: str, on_close=None, image_url=None):
        self.room, self.role, self.on_close, self.image_url = room, role, on_close, image_url
        self.client = ui.context.client
        self.deck_choice: Optional[str] = None
        self.ydk_text = ""
        self.status_msg: Optional[str] = None
        self.duel_view: Optional[DuelView] = None
        self.shown_session: Optional[str] = None

    def mount(self) -> None:
        self.container = ui.column().classes("w-full gap-2")
        with self.container:
            self.lobby()
        page_timer(1.0, self.poll)

    def poll(self) -> None:
        sess = duel_manager.get(self.room.session_id)
        if sess and sess.id != self.shown_session:
            self.shown_session = sess.id
            self.container.clear()
            with self.container:
                seat = 0 if self.role == "host" else 1
                self.duel_view = DuelView(sess, seat, image_url=self.image_url, on_exit=self.back_to_lobby)
                self.duel_view.mount()
            return
        if self.duel_view is None and (not sess or sess.status != "active"):
            sig = json.dumps([self.room.public(), sess.status if sess else None, self.status_msg], sort_keys=True,
                             default=str)
            if sig != getattr(self, "_status_sig", None):
                self._status_sig = sig
                self.status.refresh()

    def back_to_lobby(self) -> None:
        sess = duel_manager.get(self.room.session_id)
        if sess and sess.status == "active":
            asyncio.get_running_loop().create_task(sess.surrender(0 if self.role == "host" else 1))
        self.duel_view = None
        self.container.clear()
        with self.container:
            self.lobby()

    def lobby(self) -> None:
        """Static lobby controls (built once, so typing is never interrupted) + a refreshable status area."""
        room = self.room
        fmt = get_format(room.format_key)
        with ui.card().classes("w-full"):
            ui.label(f"Room {room.code} · {fmt.label}").classes("text-lg font-bold")
            tb = f"{room.time_bank // 60} min per turn" if room.time_bank else "no timer"
            ui.label(f"Host: {room.host_name} · {tb} · starting player: {room.first_player}").classes(
                "text-sm oy-text-muted")
            if self.role == "host":
                url = _invite_url(room)
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    ui.label("Invitation link:").classes("text-sm")
                    ui.input(value=url).props("readonly dense").classes("min-w-[420px] oy-invite-link")
                    ui.button("Copy", icon="content_copy", on_click=lambda: ui.run_javascript(
                        f"navigator.clipboard && navigator.clipboard.writeText(location.origin + {json.dumps(url)})"
                    )).props("dense no-caps outline")
                ui.label("Anyone with this link can join as your opponent until the room closes. Send it privately."
                         ).classes("text-xs text-amber-300")
            with ui.row().classes("w-full gap-3 flex-wrap items-end mt-1"):
                if self.role == "host":
                    decks = _deck_options()
                    ui.select(decks, value=self.deck_choice, label="Your deck", with_input=True,
                              on_change=lambda e: setattr(self, "deck_choice", e.value)).classes("min-w-[260px]")
                else:
                    shared = {k: format_deck_option_label(*decode_deck_key(k)) for k in room.allowed_guest_decks}
                    if shared:
                        ui.select(shared, value=self.deck_choice, label="Deck shared by the host",
                                  on_change=lambda e: setattr(self, "deck_choice", e.value)).classes("min-w-[260px]")
                    self.ydk_input = ui.textarea("…or paste your deck (YDK format)", value=self.ydk_text).classes(
                        "min-w-[320px]")
                ui.button("Use this deck", icon="check", on_click=self.choose_deck).props("no-caps outline")
            self.status()

    @ui.refreshable
    def status(self) -> None:
        room = self.room
        me_ready = room.ready[self.role]
        other = "guest" if self.role == "host" else "host"
        if self.role == "host":
            ui.label(f"Guest: {room.guest_name if room.joined else 'not joined yet'}").classes("text-sm")
        ui.label(f"Your deck: {(room.decks[self.role] or {}).get('name', '–')} · "
                 f"Opponent's deck: {'chosen' if room.decks[other] else 'not chosen yet'}").classes("text-sm")
        if self.status_msg:
            ui.label(self.status_msg).classes("text-sm text-amber-300")
        with ui.row().classes("gap-2 mt-1"):
            ui.button("Not ready" if me_ready else "Ready", icon="how_to_reg", on_click=self.toggle_ready).props(
                "no-caps " + ("outline" if me_ready else "color=secondary"))
            ui.label(f"Opponent is {'ready' if room.ready[other] else 'not ready'}").classes("text-sm self-center")
            if self.role == "host" and self.on_close:
                ui.button("Close room", icon="close", on_click=self.on_close).props(
                    "no-caps outline color=negative")
        last = duel_manager.get(room.session_id)
        if last and last.status == "finished":
            res = last.result or {}
            ws = res.get("winner_seat")
            ui.label(f"Last duel: {'draw' if ws is None else last.seats[ws].name + ' won'} "
                     f"({res.get('reason_text')}). Choose Ready for a rematch.").classes("text-sm mt-1")

    async def choose_deck(self) -> None:
        bundle = current_bundle()
        prep = DeckPreparer(self.room.format_key, bundle)
        try:
            if self.role == "guest":
                self.ydk_text = (self.ydk_input.value or "") if getattr(self, "ydk_input", None) else ""
            if self.role == "guest" and self.ydk_text.strip() and not self.deck_choice:
                deck = parse_ydk(self.ydk_text, "Guest deck")
            elif self.deck_choice and (self.role == "host" or self.deck_choice in self.room.allowed_guest_decks):
                deck = await run.io_bound(_load_deck_key, self.deck_choice)
            else:
                self.status_msg = "Choose a deck first"
                self.status.refresh()
                return
        except Exception as exc:
            self.status_msg = f"Deck could not be loaded: {exc}"
            self.status.refresh()
            return
        rep = await run.io_bound(prep.check, deck, None)
        if not rep["ok"]:
            self.status_msg = "Deck not valid: " + "; ".join(rep["errors"][:3])
            self.room.decks[self.role] = None
        else:
            self.status_msg = None
            self.room.decks[self.role] = rep["deck"]
            asyncio.get_running_loop().create_task(_download_images(rep["deck"]["main"] + rep["deck"]["extra"]))
        self.room.ready[self.role] = False
        self.status.refresh()

    async def toggle_ready(self) -> None:
        room = self.room
        if not room.decks[self.role]:
            self.status_msg = "Choose a valid deck first"
            self.status.refresh()
            return
        room.ready[self.role] = not room.ready[self.role]
        if room.ready["host"] and room.ready["guest"]:
            try:
                await _load_cards()
                sess = await duel_manager.start_room(room)
                for s in sess.seats:
                    s.auto_pass = True
            except SessionError as exc:
                self.status_msg = str(exc)
        self.status.refresh()


def _deck_key(deck: Optional[str], group: Optional[str]) -> Optional[str]:
    if not deck:
        return None
    return encode_deck_key(group or "main", deck if deck.lower().endswith(".ydk") else f"{deck}.ydk")


def duel_page(mode: str, deck: Optional[str] = None, group: Optional[str] = None, deck2: Optional[str] = None,
              group2: Optional[str] = None, format_key: Optional[str] = None, seed: Optional[str] = None) -> DuelPage:
    page = DuelPage(mode, _deck_key(deck, group))
    page.settings["deck2"] = _deck_key(deck2, group2)
    if format_key in FORMATS:
        page.settings["format"] = format_key
    if seed and seed.isdigit():
        page.settings["seed"] = seed
    page.build()
    return page


# ---------------------------------------------------------------- guest page
def guest_page(code: str, token: Optional[str]) -> None:
    """Duel-only page for invited guests (no navigation, no access to other OpenYuGi data)."""
    add_board_assets()
    room = duel_manager.room(code)
    stored = (app.storage.user.get("duel_guest") or {}).get(code)
    token = token or stored
    role = room.role_for_token(token) if room else None
    with ui.column().classes("w-full max-w-[1600px] mx-auto p-2 sm:p-4 gap-2"):
        ui.label("OpenYuGi Duel").classes("text-2xl font-bold")
        if room is None or role is None:
            ui.label("This invitation is invalid or the room has closed.").classes("text-negative")
            return
        if role == "host":
            ui.label("This is your host link – open the duel from Playtest → Multiplayer instead.")
            return
        guests = dict(app.storage.user.get("duel_guest") or {})
        guests[code] = token
        app.storage.user["duel_guest"] = guests
        if not room.joined:
            room.joined = True
        ui.input("Your name", value=room.guest_name,
                 on_change=lambda e: setattr(room, "guest_name", (e.value or "Guest")[:40])).props(
            "dense").classes("w-48")
        RoomPanel(room, "guest", image_url=lambda cid: f"/duel/img/{room.code}/{token}/{cid}.jpg").mount()
        ui.link("Source code & licences of the duel engine", "/duel/licenses").classes("text-xs mt-2")


def licenses_page() -> None:
    """AGPL §13 source offer and attribution for everyone who interacts with duels over the network."""
    from src.services.duel.resources_client import status
    st = status()
    with ui.column().classes("w-full max-w-[900px] mx-auto p-4 gap-2"):
        ui.label("Duel engine: source code and licences").classes("text-2xl font-bold")
        ui.markdown(
            "Automated duels in OpenYuGi are executed by an isolated duel service that uses the "
            "[Project Ignis](https://github.com/ProjectIgnis) engine. These components are free software under the "
            "**GNU Affero General Public License v3.0 or later**; you are entitled to their complete corresponding "
            "source code:\n\n"
            "- OpenYuGi with its duel service (`duel_service/`, AGPL-3.0-or-later; the rest of OpenYuGi is MIT): "
            "https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/tree/feature/automated-duel-engine\n"
            "- Original OpenYuGi (MIT): https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker\n")
        for key, label in (("engine", "Duel engine ygopro-core"), ("scripts", "CardScripts"),
                           ("database", "Card database (BabelCDB)"), ("strings", "Prompt strings (Distribution)")):
            c = st.get(key) or {}
            if c.get("repo"):
                commit = c.get("commit") or ""
                url = c["repo"].removesuffix(".git") + (f"/tree/{commit}" if commit else "")
                ui.markdown(f"- **{label}**: [{url}]({url}) – licence: {c.get('license') or 'see repository'}")
        ui.label("Yu-Gi-Oh! is a trademark of Konami. Card names and texts are used for identification only."
                 ).classes("text-xs oy-text-muted")
