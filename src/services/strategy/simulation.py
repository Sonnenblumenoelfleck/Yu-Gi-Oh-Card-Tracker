"""Whole duels between computer opponents, to judge decks by results (docs/StrategicAI.md).

One function for every feature that judges a deck by playing it: automated deck evaluation, the Deck Generator's
simulation-driven optimisation and the benchmark tool. Duels run through ``DuelSession`` exactly as in the app
(redacted views, the AI loop, the planner pool), so a simulated opponent knows no more than a person would.

Limits: ``OPENYUGI_SIMULATIONS`` simulations at a time for the server (default one), each in the memory budget's
slot for expensive work (one such job at a time in Low Memory mode), one per account; their opponents plan in the
planner pool like every computer opponent (src/services/duel/planning.py). A simulation reports its progress, can be
stopped at any time, and then returns what it measured so far.
"""
from __future__ import annotations

import asyncio
import math
import os
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

MAX_TURNS = 30
MAX_SECONDS_PER_DUEL = 900.0
MAX_DUELS = 400

Progress = Callable[[Dict[str, Any]], None]
Stop = Callable[[], bool]


def _limit() -> int:
    try:
        return max(1, min(4, int(os.environ.get("OPENYUGI_SIMULATIONS", "1") or 1)))
    except ValueError:
        return 1


_server: Optional[asyncio.Semaphore] = None
_accounts: Dict[str, asyncio.Lock] = {}


def _slots() -> asyncio.Semaphore:
    global _server
    if _server is None:
        _server = asyncio.Semaphore(_limit())
    return _server


def wilson(wins: int, games: int, z: float = 1.96) -> List[float]:
    """The 95 % confidence interval of a win rate (Wilson score), so that few duels are not read as certainty."""
    if games <= 0:
        return [0.0, 1.0]
    p = wins / games
    denominator = 1 + z * z / games
    centre = (p + z * z / (2 * games)) / denominator
    half = z * math.sqrt(p * (1 - p) / games + z * z / (4 * games * games)) / denominator
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


async def play(deck_a: Dict[str, Any], deck_b: Dict[str, Any], kind_a: str, kind_b: str, seed: int, first: int, *,
               owner: Optional[str] = None, max_turns: int = MAX_TURNS, format_key: str = "unrestricted",
               stop: Optional[Stop] = None) -> Dict[str, Any]:
    """One duel between two computer opponents. ``winner`` is the seat (0 for ``deck_a``), None for a draw."""
    from src.services.duel.engine_cards import current_bundle
    from src.services.duel.formats import get_format
    from src.services.duel.session import DuelSession, Seat

    seats = [Seat(0, kind_a, "A", deck_a.get("name", "A")), Seat(1, kind_b, "B", deck_b.get("name", "B"))]
    decks = [{"name": deck_a.get("name", "A"), "main": list(deck_a["main"]), "extra": list(deck_a.get("extra") or [])},
             {"name": deck_b.get("name", "B"), "main": list(deck_b["main"]), "extra": list(deck_b.get("extra") or [])}]
    session = DuelSession(mode="ai", fmt=get_format(format_key), bundle_dir=current_bundle(), seats=seats, decks=decks,
                          seed=[seed * 7 + 1, seed * 13 + 3, seed * 17 + 5, seed * 19 + 7], first_player=first)
    session.owner = owner
    t0 = time.perf_counter()
    await session.start()
    stopped = False
    while session.status == "active":
        await asyncio.sleep(0.05)
        if (session.state or {}).get("turn", 0) > max_turns or time.perf_counter() - t0 > MAX_SECONDS_PER_DUEL:
            break
        if stop is not None and stop():
            stopped = True
            break
    turns = (session.state or {}).get("turn", 0)
    result = session.result
    if session.status == "active":
        session.status = "finished"
        if session._ai_task:
            session._ai_task.cancel()
        if session.worker:
            await session.worker.kill("simulation ended the duel")
    winner = None
    if result and result.get("winner") in (0, 1):
        winner = session.seat_of_engine_player(result["winner"])
    stats = []
    for seat in session.seats:
        s = getattr(seat.ai, "stats", None)
        stats.append(dict(s, trace=list(getattr(seat.ai, "trace", []))[-120:]) if s else {})
    return {"seed": seed, "first": first, "winner": winner, "stopped": stopped,
            "reason": (result or {}).get("reason_text") or (result or {}).get("reason"), "turns": turns,
            "seconds": round(time.perf_counter() - t0, 2), "engine_ms": round(session.engine_ms, 1), "ai": stats,
            "error": session.error}


