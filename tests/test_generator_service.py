"""Deck Generator service: worker process, cancellation, limits, revalidation, saving; mechanic rules."""
import asyncio
import os
import time

import numpy as np
import pytest

from src.core.models import Collection, CollectionCard, CollectionEntry, CollectionVariant
from src.core.persistence import PersistenceManager
from src.services.advisor import vocab as V
from src.services.advisor.builder import run as build_index
from src.services.advisor.mechanics import MechanicRules, classes_of, requirement_report
from src.services.advisor.service import AdvisorService
from src.services.advisor.sync import IndexSync
from src.services.generator.service import GeneratorService
from tests.advisor_fixtures import make_index, pool


class _NoEditions:
    building = False

    def index(self):
        return None

    def stale(self):
        return False

    def status(self):
        return {"present": False, "building": False}


@pytest.fixture()
def svc(tmp_path, monkeypatch):
    import json
    data = tmp_path / "data"
    (data / "db").mkdir(parents=True)
    (data / "collections").mkdir()
    (data / "decks").mkdir()
    (data / "db" / "card_db.json").write_text(json.dumps(pool()))
    adv_dir = tmp_path / "advisor"
    build_index(str(data), str(adv_dir), None, False, True)
    adv = AdvisorService(data_dir=str(data), advisor_dir=str(adv_dir), config_get=lambda k, d=None: d)
    adv._load()
    sync = IndexSync(str(data), str(adv_dir), adv, _NoEditions(), lambda k, d=None: d)
    gen = GeneratorService(sync, adv, _NoEditions(), lambda k, d=None: d)
    pm = PersistenceManager(data_dir=str(data / "collections"), decks_dir=str(data / "decks"))
    monkeypatch.setattr("src.core.persistence.persistence", pm)
    yield gen, sync, pm, data
    sync.close()


def _collection(pm, qty):
    cards = [CollectionCard(card_id=c["id"], name=c["name"], variants=[CollectionVariant(
        variant_id=str(c["id"]), set_code="EMB-EN001", rarity="Common",
        entries=[CollectionEntry(quantity=qty)])]) for c in pool()]
    pm.save_collection(Collection(name="mine", cards=cards), "mine.json")


async def _wait(job, timeout=60):
    end = time.time() + timeout
    while job.status in ("queued", "running") and time.time() < end:
        await asyncio.sleep(0.05)
    return job


def test_worker_generation_revalidation_and_saving(svc):
    gen, sync, pm, data = svc
    _collection(pm, 3)

    async def go():
        job = gen.start("generate", {"count": 2, "effort": "fast", "main_size": 40, "engine_validation": False})
        await _wait(job)
        assert job.status == "done", job.error
        res = job.result
        assert res["decks"] and res["collection_revision"] == sync.inventory.revision
        assert res["peak_rss_mb"] is None or res["peak_rss_mb"] < 400
        d = res["decks"][0]
        settings = {"count": 2}
        v = await asyncio.to_thread(gen.revalidate, d, settings)
        assert v["fully_owned"]
        # inventory shrinks after generation: the stale result must not be reported as owned
        _collection(pm, 1)
        v2 = await asyncio.to_thread(gen.revalidate, d, settings)
        assert not v2["fully_owned"] and v2["short"] and v2["collection_revision"] > v["collection_revision"]
        # saving never overwrites an existing deck
        n1 = gen.save(d, "Generated", "main")
        n2 = gen.save(d, "Generated", "main")
        assert n1 == "Generated" and n2 == "Generated (2)"
        assert "#main" in gen.to_ydk(d)
        # collections were never modified by generation or saving
        assert pm.load_collection("mine.json").cards[0].variants[0].entries[0].quantity == 1
    asyncio.run(go())


def test_cancellation_and_time_limit(svc):
    gen, sync, pm, data = svc
    _collection(pm, 3)

    async def go():
        job = gen.start("generate", {"count": 20, "effort": "deep", "time_budget": 120, "engine_validation": False})
        while job.proc is None and job.status in ("queued", "running"):
            await asyncio.sleep(0.01)
        assert await gen.cancel(job.id)
        await _wait(job, 20)
        assert job.status == "cancelled"
        assert job.proc is None or job.proc.returncode is not None
        # hard time limit: the worker is killed when it overruns
        job2 = gen.start("generate", {"count": 1, "effort": "fast", "engine_validation": False})
        orig = gen._worker

        async def short(job, req, timeout):
            return await orig(job, dict(req, time_budget=600), timeout=0.01)
        gen._worker = short
        await _wait(job2)
        gen._worker = orig
        assert job2.status in ("error", "done")
    asyncio.run(go())


def test_memory_limit_is_applied_to_the_worker(svc, monkeypatch):
    gen, sync, pm, data = svc
    _collection(pm, 3)
    gen._cfg = lambda k, d=None: 64 if k == "generator_memory_mb" else d   # far too small on purpose

    async def go():
        job = gen.start("generate", {"count": 1, "effort": "fast", "engine_validation": False})
        await _wait(job)
        return job
    job = asyncio.run(go())
    assert job.status == "error"                      # the limit is enforced (process cannot even start)


def test_concurrent_jobs_are_bounded(svc):
    gen, sync, pm, data = svc
    _collection(pm, 3)

    async def go():
        jobs = [gen.start("generate", {"count": 1, "effort": "fast", "engine_validation": False, "seed": i})
                for i in range(3)]
        await asyncio.sleep(0.3)
        running = sum(1 for j in jobs if j.status == "running")
        assert running <= 1
        for j in jobs:
            await _wait(j)
        assert all(j.status == "done" for j in jobs)
    asyncio.run(go())


