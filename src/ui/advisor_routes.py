"""Background maintenance of the Deck Advisor index (started with the app)."""
from __future__ import annotations

import asyncio
import os

from nicegui import app

from src.services.advisor.service import advisor_service

_task = None


def register_advisor_tasks() -> None:
    @app.on_startup
    async def _advisor_maintenance():
        global _task
        if os.environ.get("OPENYUGI_ADVISOR_AUTOBUILD", "1") == "0":
            return
        delay = float(os.environ.get("OPENYUGI_ADVISOR_DELAY", "20"))
        _task = asyncio.get_running_loop().create_task(advisor_service.maintenance_loop(initial_delay=delay))

    @app.on_shutdown
    async def _advisor_stop():
        if _task is not None:
            _task.cancel()
