"""Multiplayer rooms: the host (signed in) opens a room and sends its invitation; the guest needs no account.

A room holds two tokens. The host's works on the signed-in routes (``/api/v1/engine-duels/rooms``), the guest's on
the public ones (``/api/v1/duel-public/rooms``), and each only for its own side: its deck, its readiness, its view
of the duel and the pictures of the cards it may see. The guest never reaches collections, decks the host did not
share, prices or settings. Rooms live in memory and end with the server, as duels do.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from src.core.actor_context import Actor, acting_as
from src.services.duel import requests as duels
from src.services.duel.decks import parse_ydk
from src.services.duel.manager import Room, duel_manager, image_codes_for
from src.services.duel.session import SessionError

logger = logging.getLogger(__name__)

ROOM_FORMATS = ("tcg", "ocg", "casual", "goat")
TIME_BANKS = (0, 180, 300, 600)
MAX_YDK = 12_000  # a deck list of 90 cards is about 1 000 characters


def _room(code: str, token: Optional[str], role: Optional[str] = None) -> tuple[Room, str]:
    room = duel_manager.room(code)
    if room is None:
        raise LookupError("This room does not exist or has closed")
    mine = room.role_for_token(token)
    if mine is None or (role and mine != role):
        raise PermissionError("Not a player of this room")
    return room, mine


def _label(deck_id: str) -> str:
    parts = [part for part in deck_id.split("/") if part]
    name = parts[-1][:-4] if parts and parts[-1].lower().endswith(".ydk") else deck_id
    return " / ".join([*parts[:-1], name])


def create(host_name: str, format_key: str, time_bank: int, first: str, shared: List[str]) -> Dict[str, Any]:
    if not duels.current_bundle():
        raise duels.DuelRequestError("The duel engine is not installed (Settings → Duel engine)")
    if format_key not in ROOM_FORMATS:
        raise duels.DuelRequestError(f"Rooms are for {', '.join(ROOM_FORMATS)}")
    for deck_id in shared:
        duels._deck(deck_id)  # each shared deck must be one of the decks; raises otherwise
    room = duel_manager.create_room(format_key=format_key, time_bank=time_bank, first_player=first,
                                    host_name=(host_name or "Host").strip()[:40] or "Host", allowed_guest_decks=list(dict.fromkeys(shared)))
    return {"code": room.code, "token": room.host_token, "guest_token": room.guest_token}


def state(code: str, token: Optional[str], role: Optional[str] = None) -> Dict[str, Any]:
    """The lobby as one side sees it: never the other side's deck list, only whether it chose one."""
    room, mine = _room(code, token, role)
    if mine == "guest":
        room.joined = True
    other = "guest" if mine == "host" else "host"
    session = duel_manager.get(room.session_id)
    last = None
    if session is not None and session.status == "finished":
        result = session.result or {}
        winner = result.get("winner_seat")
        last = {"winner": None if winner is None else session.seats[winner].name, "reason": result.get("reason_text") or ""}
    return {
        "code": room.code, "role": mine, "format": room.format_key, "time_bank": room.time_bank, "first": room.first_player,
        "host_name": room.host_name, "guest_name": room.guest_name, "joined": room.joined,
        "my_deck": (room.decks[mine] or {}).get("name"), "other_has_deck": bool(room.decks[other]),
        "ready": room.ready[mine], "other_ready": room.ready[other],
        "shared_decks": [{"id": deck_id, "label": _label(deck_id)} for deck_id in room.allowed_guest_decks] if mine == "guest" else [],
        "duel": session.id if session is not None and session.status == "active" else None,
        "last": last,
        "guest_token": room.guest_token if mine == "host" else None,
    }


def rename(code: str, token: Optional[str], name: str, role: Optional[str] = None) -> None:
    room, mine = _room(code, token, role)
    clean = (name or "").strip()[:40] or ("Host" if mine == "host" else "Guest")
    setattr(room, f"{mine}_name", clean)


def choose_deck(code: str, token: Optional[str], deck: Optional[str], ydk: Optional[str], role: Optional[str] = None) -> Dict[str, Any]:
    """The host may take any saved deck; the guest one the host shared, or a pasted YDK list."""
    room, mine = _room(code, token, role)
    if deck:
        if mine == "guest" and deck not in room.allowed_guest_decks:
            raise PermissionError("The host did not share this deck")
        # A shared deck is the host's: read from the host's decks, whoever asks (multi-user, fork).
        with acting_as(Actor(kind="system", name="system", source="system", user_id=room.host_user_id)):
            report = duels.check(room.format_key, [duels._deck(deck)])[0]
    elif ydk and ydk.strip():
        if len(ydk) > MAX_YDK:
            raise duels.DuelRequestError("This deck list is too long")
        report = duels.check(room.format_key, [parse_ydk(ydk, f"{room.guest_name if mine == 'guest' else room.host_name}'s deck")])[0]
    else:
        raise duels.DuelRequestError("Choose a deck or paste one")
    room.ready[mine] = False
    room.decks[mine] = report["deck"] if report["ok"] else None
    return report


async def set_ready(code: str, token: Optional[str], ready: bool, role: Optional[str] = None) -> Optional[str]:
    """When both are ready the duel starts; returns its id then."""
    room, mine = _room(code, token, role)
    if ready and not room.decks[mine]:
        raise duels.DuelRequestError("Choose a valid deck first")
    room.ready[mine] = bool(ready)
    if not (room.ready["host"] and room.ready["guest"]):
        return None
    try:
        session = await duel_manager.start_room(room)
    except SessionError as error:
        room.ready[mine] = False
        raise duels.DuelRequestError(str(error)) from None
    for seat in session.seats:
        seat.auto_pass = True
    return session.id


def close(code: str, token: Optional[str]) -> None:
    room, _ = _room(code, token, "host")
    session = duel_manager.get(room.session_id)
    if session is not None and session.status == "active":
        asyncio.get_running_loop().create_task(session.surrender(0))
    duel_manager.rooms.pop(room.code, None)


def duel_of(code: str, token: Optional[str], role: Optional[str] = None) -> tuple[str, str]:
    """The room's current duel and the token that plays this side in it."""
    room, _ = _room(code, token, role)
    if not room.session_id:
        raise LookupError("No duel has started in this room yet")
    return room.session_id, str(token)


def picture_allowed(code: str, token: Optional[str], card: int) -> bool:
    """A guest may load the picture of a card of its own deck or of a card it can see, nothing else."""
    room, mine = _room(code, token, "guest")
    return card in image_codes_for(room, mine, duel_manager.get(room.session_id))