async def simulate(deck: Dict[str, Any], opponents: Sequence[Dict[str, Any]], *, seeds: int = 2, level: str = "normal",
                   opponent_kind: Optional[str] = None, owner: Optional[str] = None, seed: int = 1,
                   max_turns: int = MAX_TURNS, on_progress: Optional[Progress] = None, stop: Optional[Stop] = None,
                   parallel: int = 1, play_fn: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """``deck`` against each of ``opponents``, every seed with each side going first once, both sides played by the
    strategic opponent of ``level`` (or ``opponent_kind`` for the other side). Returns the results so far when
    ``stop()`` becomes true."""
    from src.services import memory_budget

    kind = f"strategic-{level}" if level != "basic" else "basic"
    other = opponent_kind or kind
    games = [(i, s, first) for i in range(len(opponents)) for s in range(seed, seed + seeds) for first in (0, 1)]
    if len(games) > MAX_DUELS:
        raise ValueError(f"at most {MAX_DUELS} duels per simulation")
    play_one = play_fn or play
    report: Dict[str, Any] = {"deck": deck.get("name"), "level": level, "opponent_kind": other, "planned": len(games),
                              "played": 0, "stopped": False, "opponents": [], "errors": 0}
    per: List[Dict[str, Any]] = [{"name": o.get("name"), "wins": 0, "losses": 0, "draws": 0, "turns": []} for o in opponents]
    lock = _accounts.setdefault(owner or "-", asyncio.Lock())
    t0 = time.perf_counter()
    async with lock, _slots(), memory_budget.heavy("duel simulation"):
        queue: asyncio.Queue = asyncio.Queue()
        for game in games:
            queue.put_nowait(game)

        async def worker() -> None:
            while not queue.empty():
                if stop is not None and stop():
                    report["stopped"] = True
                    return
                i, s, first = queue.get_nowait()
                try:
                    res = await play_one(deck, opponents[i], kind, other, s, first, owner=owner, max_turns=max_turns, stop=stop)
                except Exception as exc:  # one failing duel is counted, the simulation goes on
                    report["errors"] += 1
                    res = {"winner": None, "turns": 0, "error": f"{type(exc).__name__}: {exc}", "stopped": False}
                if res.get("stopped"):
                    report["stopped"] = True
                    return
                rec = per[i]
                rec["wins" if res["winner"] == 0 else "losses" if res["winner"] == 1 else "draws"] += 1
                rec["turns"].append(res.get("turns", 0))
                report["played"] += 1
                if on_progress is not None:
                    on_progress({"played": report["played"], "planned": len(games)})

        await asyncio.gather(*(worker() for _ in range(max(1, min(parallel, 4)))))
    for rec in per:
        decided = rec["wins"] + rec["losses"]
        rec["win_rate"] = round(rec["wins"] / decided, 3) if decided else None
        rec["interval"] = wilson(rec["wins"], decided)
        rec["turns_median"] = sorted(rec["turns"])[len(rec["turns"]) // 2] if rec["turns"] else None
        del rec["turns"]
    wins, losses = sum(r["wins"] for r in per), sum(r["losses"] for r in per)
    report.update(opponents=per, wins=wins, losses=losses, draws=sum(r["draws"] for r in per),
                  win_rate=round(wins / (wins + losses), 3) if wins + losses else None, interval=wilson(wins, wins + losses),
                  seconds=round(time.perf_counter() - t0, 1))
    return report
