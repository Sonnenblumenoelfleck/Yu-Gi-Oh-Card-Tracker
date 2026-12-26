"""Engine-authoritative duel sessions (automated, solo practice, AI and multiplayer).

A :class:`DuelSession` owns one isolated duel worker process. Browsers never talk
to the engine directly: they submit choices for *their own seat*, tagged with the
prompt sequence number they answered. The session rejects answers from the wrong
seat, for stale or duplicate prompts, after the duel ended, or that the engine
refuses. Every view sent to a client is redacted for that client's seat.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from . import history
from .ai import AI_KINDS
from .engine_cards import EngineCard, card_index, read_manifest
from .engine_client import DuelWorker, WorkerError
from .formats import DuelFormat
from .visibility import redact_events, redact_prompt, redact_snapshot

logger = logging.getLogger(__name__)

MAX_LOG = 400
WIN_REASON_TIMEOUT = 3
WIN_REASON_DISCONNECT = 4
WIN_REASON_SURRENDER = 0


@dataclass
class Seat:
    index: int
    kind: str                  # "human" | "ai" | "passive"
    name: str
    deck_name: str = ""
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    connections: int = 0
    disconnected_at: Optional[float] = None
    time_left: Optional[float] = None
    ai: Any = None
    auto_pass: bool = False   # automatically pass chain windows in which nothing can be activated

    def public(self) -> Dict[str, Any]:
        return {"index": self.index, "kind": self.kind, "name": self.name, "deck_name": self.deck_name,
                "connected": self.kind != "human" or self.connections > 0, "time_left": self.time_left}


class SessionError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


Listener = Callable[["DuelSession"], Any]


class DuelSession:
    owner: Any = None  # multi-user (fork): the account whose history it goes into (None: the taken-over account)

    def __init__(self, *, mode: str, fmt: DuelFormat, bundle_dir: str, seats: List[Seat], decks: List[Dict[str, Any]],
                 seed: Optional[List[int]] = None, first_player: int = 0, time_bank: int = 0,
                 disconnect_grace: int = 90, setup: Optional[List[Dict]] = None, extra_flags: int = 0,
                 lp: Optional[int] = None):
        self.id = uuid.uuid4().hex[:16]
        self.mode = mode
        self.format = fmt
        self.bundle_dir = bundle_dir
        self.manifest = read_manifest(bundle_dir)
        self.seats = seats
        self.decks = decks
        self.first_player = first_player
        self.time_bank = time_bank
        self.disconnect_grace = disconnect_grace
        self.seed = seed or [secrets.randbits(64) | 1 for _ in range(4)]
        self.setup = setup or []
        self.extra_flags = extra_flags
        self.lp = lp or fmt.lp
        self.worker: Optional[DuelWorker] = None
        self.status = "created"            # created | active | finished | error
        self.state: Dict[str, Any] = {}
        self.prompt: Optional[Dict[str, Any]] = None
        self.result: Optional[Dict[str, Any]] = None
        self.log: List[Dict[str, Any]] = []
        self.error: Optional[str] = None
        self.created_at = time.time()
        self.started_at: Optional[float] = None
        self.ended_at: Optional[float] = None
        self.last_activity = time.time()
        self.prompt_since: Optional[float] = None
        self._lock = asyncio.Lock()
        self._listeners: Dict[int, Listener] = {}
        self._listener_seq = 0
        self._ai_task: Optional[asyncio.Task] = None
        self.engine_ms = 0.0
        self.stats = {"responses": 0, "rejected": 0, "max_latency_ms": 0.0, "total_latency_ms": 0.0}
        self._cards = card_index(bundle_dir, fmt.script_set)
        for seat in seats:
            if seat.kind in AI_KINDS:
                seat.ai = AI_KINDS[seat.kind](card_info=self.card_info)
                if hasattr(seat.ai, "set_deck") and seat.index < len(decks):
                    seat.ai.set_deck(decks[seat.index])  # its own deck list: a person at the table knows it too

    # ------------------------------------------------------------- helpers
    def card_info(self, code: int) -> Optional[EngineCard]:
        return self._cards.get(code) if code else None

    def seat_for_token(self, token: Optional[str]) -> Optional[Seat]:
        if not token:
            return None
        for s in self.seats:
            if s.kind == "human" and secrets.compare_digest(s.token, token):
                return s
        return None

    def add_listener(self, fn: Listener) -> int:
        self._listener_seq += 1
        self._listeners[self._listener_seq] = fn
        return self._listener_seq

    def remove_listener(self, key: int) -> None:
        self._listeners.pop(key, None)

    def _notify(self) -> None:
        for fn in list(self._listeners.values()):
            try:
                res = fn(self)
                if asyncio.iscoroutine(res):
                    asyncio.get_running_loop().create_task(res)
            except Exception:
                logger.exception("duel listener failed")

    # ------------------------------------------------------------- lifecycle
    def engine_config(self) -> Dict[str, Any]:
        decks = self.decks if self.first_player == 0 else list(reversed(self.decks))
        cfg = {"seed": self.seed, "flags": self.format.flags | self.extra_flags, "lp": self.lp,
               "hand": self.format.hand, "draw": self.format.draw,
               "decks": [{"main": d["main"], "extra": d["extra"]} for d in decks]}
        if self.setup:
            cfg["setup"] = self.setup
        return cfg

    def engine_player(self, seat_index: int) -> int:
        """The engine's player 0 always moves first; map seats accordingly."""
        return seat_index if self.first_player == 0 else 1 - seat_index

    def seat_of_engine_player(self, player: int) -> int:
        return player if self.first_player == 0 else 1 - player

    async def start(self) -> None:
        self.worker = DuelWorker(self.bundle_dir, self.format.script_set)
        try:
            await self.worker.start()
            reply = await self.worker.request("start", config=self.engine_config())
        except WorkerError as exc:
            await self._fail(f"{exc}")
            raise SessionError(exc.code, str(exc)) from exc
        self.status = "active"
        self.started_at = time.time()
        for s in self.seats:
            s.time_left = float(self.time_bank) if self.time_bank else None
        await self._apply(reply)

    async def _fail(self, message: str) -> None:
        self.status = "error"
        self.error = message
        self.ended_at = time.time()
        if self.worker:
            await self.worker.kill("session error")
        self._notify()

    async def _apply(self, reply: Dict[str, Any]) -> None:
        prev_turn = self.state.get("turn")
        self.state = reply.get("state") or {}
        self.engine_ms = reply.get("engine_ms", self.engine_ms)
        for ev in reply.get("events") or []:
            ev["at"] = round(time.time(), 3)
            self.log.append(ev)
        if len(self.log) > MAX_LOG * 4:
            self.log = self.log[-MAX_LOG * 2:]
        self.prompt = reply.get("prompt")
        self.prompt_since = time.time() if self.prompt else None
        if self.time_bank and self.state.get("turn") != prev_turn:
            for s in self.seats:
                s.time_left = float(self.time_bank)
        if reply.get("result"):
            await self._finish(reply["result"])
            return
        self._notify()
        self._schedule_ai()

    def _schedule_ai(self) -> None:
        if not self.prompt or self.status != "active":
            return
        seat = self.seats[self.seat_of_engine_player(self.prompt["player"])]
        if seat.ai is None and not self._auto_pass_applies(seat, self.prompt):
            return
        if self._ai_task and not self._ai_task.done():
            return
        self._ai_task = asyncio.get_running_loop().create_task(self._run_ai())

    async def _run_ai(self) -> None:
        """Answer prompts for computer-controlled seats until a human must decide."""
        from .ai import generic_choice
        await asyncio.sleep(0.02)
        guard = 0
        while self.status == "active" and self.prompt and guard < 5000:
            guard += 1
            seat = self.seats[self.seat_of_engine_player(self.prompt["player"])]
            prompt = self.prompt
            if seat.ai is None:
                if not self._auto_pass_applies(seat, prompt):
                    return
                try:
                    await self.submit(seat.index, prompt["seq"], {"pass": True}, _internal=True)
                except SessionError:
                    return
                continue
            try:
                if hasattr(seat.ai, "account"):
                    seat.ai.account = self.owner  # planning is limited per account (src/services/duel/planning.py)
                choice = seat.ai.decide(prompt, self.view(seat.index))
                if inspect.isawaitable(choice):
                    choice = await choice  # planning runs in a worker process; the loop stays free meanwhile
            except Exception:
                logger.exception("AI decision failed; using a generic answer")
                choice = generic_choice(prompt)
            try:
                await self.submit(seat.index, prompt["seq"], choice, _internal=True)
            except SessionError as exc:
                if exc.code not in ("invalid_choice", "rejected"):
                    logger.warning("AI stopped: %s", exc)
                    return
                try:
                    await self.submit(seat.index, prompt["seq"], generic_choice(prompt), _internal=True)
                except SessionError as exc2:
                    logger.warning("AI could not answer %s: %s", prompt["type"], exc2)
                    if self.status == "active":
                        async with self._lock:
                            await self._finish({"winner": self.engine_player(1 - seat.index), "reason": -2,
                                                "reason_text": "computer opponent could not answer",
                                                "turns": self.state.get("turn", 0)})
                    return
            if guard % 20 == 0:
                await asyncio.sleep(0)

    @staticmethod
    def _auto_pass_applies(seat: Seat, prompt: Dict[str, Any]) -> bool:
        return bool(seat.auto_pass and prompt.get("type") == "select_chain" and not prompt.get("chains")
                    and not prompt.get("forced"))

    async def submit(self, seat_index: int, seq: int, choice: Dict[str, Any], _internal: bool = False) -> None:
        """Answer the pending prompt for ``seat_index``. Raises SessionError when not allowed."""
        async with self._lock:
            if self.status != "active":
                raise SessionError("finished", "the duel is not running")
            if not self.prompt:
                raise SessionError("no_prompt", "no decision is pending")
            if self.seat_of_engine_player(self.prompt["player"]) != seat_index:
                raise SessionError("not_your_turn", "it is not your decision")
            if not isinstance(seq, int) or seq != self.prompt["seq"]:
                raise SessionError("stale_prompt", "this decision was already answered")
            seat = self.seats[seat_index]
            if seat.time_left is not None and self.prompt_since:
                seat.time_left -= time.time() - self.prompt_since
                if seat.time_left <= 0:
                    await self._finish({"winner": self.engine_player(1 - seat_index), "reason": WIN_REASON_TIMEOUT,
                                        "reason_text": "time limit", "turns": self.state.get("turn", 0)})
                    raise SessionError("timeout", "your time ran out")
            t0 = time.perf_counter()
            try:
                reply = await self.worker.request("respond", seq=seq, choice=choice)
            except WorkerError as exc:
                if exc.code in ("invalid_choice", "stale_prompt", "no_prompt"):
                    self.stats["rejected"] += 1
                    raise SessionError(exc.code, str(exc)) from exc
                await self._fail(f"duel engine failure: {exc}")
                raise SessionError("engine_failure", str(exc)) from exc
            dt = (time.perf_counter() - t0) * 1000
            self.stats["responses"] += 1
            self.stats["total_latency_ms"] += dt
            self.stats["max_latency_ms"] = max(self.stats["max_latency_ms"], dt)
            self.last_activity = time.time()
            rejected = any(e.get("type") == "rejected" for e in reply.get("events") or [])
            await self._apply(reply)
            if rejected:
                self.stats["rejected"] += 1
                raise SessionError("rejected", "the duel engine rejected this choice")

    async def surrender(self, seat_index: int) -> None:
        async with self._lock:
            if self.status != "active":
                return
            await self._finish({"winner": self.engine_player(1 - seat_index), "reason": WIN_REASON_SURRENDER,
                                "reason_text": "surrender", "turns": self.state.get("turn", 0)})

    async def check_timers(self) -> None:
        """Time banks and disconnect grace (called periodically by the manager)."""
        if self.status != "active":
            return
        now = time.time()
        if self.prompt and self.time_bank:
            si = self.seat_of_engine_player(self.prompt["player"])
            seat = self.seats[si]
            if seat.kind == "human" and seat.time_left is not None and self.prompt_since:
                if seat.time_left - (now - self.prompt_since) <= 0:
                    async with self._lock:
                        await self._finish({"winner": self.engine_player(1 - si), "reason": WIN_REASON_TIMEOUT,
                                            "reason_text": "time limit", "turns": self.state.get("turn", 0)})
                    return
        if self.mode == "multiplayer":
            for seat in self.seats:
                if seat.kind == "human" and seat.connections <= 0 and seat.disconnected_at \
                        and now - seat.disconnected_at > self.disconnect_grace:
                    async with self._lock:
                        await self._finish({"winner": self.engine_player(1 - seat.index),
                                            "reason": WIN_REASON_DISCONNECT, "reason_text": "opponent disconnected",
                                            "turns": self.state.get("turn", 0)})
                    return

    def connect(self, seat_index: int) -> None:
        seat = self.seats[seat_index]
        seat.connections += 1
        seat.disconnected_at = None
        self._notify()

    def disconnect(self, seat_index: int) -> None:
        seat = self.seats[seat_index]
        seat.connections = max(0, seat.connections - 1)
        if seat.connections == 0:
            seat.disconnected_at = time.time()
        self._notify()

    async def _finish(self, result: Dict[str, Any]) -> None:
        if self.status in ("finished", "error"):
            return
        self.status = "finished"
        self.ended_at = time.time()
        winner_player = result.get("winner")
        result = dict(result)
        result["winner_seat"] = None if winner_player is None else self.seat_of_engine_player(winner_player)
        self.result = result
        self.prompt = None
        record = None
        if self.worker and self.worker.alive:
            try:
                record = (await self.worker.request("record", timeout=10)).get("record")
            except WorkerError:
                record = None
            await self.worker.close()
        try:
            history.record_duel(self.summary(), {"summary": self.summary(), "record": record,
                                                 "seats": [s.public() for s in self.seats]}, owner=self.owner)
        except OSError:
            logger.exception("could not store duel history")
        self._notify()

    async def close(self) -> None:
        if self._ai_task and not self._ai_task.done():
            self._ai_task.cancel()
            try:
                await self._ai_task
            except (asyncio.CancelledError, Exception):
                pass
        if self.worker:
            await self.worker.close()

    # ------------------------------------------------------------- views
    def summary(self) -> Dict[str, Any]:
        comps = self.manifest.get("components", {})
        ws = self.result.get("winner_seat") if self.result else None
        return {
            "id": self.id, "mode": self.mode, "format": self.format.key,
            "participants": [{"name": s.name, "kind": s.kind, "deck": s.deck_name} for s in self.seats],
            "winner": None if ws is None else self.seats[ws].name,
            "winner_seat": ws, "reason": (self.result or {}).get("reason_text"),
            "started": self.started_at, "ended": self.ended_at,
            "duration_s": round((self.ended_at or time.time()) - (self.started_at or self.created_at), 1),
            "turns": (self.result or {}).get("turns", self.state.get("turn", 0)),
            "engine_bundle": self.manifest.get("id"),
            "engine_version": (comps.get("core") or {}).get("resolved", "").split(" ")[0][:12],
            "scripts_version": (comps.get("scripts") or {}).get("resolved", "").split(" ")[0][:12],
            "database_version": (comps.get("cdb") or {}).get("resolved", "").split(" ")[0][:12],
            "first_player_seat": self.first_player,
        }

    def view(self, seat_index: Optional[int]) -> Dict[str, Any]:
        """Everything a participant at ``seat_index`` may see (None = public observer)."""
        engine_viewer = None if seat_index is None else self.engine_player(seat_index)
        state = redact_snapshot(self.state, engine_viewer) if self.state else {}
        prompt = redact_prompt(self.prompt, engine_viewer)
        log = redact_events(self.log[-MAX_LOG:], engine_viewer)
        return {
            "id": self.id, "mode": self.mode, "status": self.status, "format": self.format.key,
            "format_label": self.format.label, "seat": seat_index, "engine_player": engine_viewer,
            "seats": [s.public() for s in self.seats], "state": state, "prompt": prompt, "log": log,
            "result": self.result, "error": self.error,
            "waiting_for": None if not self.prompt else self.seat_of_engine_player(self.prompt["player"]),
            "prompt_since": self.prompt_since,
        }
