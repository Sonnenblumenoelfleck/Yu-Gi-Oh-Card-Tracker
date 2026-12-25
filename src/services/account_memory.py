"""Multi-user (fork): the services of accounts nobody uses go out of memory (docs/Memory.md).

Every minute, the accounts that nobody used for ``OPENYUGI_ACCOUNT_IDLE_MINUTES`` (30) are released, and those beyond
``OPENYUGI_ACCOUNTS_IN_MEMORY`` (16), the one used longest ago first: each service drops the account's instances
together (``user_scope.release``), and the next request makes them again from the account's files. Nothing is lost:
every change is saved when it is made. An account with a request running, or with pictures still to be read, stays.
"""

from __future__ import annotations

import asyncio
import logging
from typing import List, Optional

from src.core import user_scope
from src.services import background
from src.services.offload import io_bound, settle

logger = logging.getLogger(__name__)

EVERY_SECONDS = 60.0
_task: Optional["asyncio.Task[None]"] = None


def sweep() -> List[str]:
    released = user_scope.release_idle()
    if released:
        settle()  # what the released services held is freed now, not at some later collection
        logger.info("Services of %d account(s) left memory", len(released))
    return released


async def _loop() -> None:
    while True:
        await asyncio.sleep(EVERY_SECONDS)
        try:
            await io_bound(sweep)
        except Exception:
            logger.exception("Accounts could not be released")


async def start() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_loop(), name="account memory")


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
        _task = None


background.register("account memory", start, stop)
