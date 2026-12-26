"""Process-wide registry of duel sessions and multiplayer rooms."""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.core.actor_context import get_current_actor

from .engine_cards import card_index, current_bundle
from .engine_client import DuelWorker
from .formats import DuelFormat, get_format
from .session import DuelSession, Seat, SessionError

logger = logging.getLogger(__name__)

MAX_SESSIONS = int(os.environ.get("OPENYUGI_MAX_DUELS", "10"))
PER_ACCOUNT = int(os.environ.get("OPENYUGI_MAX_DUELS_PER_ACCOUNT", "3"))  # multi-user (fork): duels one account plays at once
FINISHED_TTL = 30 * 60
IDLE_TTL = 3 * 3600
ROOM_TTL = 2 * 3600


@dataclass
class Room:
    code: str
    host_token: str
    guest_token: str
    format_key: str
    time_bank: int
    first_player: str                        # "host" | "guest" | "random"
    host_name: str = "Host"
    guest_name: str = "Guest"
    allowed_guest_decks: List[str] = field(default_factory=list)  # deck keys the host shares with the guest
    decks: Dict[str, Optional[Dict[str, Any]]] = field(default_factory=lambda: {"host": None, "guest": None})
    ready: Dict[str, bool] = field(default_factory=lambda: {"host": False, "guest": False})
    joined: bool = False
    session_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    host_user_id: Optional[str] = None  # multi-user (fork): the duels of the room go into the host's history
    previous_sessions: List[str] = field(default_factory=list)

    def role_for_token(self, token: Optional[str]) -> Optional[str]:
        if token and secrets.compare_digest(token, self.host_token):
            return "host"
        if token and secrets.compare_digest(token, self.guest_token):
            return "guest"
        return None

    def public(self) -> Dict[str, Any]:
        return {"code": self.code, "format": self.format_key, "time_bank": self.time_bank,
                "first_player": self.first_player, "host_name": self.host_name, "guest_name": self.guest_name,
                "joined": self.joined, "ready": dict(self.ready),
                "decks": {k: (v or {}).get("name") for k, v in self.decks.items()},
                "session_id": self.session_id}