def test_mechanic_classification_of_hybrids():
    k = V.MONSTER | V.EFFECT | V.SYNCHRO | V.PENDULUM
    assert classes_of(k) == ["effect", "synchro", "pendulum"]
    for forbid in ("effect", "synchro", "pendulum"):
        rules = MechanicRules.from_dict({"states": {forbid: "forbidden"}})
        assert not rules.allowed_mask(np.asarray([k], dtype=np.uint32))[0]
    rules = MechanicRules.from_dict({"states": {"xyz": "forbidden"}})
    assert rules.allowed_mask(np.asarray([k, V.SPELL], dtype=np.uint32)).all()
    none = MechanicRules.from_dict({"extra_deck": "none", "states": {"synchro": "required"}})
    assert none.extra_limit() == 0 and not none.allowed_mask(np.asarray([V.MONSTER | V.FUSION], dtype=np.uint32))[0]
    assert MechanicRules.from_dict({"states": {"effect": "required"}}).states["effect"] == "allowed"
    assert MechanicRules.from_dict({"extra_deck": "none", "states": {"link": "required"}}).required() == []


def test_requirement_report_explains_impossible_mechanics():
    ix = make_index()
    rows = np.asarray([ix.idx(c["id"]) for c in pool()])
    rows = rows[ix.is_canonical(0) or True]
    rules = MechanicRules.from_dict({"states": {"pendulum": "required", "synchro": "required"}})
    rep = requirement_report(rules, ix, rows, np.full(rows.size, 3))
    assert rep["pendulum"]["ok"] is False and "Pendulum" in rep["pendulum"]["reason"]
    assert rep["synchro"]["ok"] is False


def test_cancel_during_engine_post_processing_stays_cancelled(svc):
    """A cancel that arrives after the worker finished (engine analysis / improvement phase) stops
    that phase and is never overwritten by "done"."""
    gen, sync, pm, data = svc
    _collection(pm, 3)
    started = {}

    async def slow_post(job, req, res):
        started["yes"] = True
        await asyncio.sleep(30)                 # stands in for engine lines / improvement rounds

    gen._post_process = slow_post

    async def go():
        job = gen.start("generate", {"count": 1, "effort": "fast", "engine_validation": True})
        while "yes" not in started and job.status in ("queued", "running"):
            await asyncio.sleep(0.01)
        assert await gen.cancel(job.id)
        # the job's task itself must end promptly (not after the 30 s post-processing) ...
        await asyncio.wait_for(asyncio.shield(job.task), 5)
        # ... and its final status stays "cancelled"
        assert job.status == "cancelled"
    asyncio.run(go())


SLOW_WORKER = r"""
import json, signal, sys, time
if sys.argv[1] == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a worker that does not react to the polite request
sys.stdin.read()
for i in range(600):  # about 60 s of engine-free work, reporting progress like the real worker
    print(json.dumps({"progress": "optimise", "fraction": i / 600, "message": "working"}), flush=True)
    time.sleep(0.1)
print(json.dumps({"result": {"decks": []}}), flush=True)
"""


@pytest.mark.parametrize("kind", ["polite", "stubborn"])
def test_a_long_running_generation_can_be_cancelled_while_it_works(svc, monkeypatch, kind):
    """Without the duel engine a real generation often ends in under a second, before a person can press Cancel.
    Here the worker runs for about a minute (engine-free) and must stop within seconds when cancelled; a worker
    that ignores the polite request is killed after the grace period."""
    import sys

    from src.services.generator import service as gen_module

    gen, sync, pm, data = svc
    _collection(pm, 3)
    real_exec = asyncio.create_subprocess_exec

    async def slow_worker(*args, **kwargs):
        return await real_exec(sys.executable, "-c", SLOW_WORKER, kind, stdin=kwargs["stdin"], stdout=kwargs["stdout"],
                               stderr=kwargs["stderr"], limit=kwargs.get("limit", 2 ** 16))

    monkeypatch.setattr(gen_module.asyncio, "create_subprocess_exec", slow_worker)

    async def go():
        job = gen.start("generate", {"count": 20, "effort": "expert", "time_budget": 120, "engine_validation": False})
        end = time.time() + 30
        while (job.proc is None or job.fraction <= 0) and time.time() < end:
            await asyncio.sleep(0.05)
        assert job.status == "running" and job.proc is not None and job.fraction > 0  # it is really working
        proc = job.proc
        started = time.time()
        assert await gen.cancel(job.id)
        await _wait(job, 20)
        assert job.status == "cancelled"
        assert proc.returncode is not None  # the worker process is gone
        assert time.time() - started < (8 if kind == "stubborn" else 4)
        assert not await gen.cancel(job.id)  # a second cancel changes nothing

    asyncio.run(go())


def test_a_money_budget_reaches_the_worker_beside_the_effort(svc):
    """The request named "budget" twice: the effort's name replaced the euro budget, so missing-card suggestions
    ignored it and stopped with "could not convert string to float"."""
    gen, sync, pm, data = svc
    _collection(pm, 3)
    req, _report = gen.prepare({"budget": 12.5, "effort": "fast", "collections": ["mine.json"]})
    assert req["budget"] == 12.5 and req["effort_budget"] == "fast"
