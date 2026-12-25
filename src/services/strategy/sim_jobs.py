"""Duel simulations as jobs of an account (REST /api/v1/simulations and the MCP tools ``sim_``).

A job plays the shared simulation (src/services/strategy/simulation.py) with decks of the account's own library.
Only the account that started a job sees it, its result and can stop it: for every other account, administrators
included, it does not exist. Jobs are kept in memory (the last ``KEPT`` per account) until the server restarts.
"""
from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any, Dict, List, Optional

KEPT = 10
MAX_OPPONENTS = 5
MAX_SEEDS = 10
LEVELS = ("easy", "normal", "hard", "basic")


class SimulationRefused(ValueError):
    pass


class SimulationJobs:
    def __init__(self) -> None:
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._tasks: Dict[str, asyncio.Task] = {}

    def _own(self, owner: Optional[str]) -> List[Dict[str, Any]]:
        return [j for j in self._jobs.values() if j["owner"] == owner]

    def get(self, job_id: str, owner: Optional[str]) -> Optional[Dict[str, Any]]:
        job = self._jobs.get(job_id)
        return job if job is not None and job["owner"] == owner else None  # another account's: none at all

    def list(self, owner: Optional[str]) -> List[Dict[str, Any]]:
        return sorted(self._own(owner), key=lambda j: -j["started"])

    def start(self, owner: Optional[str], deck: str, opponents: List[str], *, seeds: int = 2, level: str = "easy",
              loader=None) -> Dict[str, Any]:
        if level not in LEVELS:
            raise SimulationRefused(f"Level must be one of: {', '.join(LEVELS)}")
        if not 1 <= int(seeds) <= MAX_SEEDS:
            raise SimulationRefused(f"Seeds must be between 1 and {MAX_SEEDS}")
        if not 1 <= len(opponents) <= MAX_OPPONENTS:
            raise SimulationRefused(f"Between 1 and {MAX_OPPONENTS} opponents")
        if any(j["status"] in ("queued", "running") for j in self._own(owner)):
            raise SimulationRefused("A simulation of yours is under way; wait for it or stop it")
        load = loader or _load_own_deck
        mine = load(deck)
        theirs = [load(name) for name in opponents]
        for d in [mine] + theirs:
            if not 40 <= len(d["main"]) <= 60:
                raise SimulationRefused(f"{d['name']}: the Main Deck must have 40 to 60 cards")
        job = {"id": secrets.token_hex(8), "owner": owner, "status": "queued", "started": time.time(), "deck": mine["name"],
               "opponents": [d["name"] for d in theirs], "seeds": int(seeds), "level": level, "played": 0,
               "planned": 2 * int(seeds) * len(theirs), "result": None, "error": None}
        self._jobs[job["id"]] = job
        for old in self.list(owner)[KEPT:]:
            self._jobs.pop(old["id"], None)
        self._tasks[job["id"]] = asyncio.get_running_loop().create_task(self._run(job, mine, theirs))
        return job

    async def _run(self, job: Dict[str, Any], mine: Dict[str, Any], theirs: List[Dict[str, Any]]) -> None:
        from src.services.strategy.simulation import simulate

        def progress(p: Dict[str, Any]) -> None:
            job["status"], job["played"] = "running", p["played"]
        try:
            job["status"] = "running"
            report = await simulate(mine, theirs, seeds=job["seeds"], level=job["level"], owner=job["owner"],
                                    on_progress=progress, stop=lambda: job["status"] == "stopping")
            job["result"] = report
            job["status"] = "stopped" if report.get("stopped") else "done"
        except Exception as exc:  # reported on the job; the server goes on
            job["status"], job["error"] = "error", f"{type(exc).__name__}: {exc}"
        finally:
            self._tasks.pop(job["id"], None)

    def stop(self, job_id: str, owner: Optional[str]) -> bool:
        job = self.get(job_id, owner)
        if job is None:
            return False
        if job["status"] in ("queued", "running"):
            job["status"] = "stopping"
        return True


def _load_own_deck(name: str) -> Dict[str, Any]:
    """A deck of the account's own library (the per-account persistence of the request)."""
    from src.services.duel.decks import load_saved_deck
    try:
        deck = load_saved_deck(str(name))
    except Exception:
        raise SimulationRefused(f"No such deck: {name}") from None
    return {"name": deck.name, "main": list(deck.main), "extra": list(deck.extra)}


simulation_jobs = SimulationJobs()
