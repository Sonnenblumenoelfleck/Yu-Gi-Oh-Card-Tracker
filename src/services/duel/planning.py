"""The computer opponent's planning, in worker processes of its own (docs/StrategicAI.md).

Planning runs in the duel engine's worker (``duel_service/strategy``, AGPL, a separate process) and never in the
server's event loop. The pool keeps at most ``OPENYUGI_AI_PLANNERS`` workers (default: one, two on machines with more
than two CPUs), runs them at a lower priority than everything else, gives each account one planning at a time and
the whole server ``OPENYUGI_AI_PLANNERS`` at a time, and ends a worker that was idle for ``IDLE_SECONDS`` or did
``RECYCLE_AFTER`` plans. A plan that does not come in time is no plan: the opponent then plays its basic heuristics,
the duel goes on.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Optional

from src.services.duel.engine_cards import current_bundle
from src.services.duel.engine_client import DuelWorker, WorkerError

logger = logging.getLogger(__name__)

IDLE_SECONDS = 120.0
RECYCLE_AFTER = 400
PLANNER_LIMITS = {"nice": 10, "cpu_seconds": 7200, "address_space_mb": int(os.environ.get("OPENYUGI_DUEL_MEM_MB", "1024"))}


def _planners() -> int:
    try:
        wanted = int(os.environ.get("OPENYUGI_AI_PLANNERS", "0") or 0)
    except ValueError:
        wanted = 0
    if wanted > 0:
        return min(wanted, 8)
    return 2 if (os.cpu_count() or 1) > 2 else 1


class _Slot:
    def __init__(self) -> None:
        self.worker: Optional[DuelWorker] = None
        self.used = 0
        self.last = 0.0


class PlannerPool:
    def __init__(self, size: Optional[int] = None) -> None:
        self.size = size or _planners()
        self._free: Optional[asyncio.Queue] = None
        self._accounts: Dict[str, asyncio.Lock] = {}
        self._reaper: Optional[asyncio.Task] = None
        self.stats = {"plans": 0, "failed": 0, "timeouts": 0, "ms": 0.0, "waited_ms": 0.0}

    def _queue(self) -> asyncio.Queue:
        if self._free is None:
            self._free = asyncio.Queue()
            for _ in range(self.size):
                self._free.put_nowait(_Slot())
        return self._free

    def _account(self, account: Optional[str]) -> asyncio.Lock:
        key = account or "-"
        if key not in self._accounts:
            if len(self._accounts) > 256:  # forget idle accounts
                for k in [k for k, lock in self._accounts.items() if not lock.locked()][:128]:
                    self._accounts.pop(k, None)
            self._accounts[key] = asyncio.Lock()
        return self._accounts[key]

    async def plan(self, request: Dict[str, Any], *, account: Optional[str], timeout: float) -> Optional[Dict[str, Any]]:
        """The worker's answer, or None if there is no engine, no slot in time, or no answer in time."""
        bundle = current_bundle()
        if not bundle:
            return None
        t0 = time.perf_counter()
        async with self._account(account):
            try:
                slot = await asyncio.wait_for(self._queue().get(), timeout=timeout)
            except asyncio.TimeoutError:
                self.stats["timeouts"] += 1
                return None
            answered = False
            try:
                self.stats["waited_ms"] += (time.perf_counter() - t0) * 1000
                if slot.worker is None or not slot.worker.alive or slot.used >= RECYCLE_AFTER:
                    if slot.worker is not None:
                        await slot.worker.close()
                    slot.worker, slot.used = DuelWorker(bundle, limits=PLANNER_LIMITS), 0
                    await slot.worker.start()
                slot.used += 1
                slot.last = time.monotonic()
                left = max(1.0, timeout - (time.perf_counter() - t0))
                answer = await slot.worker.request("plan", timeout=left, **request)
                self.stats["plans"] += 1
                self.stats["ms"] += float(answer.get("ms", 0.0))
                answered = True
                return answer
            except (WorkerError, OSError, asyncio.TimeoutError) as exc:
                self.stats["failed"] += 1
                logger.info("A plan of the computer opponent failed: %s", exc)
                if slot.worker is not None:
                    await slot.worker.kill("plan failed")
                    slot.worker = None
                return None
            finally:
                if not answered and slot.worker is not None:
                    # Cancelled while it planned (the duel ended): its answer would come to the next request.
                    try:
                        await asyncio.shield(slot.worker.kill("plan not finished"))
                    except BaseException:  # noqa: BLE001 - the slot must go back whatever happens
                        pass
                    slot.worker = None
                self._queue().put_nowait(slot)
                self._start_reaper()

    def _start_reaper(self) -> None:
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.get_running_loop().create_task(self._reap())

    async def _reap(self) -> None:
        while True:
            await asyncio.sleep(IDLE_SECONDS / 2)
            queue = self._queue()
            slots: List[_Slot] = []
            while not queue.empty():
                slots.append(queue.get_nowait())
            busy = self.size - len(slots)
            for slot in slots:
                if slot.worker is not None and time.monotonic() - slot.last > IDLE_SECONDS:
                    await slot.worker.close()
                    slot.worker = None
                queue.put_nowait(slot)
            if busy == 0 and all(s.worker is None for s in slots):
                return

    async def close(self) -> None:
        queue = self._queue()
        while not queue.empty():
            slot = queue.get_nowait()
            if slot.worker is not None:
                await slot.worker.close()
        self._free = None


planner_pool = PlannerPool()
