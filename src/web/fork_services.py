"""The fork's background services, started and stopped with the web app (``src.web.app.lifespan``).

* Multi-source card data: every card database update adds YAML Yugi's localized printings; the data update manager
  keeps them current (``docs/MultiSourceData.md``).
* Manual Cardmarket mappings of the older pricing become stated links of the price book (once, idempotent).
* The Deck Advisor's and Deck Generator's indexes follow collection changes (``docs/DeckAdvisor.md``).
* The duel engine's resources update themselves if the owner chose so (``docs/DuelEngine.md``).

Nothing here imports the web layer; every part is optional and never stops the app from starting.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import List, Optional

logger = logging.getLogger(__name__)

_tasks: List[asyncio.Task] = []


def _in_thread(name: str, work) -> None:
    def run() -> None:
        try:
            work()
        except Exception:
            logger.exception("%s failed", name)

    threading.Thread(target=run, name=name, daemon=True).start()


def _migrate_manual_mappings() -> None:
    from src.services.data_services import migrate_manual_mappings

    counts = migrate_manual_mappings()
    if counts.get("carried"):
        logging.getLogger("openyugi.migration").info("Manual Cardmarket mappings carried over to stated links: %s", counts)


def install() -> None:
    """Before anything loads a card database: the multi-source supplements hook into every update."""
    from src.services import data_services

    data_services.install()


def automatic_requests() -> bool:
    """The fork's own schedulers (data sources, duel engine resources) obey upstream's switch as well:
    ``OPENYUGI_AUTO_UPDATES=off`` stops every automatic request (update_scheduler.switched_off)."""
    from src.services.update_scheduler import switched_off

    return not os.environ.get("OPENYUGI_DISABLE_SCHEDULER") and not switched_off()


async def start() -> None:
    from src.services import data_services

    # The older pricing's files load in the background: the port must not wait for them.
    _in_thread("pricing-warm-up", data_services.warm_up)
    data_services.install(start_scheduler=automatic_requests())
    _in_thread("manual-mapping-migration", _migrate_manual_mappings)
    loop = asyncio.get_running_loop()
    try:
        from src.services.advisor.runtime import index_sync

        index_sync.attach(loop)  # event-driven refresh after collection changes
        if os.environ.get("OPENYUGI_ADVISOR_AUTOBUILD", "1") != "0":
            delay = float(os.environ.get("OPENYUGI_ADVISOR_DELAY", "20"))
            _tasks.append(loop.create_task(index_sync.loop(initial_delay=delay)))
    except Exception:
        logger.exception("The Deck Advisor's index synchronisation could not start")
    if automatic_requests():
        try:
            from src.core.config import config_manager
            from src.services.duel import resources_client

            _tasks.append(loop.create_task(resources_client.auto_update_loop(
                lambda: config_manager.get_value("duel_auto_update_days", 0))))
        except Exception:
            logger.exception("The duel engine's resource updates could not start")


async def stop() -> None:
    for task in _tasks:
        task.cancel()
    _tasks.clear()
    try:
        from src.services.advisor.runtime import generator_service

        for job in list(generator_service.jobs.values()):
            if job.status in ("queued", "running"):
                await generator_service.cancel(job.id)
    except Exception:
        logger.exception("Stopping the deck generator failed")
    try:
        from src.services.duel.manager import duel_manager

        await duel_manager.shutdown()
    except Exception:
        logger.exception("Stopping the duels failed")
    try:
        from src.services import data_services

        await data_services.update_manager.stop_scheduler()
    except Exception:
        logger.exception("Stopping the data update manager failed")


def kill_engine_workers() -> Optional[None]:
    """At interpreter exit: no native duel worker outlives the server."""
    try:
        from src.services.duel.engine_client import DuelWorker

        DuelWorker.kill_all_sync()
    except Exception:
        pass
    return None
