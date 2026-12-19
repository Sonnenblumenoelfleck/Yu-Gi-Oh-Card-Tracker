"""Per-viewer redaction of engine snapshots and events.

The duel worker reports complete information to the server. Before anything is
sent to a browser, it passes through these functions, so hidden information
(opponent hands, face-down cards, deck contents and order, the opponent's Extra
Deck) never reaches an unauthorised client, not even in a hidden DOM element.

``viewer`` is the seat (0 or 1) of the receiving participant, or ``None`` for an
observer that may only see public information.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

LOCATION_DECK = 0x01
LOCATION_HAND = 0x02
LOCATION_MZONE = 0x04
LOCATION_SZONE = 0x08
LOCATION_GRAVE = 0x10
LOCATION_REMOVED = 0x20
LOCATION_EXTRA = 0x40
LOCATION_OVERLAY = 0x80
POS_FACEUP = 0x1 | 0x4
POS_FACEDOWN = 0x2 | 0x8

_PUBLIC_CARD_KEYS = ("con", "loc", "seq", "pos")


def hidden_card(card: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: card[k] for k in _PUBLIC_CARD_KEYS if k in card}
    out["code"] = 0
    out["hidden"] = True
    if card.get("overlay"):
        out["overlay_count"] = len(card["overlay"])
    return out


def _location_public(loc: int, pos: int) -> bool:
    """Is a card at this place public information for both players?"""
    if loc & LOCATION_OVERLAY:
        return True
    if loc & LOCATION_GRAVE:
        return True
    if loc & (LOCATION_MZONE | LOCATION_SZONE | LOCATION_REMOVED):
        return not (pos & POS_FACEDOWN)
    if loc & LOCATION_EXTRA:
        return bool(pos & POS_FACEUP)
    return False  # hand and deck


def card_visible(card: Dict[str, Any], viewer: Optional[int]) -> bool:
    if card.get("public"):
        return True
    owner_side = card.get("con")
    loc, pos = card.get("loc", 0), card.get("pos", 0)
    if _location_public(loc, pos):
        return True
    if viewer is None:
        return False
    if loc & LOCATION_DECK:
        return False  # nobody may see deck contents/order
    return owner_side == viewer


def redact_snapshot(snapshot: Dict[str, Any], viewer: Optional[int]) -> Dict[str, Any]:
    snap = copy.deepcopy(snapshot)
    for pdata in snap.get("players", []):
        for key in ("hand", "mzone", "szone", "grave", "removed", "extra"):
            cards = pdata.get(key) or []
            pdata[key] = [None if c is None else (c if card_visible(c, viewer) else hidden_card(c)) for c in cards]
        pdata.pop("deck", None)  # only counts are ever sent
    return snap


def _code_visible_for_move(ev: Dict[str, Any], viewer: Optional[int]) -> bool:
    src, dst = ev.get("from", {}), ev.get("to", {})
    if _location_public(dst.get("loc", 0), dst.get("pos", 0)):
        return True
    if src.get("loc") and _location_public(src.get("loc", 0), src.get("pos", 0)):
        return True
    if viewer is None:
        return False
    if dst.get("con") == viewer and dst.get("loc", 0) and not dst.get("loc") & LOCATION_DECK:
        return True
    return False


# Event types that carry no hidden information (locations, counts, LP, results, and cards
# that are public at that moment by the rules: summons, activations, revealed deck tops,
# announced names). Everything not listed here or handled below is dropped (default deny),
# so a new engine message can never reach an opponent unreviewed.
PUBLIC_EVENTS = frozenset({
    "start", "win", "new_turn", "new_phase", "chained", "chain_solving", "chain_solved", "chain_end",
    "chain_negated", "chain_disabled", "damage", "recover", "lp_update", "pay_lp_cost", "equip", "card_target",
    "cancel_target", "become_target", "add_counter", "remove_counter", "attack", "battle_result",
    "attack_disabled", "damage_step_start", "damage_step_end", "toss_coin", "toss_dice", "confirm_decktop",
    "confirm_extratop", "shuffle_deck", "reverse_deck", "deck_top", "card_hint", "player_hint", "field_disabled",
    "shuffle_set_card", "hand_res", "card_selected", "random_selected", "rejected", "summoned", "spsummoned",
    "flipsummoned", "chaining",
})
# Hint types (OCG core MSG_HINT). As in the YGOPro reference server, event/message/
# selection/effect hints describe the deciding player's own situation and go only to them;
# the others (opponent's selection, announced race/attribute/card/number, card/zone hints)
# are public.
HINT_PRIVATE_TO_PLAYER = frozenset({1, 2, 3, 5})
HINT_PUBLIC = frozenset({4, 6, 7, 8, 9, 10, 11})
_unknown_logged: set = set()


def redact_event(event: Dict[str, Any], viewer: Optional[int]) -> Optional[Dict[str, Any]]:
    """Return a viewer-safe copy of an engine event, or None if it must not be sent at all."""
    t = event.get("type")
    if t in ("raw", "retry", "waiting"):
        return None
    ev = copy.deepcopy(event)
    if t == "draw":
        if ev.get("player") != viewer:
            for c in ev.get("cards", []):
                if not (c.get("pos", 0) & POS_FACEUP):
                    c["code"] = 0
    elif t == "move":
        if not _code_visible_for_move(ev, viewer):
            ev["code"] = 0
    elif t == "set":
        if ev.get("con") != viewer:
            ev["code"] = 0
    elif t in ("shuffle_hand", "shuffle_extra"):
        if ev.get("player") != viewer:
            ev["codes"] = [0] * len(ev.get("codes", []))
    elif t == "pos_change":
        faceup = (ev.get("pos", 0) | ev.get("prev_pos", 0)) & POS_FACEUP
        if not faceup and ev.get("con") != viewer:
            ev["code"] = 0
    elif t == "swap":
        for k in ("first", "second"):
            c = ev.get(k, {})
            if not card_visible(c, viewer):
                c["code"] = 0
    elif t in ("summoning", "spsummoning", "flipsummoning"):
        # Summons are public, except a monster Special Summoned face-down.
        if ev.get("pos", 0) & POS_FACEDOWN and not ev.get("pos", 0) & POS_FACEUP and ev.get("con") != viewer:
            ev["code"] = 0
    elif t == "confirm_cards":
        # Confirming cards in the Deck (e.g. "look at the top 3 cards") shows them to the
        # confirming player only; confirmed cards elsewhere (a revealed searched card,
        # a revealed hand) are shown to everyone.
        in_deck = any(c.get("loc", 0) & LOCATION_DECK for c in ev.get("cards", []))
        if in_deck and ev.get("player") != viewer:
            return None
    elif t == "hint":
        h = ev.get("hint")
        if h in HINT_PRIVATE_TO_PLAYER or h not in HINT_PUBLIC:
            if ev.get("player") != viewer:
                return None
    elif t not in PUBLIC_EVENTS:
        if t not in _unknown_logged:
            _unknown_logged.add(t)
            import logging
            logging.getLogger(__name__).warning("duel event type %r is not classified; withheld from clients", t)
        return None
    return ev


def redact_prompt(prompt: Optional[Dict[str, Any]], viewer: Optional[int]) -> Optional[Dict[str, Any]]:
    """Prompts are delivered only to the player who must answer them."""
    if not prompt or viewer is None or prompt.get("player") != viewer:
        return None
    return copy.deepcopy(prompt)


def redact_events(events: List[Dict[str, Any]], viewer: Optional[int]) -> List[Dict[str, Any]]:
    out = []
    for e in events:
        r = redact_event(e, viewer)
        if r is not None:
            out.append(r)
    return out
