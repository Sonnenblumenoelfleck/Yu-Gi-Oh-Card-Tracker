"""Benchmark of the computer opponents: real duels through the app's own duel sessions (docs/StrategicAI.md).

    python tools/duel_benchmark/run.py --decks beatdown_2005,synchro_junk --a strategic-normal --b basic --seeds 4

Each deck plays against itself (a mirror isolates the opponents' play from the decks' strength) unless --cross is
given; every seed is played twice, with each side going first once. Duels run through ``DuelSession`` exactly as in
the app (redacted views, the AI loop, the planner pool). A duel that reaches --max-turns is a draw. The report lists
results per deck, decision latency, plans, fallbacks and the planner pool's figures.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from typing import Any, Dict, List

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)


def load_decks(path: str, names: List[str]) -> Dict[str, Dict[str, Any]]:
    from src.services.duel.engine_cards import card_index, current_bundle  # the app's own index (MIT), not duel_service
    by_name: Dict[str, int] = {}
    for code, card in card_index(current_bundle()).cards.items():
        if not card.alias:
            by_name.setdefault(card.name, code)
    raw = json.load(open(path))
    out = {}
    for name in names:
        spec = raw[name]
        main = [by_name[n] for n, k in spec["main"].items() for _ in range(k)]
        extra = [by_name[n] for n, k in spec["extra"].items() for _ in range(k)]
        out[name] = {"name": name, "main": main, "extra": extra, "era": spec.get("era"), "strategy": spec.get("strategy")}
    return out


async def one_duel(deck_a, deck_b, kind_a: str, kind_b: str, seed: int, first: int, max_turns: int) -> Dict[str, Any]:
    from src.services.duel.engine_cards import current_bundle
    from src.services.duel.formats import get_format
    from src.services.duel.session import DuelSession, Seat
    seats = [Seat(0, kind_a, "A", deck_a["name"]), Seat(1, kind_b, "B", deck_b["name"])]
    decks = [{"name": deck_a["name"], "main": deck_a["main"], "extra": deck_a["extra"]},
             {"name": deck_b["name"], "main": deck_b["main"], "extra": deck_b["extra"]}]
    session = DuelSession(mode="ai", fmt=get_format("unrestricted"), bundle_dir=current_bundle(), seats=seats, decks=decks,
                          seed=[seed * 7 + 1, seed * 13 + 3, seed * 17 + 5, seed * 19 + 7], first_player=first)
    session.owner = f"{seed:016x}{first:016x}"  # an account id of its own (in the temporary folder): the per-account limit applies per duel
    t0 = time.perf_counter()
    await session.start()
    while session.status == "active":
        await asyncio.sleep(0.05)
        if (session.state or {}).get("turn", 0) > max_turns or time.perf_counter() - t0 > 900:
            break
    turns = (session.state or {}).get("turn", 0)
    result = session.result
    if session.status == "active":
        session.status = "finished"
        if session._ai_task:
            session._ai_task.cancel()
        if session.worker:
            await session.worker.kill("benchmark turn limit")
    winner_seat = None
    if result and result.get("winner") in (0, 1):
        winner_seat = session.seat_of_engine_player(result["winner"])
    stats = []
    for seat in session.seats:
        s = getattr(seat.ai, "stats", None)
        stats.append(dict(s, trace=list(getattr(seat.ai, "trace", []))[-120:]) if s else {})
    return {"seed": seed, "first": first, "winner": winner_seat, "reason": (result or {}).get("reason_text") or (result or {}).get("reason"),
            "turns": turns, "seconds": round(time.perf_counter() - t0, 2), "engine_ms": round(session.engine_ms, 1),
            "ai": stats, "error": session.error}


async def main_async(args) -> Dict[str, Any]:
    names = [n.strip() for n in args.decks.split(",") if n.strip()]
    decks = load_decks(args.deck_file, names)
    pairs = [(a, b) for a in names for b in names if a != b] if args.cross else [(n, n) for n in names]
    sem = asyncio.Semaphore(args.parallel)
    report: Dict[str, Any] = {"a": args.a, "b": args.b, "seeds": args.seeds, "max_turns": args.max_turns, "pairs": []}

    async def guarded(pa, pb, seed, first):
        async with sem:
            try:
                return await one_duel(decks[pa], decks[pb], args.a, args.b, seed, first, args.max_turns)
            except Exception as exc:  # one failing duel is reported, the benchmark goes on
                return {"seed": seed, "first": first, "error": f"{type(exc).__name__}: {exc}", "winner": None, "turns": 0, "ai": [{}, {}]}

    for pa, pb in pairs:
        games = await asyncio.gather(*(guarded(pa, pb, seed, first) for seed in range(1, args.seeds + 1) for first in (0, 1)))
        wins_a = sum(1 for g in games if g["winner"] == 0)
        wins_b = sum(1 for g in games if g["winner"] == 1)
        decision = [g["ai"][0].get("max_decision_ms", 0) for g in games if g.get("ai")]
        entry = {"deck_a": pa, "deck_b": pb, "games": len(games), "wins_a": wins_a, "wins_b": wins_b,
                 "draws": len(games) - wins_a - wins_b, "errors": sum(1 for g in games if g.get("error")),
                 "turns_median": statistics.median([g["turns"] for g in games]) if games else 0,
                 "a_plans": sum(g["ai"][0].get("plans", 0) for g in games if g.get("ai")),
                 "a_fallbacks": sum(g["ai"][0].get("fallback", 0) for g in games if g.get("ai")),
                 "a_followed": sum(g["ai"][0].get("followed", 0) for g in games if g.get("ai")),
                 "a_replans": sum(g["ai"][0].get("replans", 0) for g in games if g.get("ai")),
                 "a_max_decision_ms": max(decision) if decision else 0,
                 "a_planned_ms_per_plan": round(sum(g["ai"][0].get("planned_ms", 0) for g in games if g.get("ai")) /
                                                max(1, sum(g["ai"][0].get("plans", 0) for g in games if g.get("ai"))), 1),
                 "games_detail": games}
        report["pairs"].append(entry)
        print(f"{pa} vs {pb}: A {wins_a} / B {wins_b} / draws {entry['draws']} (errors {entry['errors']}), "
              f"turns {entry['turns_median']}, plans {entry['a_plans']}, fallbacks {entry['a_fallbacks']}, "
              f"max decision {entry['a_max_decision_ms']} ms, per plan {entry['a_planned_ms_per_plan']} ms", flush=True)
    from src.services.duel.planning import planner_pool
    report["planner_pool"] = dict(planner_pool.stats)
    await planner_pool.close()
    return report


def main() -> None:
    import logging
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("src.services.duel.planning").setLevel(logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--decks", required=True)
    ap.add_argument("--deck-file", default=os.path.join(REPO, "tools", "duel_benchmark", "decks.json"))
    ap.add_argument("--a", default="strategic-normal")
    ap.add_argument("--b", default="basic")
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--cross", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    args.out = os.path.abspath(args.out) if args.out else ""
    os.environ.setdefault("OPENYUGI_DUEL_DIR", os.path.abspath(os.path.join("data", "duel")))  # before leaving the folder
    data_dir = tempfile.mkdtemp(prefix="oy-bench-")
    os.chdir(data_dir)  # the duels' history goes there, never into data/
    report = asyncio.run(main_async(args))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(report, fh, indent=1)


if __name__ == "__main__":
    main()
