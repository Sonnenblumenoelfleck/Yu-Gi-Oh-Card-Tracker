"""Memory limits from the cgroup, the Low Memory mode and the shared slot for expensive work."""

import asyncio
import threading
import time

from src.services import memory_budget as mb


def test_limits_come_from_the_cgroup(monkeypatch, tmp_path):
    files = {"/sys/fs/cgroup/memory.max": "4294967296", "/sys/fs/cgroup/cpu.max": "200000 100000"}
    monkeypatch.setattr(mb, "_read", lambda path: files.get(path, ""))
    found = mb.limits()
    assert found.memory == 4 * 1024 ** 3 and found.cpus == 2.0
    files["/sys/fs/cgroup/memory.max"] = "max"
    assert mb.limits().memory is None or mb.limits().memory > 0  # falls back to the machine


def test_low_memory_mode_auto_on_off(monkeypatch):
    monkeypatch.setattr(mb, "limits", lambda: mb.Limits(4 * 1024 ** 3, 2.0))
    for chosen, expected in (("auto", True), ("off", False), ("on", True), ("nonsense", True)):
        monkeypatch.setattr(mb, "_config", lambda key, default, c=chosen: c)
        assert mb.low_memory() is expected, chosen
    monkeypatch.setattr(mb, "limits", lambda: mb.Limits(32 * 1024 ** 3, 8.0))
    monkeypatch.setattr(mb, "_config", lambda key, default: "auto")
    assert mb.low_memory() is False and mb.heavy_limit() == 3


def test_one_expensive_job_at_a_time_in_low_memory_mode(monkeypatch):
    monkeypatch.setattr(mb, "heavy_limit", lambda: 1)
    order, waits = [], []

    async def job(name, seconds):
        async with mb.heavy(name, on_wait=waits.append):
            order.append(f"{name} start")
            await asyncio.sleep(seconds)
            order.append(f"{name} end")

    async def go():
        await asyncio.gather(job("prices", 1.2), job("index", 0.1))

    asyncio.run(go())
    assert order == ["prices start", "prices end", "index start", "index end"]
    assert waits and "update" not in waits[0] and "prices" in waits[0]


def test_the_slot_is_reentrant_for_the_same_work(monkeypatch):
    monkeypatch.setattr(mb, "heavy_limit", lambda: 1)

    async def outer():
        async with mb.heavy("values"):
            async with mb.heavy("nested"):  # would wait for itself forever otherwise
                await asyncio.to_thread(lambda: mb.heavy_sync("thread").__enter__())
                return True

    started = time.time()
    assert asyncio.run(asyncio.wait_for(outer(), 5)) and time.time() - started < 5
    assert mb.running() == {}


def test_threads_wait_for_the_slot_too(monkeypatch):
    monkeypatch.setattr(mb, "heavy_limit", lambda: 1)
    seen = []

    def work(name):
        with mb.heavy_sync(name):
            seen.append(name)
            time.sleep(0.2)
            seen.append(name)

    threads = [threading.Thread(target=work, args=(n,)) for n in ("a", "b")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert seen in (["a", "a", "b", "b"], ["b", "b", "a", "a"])


def test_release_and_allocator_do_not_fail():
    mb.release()
    assert isinstance(mb.configure_allocator(), bool)
    assert mb.rss_mb() > 0 and set(mb.summary()) >= {"mode", "low_memory", "memory_limit_mb", "cpus", "heavy_limit"}
