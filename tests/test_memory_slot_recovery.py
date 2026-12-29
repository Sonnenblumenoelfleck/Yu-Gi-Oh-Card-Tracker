"""The shared slot for expensive work never stays taken (fork): a job that fails, is cancelled while it waits for memory,
or whose worker process dies, gives the slot back, and the updates after it still run. Upstream #758 found that a job
cancelled while it waited for memory kept the slot, so in Low Memory mode no update ran any more."""

import asyncio
import sys

import pytest

from src.core.actor_context import Actor, acting_as, get_current_actor
from src.services import memory_budget as mb
from tests.test_update_scheduler import job, make, state  # noqa: F401  (fixture)


@pytest.fixture
def low_memory(monkeypatch):
    monkeypatch.setattr(mb, "low_memory", lambda: True)
    monkeypatch.setattr(mb, "under_pressure", lambda: False)
    monkeypatch.setattr(mb, "_running", {})
    monkeypatch.setattr(mb, "_released", lambda *args: None)  # no real clean-up in these tests


def test_a_job_that_fails_while_it_waits_for_memory_does_not_block_the_next_scheduled_update(make, monkeypatch, low_memory):  # noqa: F811
    waited = []

    def pressure():  # the first job's wait for memory breaks (a failing read of the pressure file)
        waited.append(1)
        raise OSError("memory.pressure could not be read")

    monkeypatch.setattr(mb, "under_pressure", pressure)
    ran = []

    def runner(name):
        async def work(progress):
            ran.append(name)
            return {}
        return work

    s = make([job("first", runner("first")), job("second", runner("second"))])
    assert asyncio.run(s.step()) == "first"
    assert state(s, "first")["last_error"] and ran == [] and mb.running() == {}
    monkeypatch.setattr(mb, "under_pressure", lambda: False)
    assert asyncio.run(s.step()) == "second"
    assert ran == ["second"] and mb.running() == {} and waited


def test_a_job_cancelled_while_it_waits_for_memory_frees_the_slot_for_the_next(monkeypatch, low_memory):
    monkeypatch.setattr(mb, "under_pressure", lambda: True)
    monkeypatch.setattr(mb, "PRESSURE_WAIT", 60.0)

    async def go():
        async def waits():
            async with mb.heavy("waits for memory"):
                pytest.fail("must not get here")

        first = asyncio.create_task(waits())
        await asyncio.sleep(0.05)
        assert list(mb.running().values()) == ["waits for memory"]
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert mb.running() == {}
        monkeypatch.setattr(mb, "under_pressure", lambda: False)
        async with mb.heavy("next"):
            return list(mb.running().values())

    assert asyncio.run(asyncio.wait_for(go(), 10)) == ["next"]
    assert mb.running() == {}


def test_an_error_inside_the_work_frees_the_slot(low_memory):
    async def go():
        with pytest.raises(ZeroDivisionError):
            async with mb.heavy("breaks"):
                1 / 0
        async with mb.heavy("after"):
            return list(mb.running().values())

    assert asyncio.run(go()) == ["after"] and mb.running() == {}


def test_a_worker_process_that_dies_unexpectedly_frees_the_slot(low_memory):
    """An update job in its own process killed by the OOM killer: the job fails, the slot is free again."""
    async def go():
        with pytest.raises(RuntimeError):
            async with mb.heavy("job in a child process"):
                proc = await asyncio.create_subprocess_exec(sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
                if await proc.wait() != 0:
                    raise RuntimeError(f"the worker ended with {proc.returncode}")
        assert mb.running() == {}
        async with mb.heavy("next job"):
            return True

    assert asyncio.run(asyncio.wait_for(go(), 30)) is True and mb.running() == {}


def test_two_accounts_share_one_slot_in_low_memory_mode_and_both_finish(low_memory):
    """Expensive work of different accounts (deck generation, simulations) runs one at a time and each in its account."""
    inside, most, seen = [], [0], []

    async def work(user):
        with acting_as(Actor(kind="user", name=user, user_id=user)):
            async with mb.heavy(f"deck generation of {user}"):
                inside.append(user)
                most[0] = max(most[0], len(inside))
                seen.append(get_current_actor().user_id)
                await asyncio.sleep(0.05)
                inside.remove(user)

    async def go():
        await asyncio.gather(*(work(user) for user in ("alex", "bea", "alex", "carl")))

    asyncio.run(asyncio.wait_for(go(), 20))
    assert most[0] == 1 and sorted(seen) == ["alex", "alex", "bea", "carl"] and mb.running() == {}


def test_concurrent_expensive_work_with_and_without_low_memory_mode(monkeypatch, low_memory):
    async def measure():
        inside, most = [0], [0]

        async def work(n):
            async with mb.heavy(f"job {n}"):
                inside[0] += 1
                most[0] = max(most[0], inside[0])
                await asyncio.sleep(0.03)
                inside[0] -= 1
                if n == 2:
                    raise ValueError("one of them fails")

        results = await asyncio.gather(*(work(n) for n in range(6)), return_exceptions=True)
        return most[0], sum(isinstance(r, ValueError) for r in results)

    assert asyncio.run(asyncio.wait_for(measure(), 20)) == (1, 1)  # Low Memory mode: one at a time
    assert mb.running() == {}
    monkeypatch.setattr(mb, "low_memory", lambda: False)
    monkeypatch.setattr(mb, "limits", lambda: mb.Limits(16 * 1024 ** 3, 4.0))
    assert asyncio.run(asyncio.wait_for(measure(), 20)) == (2, 1)  # otherwise half the CPUs
    assert mb.running() == {}
