"""Deck Generator service: request preparation, worker jobs, validation, saving.

The UI never blocks: jobs run in ``python -m src.services.generator.worker`` (address-space
limit, nice 10, killed on cancel / timeout), at most ``generator_max_workers`` at a time
(default 1 on a 2-vCPU host). Inputs are prepared from *current* data: the collection
availability index is refreshed (stat/hash check) before every request, and results carry the
collection revision they were computed for, so saving or reporting a deck as owned re-checks
quantities against the current inventory.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from src.services.advisor.mechanics import MechanicRules
from src.services.history.editions import REGIONS
from src.services.history.filters import HistoryFilter, compile_filter
from src.services.child_env import child_env

logger = logging.getLogger(__name__)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

GEN_DEFAULTS: Dict[str, Any] = {
    "generator_collections": [],
    "generator_region": "eu",
    "generator_eligibility": "logical",
    "generator_main_size": 40,
    "generator_goal": "balanced",
    "generator_effort": "balanced",
    "generator_time_budget": 30,
    "generator_max_workers": 1,
    "generator_count": 5,
    "generator_diversity": "balanced",
    "generator_engine_validation": True,
    "generator_memory_mb": 1536,
}
EFFORT_TIME = {"fast": 10, "balanced": 30, "deep": 90}


def _limits(mem_mb: int) -> Callable[[], None]:
    def apply() -> None:
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (mem_mb * 2 ** 20, mem_mb * 2 ** 20))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            os.nice(10)
        except Exception:
            pass
    return apply


@dataclass
class Job:
    id: str
    op: str
    request: Dict[str, Any]
    status: str = "queued"            # queued | running | done | cancelled | error
    stage: str = ""
    fraction: float = 0.0
    message: str = ""
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    proc: Any = None
    task: Optional[asyncio.Task] = None
    revision: int = 0
    settings: Dict[str, Any] = field(default_factory=dict)

    def public(self) -> Dict[str, Any]:
        return {"id": self.id, "op": self.op, "status": self.status, "stage": self.stage,
                "fraction": self.fraction, "message": self.message, "error": self.error,
                "elapsed": round((self.finished or time.time()) - self.started, 1)}


class GeneratorService:
    def __init__(self, sync, advisor_service, edition_service, config_get=None):
        self.sync = sync
        self.advisor = advisor_service
        self.editions = edition_service
        self._cfg = config_get
        self.jobs: Dict[str, Job] = {}
        self._sem: Optional[asyncio.Semaphore] = None
        self._kinds: Optional[Dict[int, int]] = None

    def cfg(self, key: str) -> Any:
        default = GEN_DEFAULTS.get(key)
        if self._cfg is None:
            return default
        try:
            v = self._cfg(key, default)
        except Exception:
            return default
        return default if v is None else v

    # ------------------------------------------------------------------ preparation
    def card_kinds(self) -> Dict[int, int]:
        ix = self.advisor._index
        if ix is None:
            return {}
        if self._kinds is None or len(self._kinds) != ix.n:
            self._kinds = {int(ix.ids[i]): int(ix.kind[i]) for i in range(ix.n)}
        return self._kinds

    def history_rule(self, spec: HistoryFilter):
        return compile_filter(spec, self.editions.index(), self.card_kinds())

    def prepare(self, settings: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Build the worker request from UI settings using *current* inventory (thread-safe, blocking)."""
        ix = self.advisor._index or self.advisor._load()
        if ix is None:
            raise RuntimeError("The Deck Advisor index is not available yet.")
        self.sync.ensure_collections_current()
        revision = self.sync.inventory.revision
        spec = HistoryFilter.from_dict(settings.get("history"))
        rule = self.history_rule(spec)
        report: Dict[str, Any] = {"history": rule.description, "history_errors": rule.errors,
                                  "collection_revision": revision, "eligibility": spec.eligibility}

        def canon(cid: int) -> Optional[int]:
            r = ix.idx(cid)
            return int(ix.ids[r]) if r is not None else None

        eligible: Optional[Set[int]] = None
        excluded: Dict[str, int] = {}
        if spec.active:
            eligible, reasons = rule.eligible_cards(int(ix.ids[i]) for i in range(ix.n) if ix.is_canonical(i))
            excluded = {k: v for k, v in reasons.items() if k not in ("date", "inferred_date", "edition", "all")}
            report["eligible_cards"] = len(eligible)
            report["inferred_dates"] = reasons.get("inferred_date", 0)
        names = settings.get("collections") or None
        printing_ok = None
        if spec.active and spec.eligibility == "strict":
            def printing_ok(p) -> bool:
                c = canon(p.card_id)
                return c is not None and rule.printing_ok(c, p.set_code, p.language)[0]
        owned = self.sync.inventory.owned(names, canon, printing_ok=printing_ok)
        if eligible is not None:
            owned = {k: v for k, v in owned.items() if k in eligible}
        reserved: Dict[int, int] = {}
        if settings.get("reserve_decks"):
            from src.services.advisor.inventory import reserved_cards, subtract
            from src.services.duel.decks import parse_ydk
            paths = [os.path.join(self.advisor.data_dir, "decks", d) for d in settings["reserve_decks"]]
            reserved = reserved_cards(paths, parse_ydk, canon)
            owned = subtract(owned, reserved)
            report["reserved_copies"] = sum(reserved.values())
        ownership = settings.get("ownership", "owned")
        report["owned_cards"] = len(owned)
        report["owned_copies"] = sum(owned.values())
        years = {}
        if spec.region in REGIONS and self.editions.index() is not None:
            ed = self.editions.index()
            for cid in owned:
                d, _c, _e = ed.card_release(cid, spec.region)
                if d:
                    years[str(cid)] = int(d[:4])
        rules = MechanicRules.from_dict(settings.get("mechanics"))
        effort = settings.get("effort") or self.cfg("generator_effort")
        req = {
            "index_path": os.path.join(self.advisor.dir, "index.json.gz"),
            "owned": {str(k): v for k, v in owned.items()},
            "eligible": sorted(eligible) if eligible is not None else None,
            "excluded": excluded, "banlist": settings.get("banlist") or {}, "genesys": bool(settings.get("genesys")),
            "ownership": "any" if ownership == "any" else "owned",
            "prices": settings.get("prices") or {}, "budget": settings.get("budget"),
            "mechanics": rules.as_dict(), "main_size": int(settings.get("main_size") or 40),
            "auto_size": bool(settings.get("auto_size")), "side_size": int(settings.get("side_size") or 0),
            "goal": settings.get("goal") or "balanced", "weights": settings.get("weights") or {},
            "archetype": settings.get("archetype") or None, "mechanic": settings.get("mechanic") or None,
            "count": int(settings.get("count") or 5), "diversity": settings.get("diversity") or "balanced",
            "effort": effort, "seed": int(settings.get("seed") or 1),
            "time_budget": float(settings.get("time_budget") or EFFORT_TIME.get(effort, 30)),
            "simultaneous": bool(settings.get("simultaneous")), "release_year": years,
            "avoid": settings.get("avoid") or [],
        }
        return req, report

    # ------------------------------------------------------------------ jobs
    def _semaphore(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(max(1, int(self.cfg("generator_max_workers"))))
        return self._sem

    def start(self, op: str, settings: Dict[str, Any]) -> Job:
        job = Job(uuid.uuid4().hex[:12], op, {}, settings=dict(settings))
        self.jobs[job.id] = job
        job.task = asyncio.ensure_future(self._run_job(job))
        # keep the registry small
        for old in sorted(self.jobs.values(), key=lambda j: j.started)[:-20]:
            if old.status in ("done", "cancelled", "error"):
                self.jobs.pop(old.id, None)
        return job

    async def _run_job(self, job: Job) -> None:
        try:
            job.stage = "Preparing card pool"
            req, report = await asyncio.to_thread(self.prepare, job.settings)
            req["op"] = job.op
            if job.op == "upgrade":
                req["deck"] = job.settings["deck"]
            job.revision = report["collection_revision"]
            async with self._semaphore():
                if job.status == "cancelled":
                    return
                job.status = "running"
                res = await self._worker(job, req, timeout=float(req["time_budget"]) + 60)
            if res is None:
                return
            if job.op == "generate" and not res.get("cancelled"):
                res["report"] = report
                res["settings"] = {k: v for k, v in job.settings.items() if k not in ("prices",)}
                await self._post_process(job, req, res)
            job.result = res
            job.status = "cancelled" if res.get("cancelled") else "done"
        except asyncio.CancelledError:
            job.status = "cancelled"
        except Exception as exc:
            logger.exception("generator job failed")
            job.status, job.error = "error", str(exc)
        finally:
            job.finished = time.time()
            job.fraction = 1.0 if job.status == "done" else job.fraction

    async def _worker(self, job: Job, req: Dict[str, Any], timeout: float) -> Optional[Dict[str, Any]]:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "src.services.generator.worker", cwd=REPO_ROOT,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=child_env(PYTHONPATH=REPO_ROOT), preexec_fn=_limits(int(self.cfg("generator_memory_mb"))),
            limit=64 * 1024 * 1024)
        job.proc = proc
        proc.stdin.write(json.dumps(req).encode())
        await proc.stdin.drain()
        proc.stdin.close()
        result: Optional[Dict[str, Any]] = None
        deadline = time.time() + timeout
        try:
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise asyncio.TimeoutError()
                line = await asyncio.wait_for(proc.stdout.readline(), remaining)
                if not line:
                    break
                msg = json.loads(line)
                if "progress" in msg:
                    job.stage, job.fraction, job.message = msg["progress"], msg["fraction"], msg.get("message", "")
                elif "result" in msg:
                    result = msg["result"]
                elif "cancelled" in msg:
                    result = {"cancelled": True}
                elif "error" in msg:
                    job.error = msg["error"]
                    logger.warning("generator worker error: %s", msg.get("trace"))
            await asyncio.wait_for(proc.wait(), 10)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            job.status, job.error = "error", "time limit exceeded"
            return None
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            job.proc = None
        if result is None and job.error:
            job.status = "error"
        return result

    async def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job is None or job.status not in ("queued", "running"):
            return False
        job.status = "cancelled"
        if job.proc is not None and job.proc.returncode is None:
            try:
                job.proc.terminate()                      # cooperative first
                await asyncio.wait_for(job.proc.wait(), 3)
            except (asyncio.TimeoutError, ProcessLookupError):
                job.proc.kill()
        return True

    # ------------------------------------------------------------------ post-processing
    async def _post_process(self, job: Job, req: Dict[str, Any], res: Dict[str, Any]) -> None:
        decks = res.get("decks") or []
        settings = job.settings
        res["collection_revision"] = job.revision
        validate = settings.get("engine_validation", self.cfg("generator_engine_validation"))
        effort = req["effort"]
        if validate and effort in ("balanced", "deep") and decks:
            job.stage, job.fraction = "Optional simulation", 0.9
            top = decks if effort == "deep" else decks[:3]
            hands = 200 if effort == "deep" else 100
            for d in top:
                if job.status == "cancelled":
                    return
                if not 40 <= len(d["main"]) <= 60:
                    continue
                sim = await self.advisor.simulate({"main": d["main"], "extra": d["extra"]}, None, hands=hands,
                                                  seed=int(req["seed"]))
                d["engine"] = sim.get("before") if sim.get("ok") else {"error": sim.get("error")}
            if effort == "deep":
                await self._deep_improve(job, req, res)
        res["engine_validation"] = bool(validate and effort in ("balanced", "deep"))

    async def _deep_improve(self, job: Job, req: Dict[str, Any], res: Dict[str, Any]) -> None:
        """Deep mode: penalise Main Deck cards the engine never found playable, re-optimise once."""
        avoid: Set[int] = set()
        for d in res.get("decks") or []:
            stats = (d.get("engine") or {}).get("never_playable") or []
            avoid.update(int(c) for c in stats)
        if not avoid:
            return
        req2 = dict(req, avoid=sorted(avoid), op="generate")
        res2 = await self._worker(job, req2, timeout=float(req["time_budget"]) + 60)
        if res2 and res2.get("decks"):
            res["deep_iteration"] = {"avoided": sorted(avoid), "before": [d["quality"]["quality"] for d in res["decks"]],
                                     "after": [d["quality"]["quality"] for d in res2["decks"]]}

    # ------------------------------------------------------------------ validation and saving
    def revalidate(self, deck: Dict[str, Any], settings: Dict[str, Any]) -> Dict[str, Any]:
        """Check a generated deck against the *current* inventory (blocking; call in a thread)."""
        self.sync.ensure_collections_current()
        req, report = self.prepare(dict(settings, reserve_decks=settings.get("reserve_decks")))
        owned = {int(k): int(v) for k, v in req["owned"].items()}
        ix = self.advisor._index
        need: Dict[int, int] = {}
        for cid in deck["main"] + deck["extra"] + deck.get("side", []):
            r = ix.idx(cid)
            k = int(ix.ids[r]) if r is not None else int(cid)
            need[k] = need.get(k, 0) + 1
        short = {cid: n - owned.get(cid, 0) for cid, n in need.items() if n > owned.get(cid, 0)}
        eligible = set(req["eligible"]) if req["eligible"] is not None else None
        ineligible = [cid for cid in need if eligible is not None and cid not in eligible]
        return {"collection_revision": report["collection_revision"], "short": short,
                "fully_owned": not short, "ineligible": ineligible, "checked": time.strftime("%H:%M:%S")}

    def save(self, deck: Dict[str, Any], name: str, group: str = "main") -> str:
        """Save as a *new* deck file (never overwrites; a numeric suffix is added if needed)."""
        from src.core.models import Deck
        from src.core.persistence import persistence
        safe = "".join(ch for ch in name if ch not in '/\\:*?"<>|').strip() or "Generated deck"
        existing = set(persistence.list_decks(group))
        base, n = safe, 2
        while f"{safe}.ydk" in existing:
            safe = f"{base} ({n})"
            n += 1
        persistence.save_deck(Deck(name=safe, main=list(deck["main"]), extra=list(deck["extra"]),
                                   side=list(deck.get("side") or [])), f"{safe}.ydk", group)
        return safe

    @staticmethod
    def to_ydk(deck: Dict[str, Any]) -> str:
        lines = ["#created by OpenYuGi Deck Generator", "#main", *map(str, deck["main"]), "#extra",
                 *map(str, deck["extra"]), "!side", *map(str, deck.get("side") or [])]
        return "\n".join(lines) + "\n"