class DuelManager:
    def __init__(self):
        self.sessions: Dict[str, DuelSession] = {}
        self.rooms: Dict[str, Room] = {}
        self._task: Optional[asyncio.Task] = None

    # ----------------------------------------------------------- sessions
    def active_count(self) -> int:
        return sum(1 for s in self.sessions.values() if s.status in ("created", "active"))

    async def create_session(self, *, mode: str, format_key: str, seats: List[Seat], decks: List[Dict[str, Any]],
                             first_player: int = 0, time_bank: int = 0, seed: Optional[List[int]] = None,
                             setup: Optional[List[Dict]] = None, extra_flags: int = 0,
                             bundle_dir: Optional[str] = None, owner: Any = ...) -> DuelSession:
        """``owner``: the account whose history the duel goes into; by default the account of the request."""
        if self.active_count() >= MAX_SESSIONS:
            raise SessionError("busy", f"the server already runs {MAX_SESSIONS} duels; try again later")
        who = get_current_actor().user_id if owner is ... else owner
        # Between accounts; the server's own work (no account: command line, system) only has the server's limit.
        if who is not None and sum(1 for s in self.sessions.values() if s.owner == who and s.status in ("created", "active")) >= PER_ACCOUNT:
            raise SessionError("busy", f"you already play {PER_ACCOUNT} duels; finish or surrender one first")
        bundle_dir = bundle_dir or current_bundle()
        if not bundle_dir:
            raise SessionError("engine_missing", "the duel engine is not installed (Settings → Duel Engine)")
        fmt: DuelFormat = get_format(format_key)
        if setup and mode == "multiplayer":
            raise SessionError("not_allowed", "custom board setups are only available in solo practice")
        session = DuelSession(mode=mode, fmt=fmt, bundle_dir=bundle_dir, seats=seats, decks=decks, seed=seed,
                              first_player=first_player, time_bank=time_bank, setup=setup, extra_flags=extra_flags)
        session.owner = get_current_actor().user_id if owner is ... else owner
        self.sessions[session.id] = session
        try:
            await session.start()
        except SessionError:
            raise
        self.ensure_background()
        return session

    def get(self, session_id: Optional[str]) -> Optional[DuelSession]:
        return self.sessions.get(session_id or "")

    def ensure_background(self) -> None:
        if self._task is None or self._task.done():
            try:
                self._task = asyncio.get_running_loop().create_task(self._housekeeping())
            except RuntimeError:
                pass

    async def _housekeeping(self) -> None:
        while True:
            await asyncio.sleep(2)
            now = time.time()
            for sid, s in list(self.sessions.items()):
                try:
                    await s.check_timers()
                except Exception:
                    logger.exception("duel timer check failed")
                if s.status in ("finished", "error") and now - (s.ended_at or now) > FINISHED_TTL:
                    await s.close()
                    self.sessions.pop(sid, None)
                elif s.status == "active" and now - s.last_activity > IDLE_TTL:
                    await s.surrender(0 if s.prompt is None else s.seat_of_engine_player(s.prompt["player"]))
            for code, r in list(self.rooms.items()):
                sess = self.get(r.session_id)
                if now - r.created_at > ROOM_TTL and (sess is None or sess.status != "active"):
                    self.rooms.pop(code, None)
            if not self.sessions and not self.rooms:
                self._task = None
                return

    async def shutdown(self) -> None:
        for s in list(self.sessions.values()):
            try:
                await s.close()
            except Exception:
                pass
        await DuelWorker.shutdown_all()

    # ----------------------------------------------------------- rooms
    def create_room(self, *, format_key: str, time_bank: int, first_player: str, host_name: str = "Host",
                    allowed_guest_decks: Optional[List[str]] = None) -> Room:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        room = Room(code=code, host_token=secrets.token_urlsafe(24), guest_token=secrets.token_urlsafe(24),
                    format_key=format_key if format_key in ("tcg", "ocg", "casual", "goat") else "tcg",
                    time_bank=max(0, min(int(time_bank), 3600)),
                    first_player=first_player if first_player in ("host", "guest", "random") else "random",
                    host_name=host_name[:40] or "Host", allowed_guest_decks=list(allowed_guest_decks or []),
                    host_user_id=get_current_actor().user_id)
        self.rooms[code] = room
        self.ensure_background()
        return room

    def room(self, code: Optional[str]) -> Optional[Room]:
        return self.rooms.get((code or "").upper())

    async def start_room(self, room: Room) -> DuelSession:
        if not (room.decks["host"] and room.decks["guest"] and room.ready["host"] and room.ready["guest"]):
            raise SessionError("not_ready", "both players must choose a deck and be ready")
        current = self.get(room.session_id)
        if current and current.status == "active":
            return current
        if room.first_player == "random":
            first = secrets.randbelow(2)
        else:
            first = 0 if room.first_player == "host" else 1
        seats = [Seat(0, "human", room.host_name, room.decks["host"]["name"], token=room.host_token),
                 Seat(1, "human", room.guest_name, room.decks["guest"]["name"], token=room.guest_token)]
        session = await self.create_session(mode="multiplayer", format_key=room.format_key, seats=seats,
                                            decks=[room.decks["host"], room.decks["guest"]], first_player=first,
                                            time_bank=room.time_bank, owner=room.host_user_id)
        if room.session_id:
            room.previous_sessions.append(room.session_id)
        room.session_id = session.id
        room.ready = {"host": False, "guest": False}
        return session

    def engine_stats(self) -> Dict[str, Any]:
        bundle = current_bundle()
        out: Dict[str, Any] = {"bundle": bundle, "active_duels": self.active_count(),
                               "workers": [{"pid": w.pid, "rss_kb": w.rss_kb()} for w in DuelWorker.live_workers()]}
        if bundle:
            out["coverage"] = card_index(bundle).stats()
        return out


duel_manager = DuelManager()


def _codes_in(obj: Any, out: set) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("code", "alias") and isinstance(v, int) and v:
                out.add(v)
            elif k == "codes" and isinstance(v, list):
                out.update(c for c in v if isinstance(c, int) and c)
            elif k == "overlay" and isinstance(v, list):
                out.update(c for c in v if isinstance(c, int) and c)
            else:
                _codes_in(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _codes_in(v, out)


def image_codes_for(room: "Room", role: str, session: Optional[Any] = None) -> set:
    """Card codes whose images a room participant may load: their own deck list plus every
    card in their own redacted view. Serving anything else would let a participant probe the
    server's image cache, which holds both decks' images (and the owner's other cards), and
    so learn the opponent's deck list."""
    codes: set = set()
    deck = room.decks.get(role) or {}
    for key in ("main", "extra", "side"):
        codes.update(int(c) for c in deck.get(key) or [] if str(c).isdigit())
    if session is not None:
        seat = 0 if role == "host" else 1
        _codes_in(session.view(seat), codes)
    return codes

