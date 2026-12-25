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

from src.services import memory_budget
from src.services.advisor.mechanics import MechanicRules
from src.services.history.editions import REGIONS
from src.services.history.filters import HistoryFilter, compile_filter
from src.services.child_env import child_env
from src.services.generator import engine_lines
from src.services.generator.budgets import budget_for
from src.services.generator.validate import validate_deck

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
EFFORT_TIME = {"fast": 10, "balanced": 30, "deep": 90, "advanced": 90, "expert": 240, "custom": 90}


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


PER_ACCOUNT = 2  # multi-user (fork): generations one account may have queued or running at once


class TooManyJobs(RuntimeError):
    """The account has as many generations under way as it may."""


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
    owner: Optional[str] = None  # multi-user (fork): the account that started it; only it sees, cancels and saves it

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
        budget = budget_for(effort, settings.get("custom"))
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
            "effort": budget["static"], "effort_budget": budget["name"], "seed": int(settings.get("seed") or 1),
            "time_budget": float(settings.get("time_budget") or EFFORT_TIME.get(budget["name"], 30)),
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
        from src.core.actor_context import get_current_actor

        owner = get_current_actor().user_id
        if owner is not None and sum(1 for j in self.jobs.values() if j.owner == owner and j.status in ("queued", "running")) >= PER_ACCOUNT:
            raise TooManyJobs(f"You have {PER_ACCOUNT} generations under way; wait for one or stop it")
        job = Job(uuid.uuid4().hex[:12], op, {}, settings=dict(settings), owner=owner)
        self.jobs[job.id] = job
        job.task = asyncio.ensure_future(self._run_job(job))  # in the starter's context: its own collections
        # keep the registry small: the last ones of each account, so that one account's jobs never push out another's
        own = [j for j in self.jobs.values() if j.owner == job.owner]
        for old in sorted(own, key=lambda j: j.started)[:-10]:
            if old.status in ("done", "cancelled", "error"):
                self.jobs.pop(old.id, None)
        return job

    def own_job(self, job_id: str) -> Optional[Job]:
        """The job, if the current account started it (another account's is not found)."""
        from src.core.actor_context import get_current_actor

        job = self.jobs.get(job_id)
        return job if job is not None and job.owner == get_current_actor().user_id else None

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
                def waiting(what: str) -> None:
                    job.message = f"Waiting for {what} (Low Memory mode: one expensive job at a time)"

                async with memory_budget.heavy("deck generation", on_wait=waiting):
                    res = await self._worker(job, req, timeout=float(req["time_budget"]) + 60)
            if res is None:
                return
            if job.op == "generate" and not res.get("cancelled"):
                res["report"] = report
                res["settings"] = {k: v for k, v in job.settings.items() if k not in ("prices",)}
                await self._post_process(job, req, res)
            job.result = res
            if job.status != "cancelled":            # a cancel during post-processing stays a cancel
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
        job = self.own_job(job_id)
        if job is None or job.status not in ("queued", "running"):
            return False
        job.status = "cancelled"
        if job.proc is not None and job.proc.returncode is None:
            proc = job.proc
            try:
                proc.terminate()                          # cooperative first
                await asyncio.wait_for(proc.wait(), 3)
            except (asyncio.TimeoutError, ProcessLookupError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await asyncio.wait_for(proc.wait(), 5)    # return only once the worker is really gone
        elif job.task is not None and not job.task.done():
            # engine analysis / improvement phase: cancel the task; the duel workers it started
            # are closed in their finally blocks
            job.task.cancel()
        return True

    # ------------------------------------------------------------------ post-processing
    async def _post_process(self, job: Job, req: Dict[str, Any], res: Dict[str, Any]) -> None:
        settings = job.settings
        res["collection_revision"] = job.revision
        budget = budget_for(settings.get("effort") or self.cfg("generator_effort"), settings.get("custom"))
        res["budget"] = {k: budget.get(k) for k in ("name", "label", "time", "opening", "lines", "rounds", "duels")}
        validate = settings.get("engine_validation", self.cfg("generator_engine_validation"))
        ix = self.advisor._index or self.advisor._load()
        # 1. independent constraint validation of every final proposal (never skipped)
        kept = []
        for d in res.get("decks") or []:
            problems = validate_deck(ix, d, req)
            d["validation"] = {"ok": not problems, "problems": problems}
            if problems:
                res.setdefault("notes", []).append(f"{d['name']} withheld: failed independent validation "
                                                   f"({problems[0]}).")
                logger.error("generator produced an invalid deck: %s", problems)
            else:
                kept.append(d)
        res["decks"] = decks = kept
        deadline = job.started + float(budget["time"]) + 30
        seed = int(req["seed"])
        used_engine = False
        # 2. engine opening hands (legal first actions) for the best proposals
        if validate and decks and budget["opening"]:
            job.stage, job.fraction = "Engine: opening hands", 0.86
            for d in decks[:budget["opening_decks"]]:
                if job.status == "cancelled" or time.time() > deadline:
                    break
                if not 40 <= len(d["main"]) <= 60:
                    continue
                sim = await self.advisor.simulate({"main": d["main"], "extra": d["extra"]}, None,
                                                  hands=budget["opening"], seed=seed)
                d["engine"] = sim.get("before") if sim.get("ok") else {"error": sim.get("error")}
                used_engine = used_engine or bool(sim.get("ok"))
        # 3. multi-step engine lines (advanced / expert / custom)
        lines = budget.get("lines")
        if validate and decks and lines:
            job.stage, job.fraction = "Engine: multi-step lines", 0.9
            for d in decks[:lines["decks"]]:
                if job.status == "cancelled" or time.time() > deadline:
                    break
                await self._lines(d, lines, seed, deadline)
                used_engine = used_engine or bool((d.get("engine") or {}).get("lines"))
        # 4. iterative improvement guided by the measured lines (and, with duels, by a direct comparison)
        if validate and decks and lines and budget["rounds"] and used_engine:
            await self._improve(job, req, res, budget, deadline)
        # 5. whole simulated duels of the final proposals (src/services/strategy/simulation.py)
        if validate and decks and budget.get("duels") and budget["duels"].get("seeds"):
            await self._duels(job, res, budget["duels"], seed, deadline)
        res["engine_validation"] = used_engine

    def _gauntlet(self, settings: Dict[str, Any], deck: Dict[str, Any], others: List[Dict[str, Any]],
                  wanted: int) -> List[Dict[str, Any]]:
        """Opponents of a proposal: the decks the user chose (``gauntlet``, from the own deck library), then the
        other proposals of this run."""
        out: List[Dict[str, Any]] = []
        for deck_id in (settings or {}).get("gauntlet") or []:
            try:
                from src.services.duel.decks import load_saved_deck
                chosen = load_saved_deck(str(deck_id))
                out.append({"name": chosen.name, "main": list(chosen.main), "extra": list(chosen.extra)})
            except Exception as exc:  # a deck that is gone or unreadable: said, and left out
                logger.info("A gauntlet deck could not be loaded: %s", exc)
        for other in others:
            if other is not deck and 40 <= len(other["main"]) <= 60:
                out.append({"name": other.get("name") or other.get("id"), "main": other["main"], "extra": other["extra"]})
        return out[:max(1, wanted)]

    async def _duels(self, job: Job, res: Dict[str, Any], duels: Dict[str, Any], seed: int, deadline: float) -> None:
        from src.services.strategy.simulation import simulate
        decks = res["decks"]
        stop = lambda: job.status == "cancelled" or time.time() > deadline - 5  # noqa: E731
        for pos, d in enumerate(decks[: int(duels.get("decks", 3))]):
            if stop() or not 40 <= len(d["main"]) <= 60:
                break
            opponents = self._gauntlet(job.settings, d, decks, int(duels.get("opponents", 2)))
            if not opponents:
                continue
            job.stage, job.message = f"Engine: simulated duels of proposal {pos + 1}", ""

            def progress(p: Dict[str, Any]) -> None:
                job.message = f"{p['played']} of {p['planned']} duels"
            try:
                report = await simulate({"name": d.get("name"), "main": d["main"], "extra": d["extra"]}, opponents,
                                        seeds=int(duels["seeds"]), level=str(duels.get("level", "easy")), owner=job.owner,
                                        seed=seed, on_progress=progress, stop=stop)
            except Exception as exc:
                d.setdefault("engine", {})["duels_error"] = f"{type(exc).__name__}: {exc}"
                continue
            d.setdefault("engine", {})["duels"] = {
                k: report.get(k) for k in ("played", "planned", "stopped", "wins", "losses", "draws", "win_rate", "interval",
                                           "level", "opponents", "seconds")}

    async def _head_to_head(self, job: Job, cand: Dict[str, Any], best: Dict[str, Any], seeds: int, seed: int,
                            deadline: float) -> Optional[Dict[str, Any]]:
        """The candidate against the deck it would replace, the same seeds from both sides."""
        from src.services.strategy.simulation import simulate
        stop = lambda: job.status == "cancelled" or time.time() > deadline - 5  # noqa: E731
        try:
            report = await simulate({"name": "candidate", "main": cand["main"], "extra": cand["extra"]},
                                    [{"name": "current", "main": best["main"], "extra": best["extra"]}], seeds=seeds,
                                    level="easy", owner=job.owner, seed=seed + 4242, stop=stop)
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}
        return {k: report.get(k) for k in ("played", "planned", "stopped", "wins", "losses", "draws", "win_rate", "interval")}

    def _roles(self, d: Dict[str, Any]) -> Dict[str, Set[int]]:
        ix = self.advisor._index
        from src.services.advisor.recommender import DeckProfile
        prof = DeckProfile(ix, d["main"], d["extra"])
        out = {"starter": set(), "interaction": set(), "payoff": set(int(c) for c in d["extra"])}
        canon = {}
        for c in d["main"] + d["extra"]:
            r = ix.idx(c)
            if r is not None:
                canon.setdefault(r, set()).add(int(c))
        for r, roles in prof.roles.items():
            codes = canon.get(r, {int(ix.ids[r])})
            if "starter" in roles:
                out["starter"] |= codes
            if roles & {"interruption", "hand_trap"}:
                out["interaction"] |= codes
            if "boss" in roles:
                out["payoff"] |= codes
        return out

    async def _lines(self, d: Dict[str, Any], lines: Dict[str, Any], seed: int, deadline: float) -> Optional[Dict]:
        if not 40 <= len(d["main"]) <= 60:
            return None
        roles = self._roles(d)
        ix = self.advisor._index
        names = lambda c: ix.names[ix.idx(int(c))] if ix.idx(int(c)) is not None else str(c)  # noqa: E731
        budget_s = max(10.0, min(lines["hands"] * 1.5 + 10, deadline - time.time()))
        res = await engine_lines.explore({"main": d["main"], "extra": d["extra"]}, hands=lines["hands"],
                                         beam=lines["beam"], depth=lines["depth"], seed=seed,
                                         interaction=roles["interaction"], payoff=roles["payoff"],
                                         time_limit=budget_s)
        d.setdefault("engine", {})
        if not res.get("ok"):
            d["engine"]["lines_error"] = res.get("error")
            return None
        summary = engine_lines.summarize(res, roles["starter"], names, goal=d.get("goal_key") or "balanced")
        summary["verified_routes"] = engine_lines.mark_verified_routes(d, res)
        d["engine"]["lines"] = summary
        return summary

    async def _improve(self, job: Job, req: Dict[str, Any], res: Dict[str, Any], budget: Dict[str, Any],
                       deadline: float) -> None:
        """Iterative optimisation: rebuild the same strategy while avoiding cards the engine never used
        (or never could play), measure the variant on the same seeds, keep it only when it is better."""
        lines = budget["lines"]
        seed = int(req["seed"])
        ix = self.advisor._index
        decks = res["decks"]
        log: List[Dict[str, Any]] = []
        for pos, d in enumerate(list(decks[:lines["decks"]])):
            base = (d.get("engine") or {}).get("lines")
            if not base or base.get("engine_score") is None or not d.get("strategy_key"):
                continue
            best, best_sum = d, base
            avoid: Set[int] = set(int(c) for c in req.get("avoid") or [])
            for rnd in range(int(budget["rounds"])):
                if job.status == "cancelled" or time.time() > deadline - 10:
                    break
                roles = self._roles(best)
                # unused in the measured first turns, but core cards of the strategy are kept (they may
                # matter on later turns, e.g. burn or recursion) unless the engine never let them be played
                rel_map = best.get("card_relevance") or {}
                unused = set(engine_lines.dead_in_lines(best_sum, roles["interaction"]))
                dead = {c for c in unused if rel_map.get(str(c)) != "core"}
                dead |= set(int(c) for c in (best.get("engine") or {}).get("never_playable") or [])
                dead -= roles["payoff"]
                if not dead - avoid:
                    break
                avoid |= dead
                job.stage = f"Improving proposal {pos + 1} (round {rnd + 1})"
                req2 = dict(req, op="generate", avoid=sorted(avoid), only_strategy=best["strategy_key"], count=1,
                            seed=seed + 101 * (rnd + 1), time_budget=min(30.0, float(req["time_budget"])))
                res2 = await self._worker(job, req2, timeout=float(req2["time_budget"]) + 60)
                cand = ((res2 or {}).get("decks") or [None])[0]
                if not cand or validate_deck(ix, cand, req):
                    continue
                cand_sum = await self._lines(cand, lines, seed, deadline)
                if not cand_sum or cand_sum.get("engine_score") is None:
                    continue
                gain = cand_sum["engine_score"] - best_sum["engine_score"]
                n = max(1, cand_sum["passive"]["hands"])
                se = ((best_sum["passive"]["boss_rate"] * (1 - best_sum["passive"]["boss_rate"])) / n) ** 0.5
                worse_boss = cand_sum["passive"]["boss_rate"] < best_sum["passive"]["boss_rate"] - se
                pair = engine_lines.paired(best_sum, cand_sum)
                entry = {"proposal": d["id"], "round": rnd + 1, "gain": round(gain, 3), "paired": pair,
                         "avoided": sorted(avoid), "accepted": False}
                log.append(entry)
                # 1. clearly better on the optimisation hands (paired, beyond noise)
                if not (gain > 0.03 and not worse_boss and pair["t"] >= 1.5):
                    continue
                # 2. independent confirmation on hands neither deck was optimised on
                if time.time() > deadline - 10:
                    entry["note"] = "no time left for the confirmation run"
                    continue
                conf_seed = seed + 7777
                orig_conf = best.get("_confirm") or await self._lines(dict(best), lines, conf_seed, deadline)
                cand_conf = await self._lines(dict(cand), lines, conf_seed, deadline)
                if not orig_conf or not cand_conf:
                    continue
                best["_confirm"] = orig_conf
                cpair = engine_lines.paired(orig_conf, cand_conf)
                entry["confirmation"] = {"gain": round(cand_conf["engine_score"] - orig_conf["engine_score"], 3),
                                         "paired": cpair}
                if cand_conf["engine_score"] > orig_conf["engine_score"] and cpair["mean"] > 0:
                    h2h = int((budget.get("duels") or {}).get("head_to_head") or 0)
                    if h2h:
                        # 3. it must also beat the deck it replaces in whole duels (more wins than losses; a duel
                        #    comparison that did not finish in time does not count as a win)
                        duel = await self._head_to_head(job, cand, best, h2h, seed, deadline)
                        entry["head_to_head"] = duel
                        if not duel or duel.get("stopped") or duel.get("error") or \
                                not (duel.get("wins", 0) > duel.get("losses", 0)):
                            continue
                    entry["accepted"] = True
                    cand["_confirm"] = cand_conf
                    best, best_sum = cand, cand_sum
            if best is not d:
                best["id"], best["validation"] = d["id"], {"ok": True, "problems": []}
                best["optimization"] = self._diff(d, best, base, best_sum)
                best["optimization"]["confirmation"] = {
                    "original": (d.get("_confirm") or {}).get("engine_score"),
                    "optimized": (best.get("_confirm") or {}).get("engine_score"),
                    "hands": lines["hands"], "note": "independent hands the optimisation never saw"}
                decks[pos] = best
            for x in (d, best):
                x.pop("_confirm", None)
        if log:
            res["optimization_log"] = log

    def _diff(self, orig: Dict[str, Any], new: Dict[str, Any], before: Dict[str, Any],
              after: Dict[str, Any]) -> Dict[str, Any]:
        from collections import Counter
        ix = self.advisor._index
        name = lambda c: ix.names[ix.idx(int(c))] if ix.idx(int(c)) is not None else str(c)  # noqa: E731
        a, b = Counter(orig["main"] + orig["extra"]), Counter(new["main"] + new["extra"])
        usage = before.get("card_usage") or {}
        never = set(int(c) for c in (orig.get("engine") or {}).get("never_playable") or [])
        reasons_new = {c["card_id"]: c.get("reason") for c in (new.get("explanation") or {}).get("cards") or []}
        changes = []
        for cid in sorted(set(a) | set(b), key=lambda c: (b[c] - a[c], name(c))):
            if a[cid] == b[cid]:
                continue
            u = usage.get(str(cid)) or {}
            if b[cid] < a[cid]:
                why = ("never legally playable in the measured opening hands" if cid in never else
                       f"drawn in {u.get('drawn', 0)} measured hands, used by none of the best lines"
                       if u.get("drawn") else "replaced to make room for better-connected cards")
            else:
                why = reasons_new.get(cid) or "fits the strategy better in the re-optimised build"
            changes.append({"card_id": cid, "name": name(cid), "from": a[cid], "to": b[cid], "reason": why})
        p0, p1 = before.get("passive") or {}, after.get("passive") or {}
        n = max(1, p1.get("hands") or 1)
        pair = engine_lines.paired(before, after)
        conf = "high" if pair["t"] >= 3 else "moderate" if pair["t"] >= 2 else "low"
        return {
            "original": {"main": orig["main"], "extra": orig["extra"], "quality": orig["quality"].get("quality"),
                         "engine": before},
            "optimized": {"main": new["main"], "extra": new["extra"], "quality": new["quality"].get("quality"),
                          "engine": after},
            "changes": changes,
            "improvement": {"engine_score": round((after.get("engine_score") or 0) - (before.get("engine_score") or 0), 3),
                            **{k: round(p1.get(k, 0) - p0.get(k, 0), 3) for k in
                               ("boss_rate", "extra_avg", "monsters_avg", "interaction_avg", "searched_avg")},
                            "recovery_boss_rate": round((after.get("recovery_boss_rate") or 0)
                                                        - (before.get("recovery_boss_rate") or 0), 3)},
            "confidence": conf,
            "paired": pair,
            "limitations": (f"Both decks were measured on the same {n} seeded opening hands with the rules engine "
                            "(first turn, bounded beam search, scripted interruption) and the change was confirmed "
                            "on a second, independent set of hands. Small samples, short lines and the heuristic "
                            "end-state score can still miss stronger lines; this is not a win rate."),
        }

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
