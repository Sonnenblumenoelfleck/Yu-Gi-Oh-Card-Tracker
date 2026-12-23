"""Background synchronisation of the Deck Advisor / Deck Generator indexes (started with the app)."""
from __future__ import annotations

import asyncio
import os

from nicegui import app

from src.services.advisor.runtime import generator_service, index_sync

_task = None


def register_advisor_tasks() -> None:
    @app.on_startup
    async def _advisor_sync():
        global _task
        loop = asyncio.get_running_loop()
        index_sync.attach(loop)                      # event-driven refresh after collection changes
        if os.environ.get("OPENYUGI_ADVISOR_AUTOBUILD", "1") == "0":
            return
        delay = float(os.environ.get("OPENYUGI_ADVISOR_DELAY", "20"))
        _task = loop.create_task(index_sync.loop(initial_delay=delay))

    @app.on_shutdown
    async def _advisor_stop():
        if _task is not None:
            _task.cancel()
        for job in list(generator_service.jobs.values()):
            if job.status in ("queued", "running"):
                await generator_service.cancel(job.id)
