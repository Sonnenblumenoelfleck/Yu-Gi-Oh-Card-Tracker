"""The planner pool: limits per account and for the server, and a worker never answers the wrong request."""

import asyncio

import pytest

from src.services.duel import planning


class FakeWorker:
    made = []

    def __init__(self, bundle, limits=None):
        self.limits, self.alive, self.killed, self.calls = limits, True, False, 0
        FakeWorker.made.append(self)

    async def start(self):
        return {}

    async def request(self, op, timeout=None, **payload):
        self.calls += 1
        await asyncio.sleep(payload.get("knowledge", {}).get("sleep", 0))
        return {"found": True, "ms": 1.0, "answer_to": payload.get("seed")}

    async def kill(self, reason):
        self.killed, self.alive = True, False

    async def close(self):
        self.alive = False


@pytest.fixture
def pool(monkeypatch):
    FakeWorker.made = []
    monkeypatch.setattr(planning, "DuelWorker", FakeWorker)
    monkeypatch.setattr(planning, "current_bundle", lambda: "/bundle")
    return planning.PlannerPool(size=1)


def test_a_plan_cancelled_while_it_runs_replaces_its_worker(pool):
    async def scenario():
        task = asyncio.create_task(pool.plan({"knowledge": {"sleep": 5}, "seed": 1}, account="a", timeout=10))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        answer = await pool.plan({"knowledge": {}, "seed": 2}, account="a", timeout=10)
        return answer
    answer = asyncio.run(scenario())
    assert answer["answer_to"] == 2
    assert FakeWorker.made[0].killed and len(FakeWorker.made) == 2  # the first worker went, a new one answered


def test_one_plan_at_a_time_per_account_and_the_server_limit(pool):
    async def scenario():
        slow = asyncio.create_task(pool.plan({"knowledge": {"sleep": 0.3}, "seed": 1}, account="a", timeout=10))
        await asyncio.sleep(0.02)
        # The only slot is busy: another account waits, and gives up after its timeout (no plan, no error).
        other = await pool.plan({"knowledge": {}, "seed": 2}, account="b", timeout=0.1)
        await slow
        return other
    assert asyncio.run(scenario()) is None
    assert pool.stats["timeouts"] == 1


def test_planners_run_below_the_server_in_priority():
    assert planning.PLANNER_LIMITS["nice"] > 5  # duel workers run at 5, the server at 0
