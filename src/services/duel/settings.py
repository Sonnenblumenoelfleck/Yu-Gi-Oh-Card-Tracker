"""The duel engine in the settings (``/api/v1/settings/duel-engine``): what is installed, installing, updating,
checking and rolling back the resources, and the automatic updates. Nothing here knows the web.

Installing and updating build the engine and take minutes, so an action runs in the background; the page asks
for the status meanwhile. Running duels keep the resources they started with; an update is checked with a test
duel before it is used, and the previous version stays for a rollback (``duel_service/resources.py``).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

from src.core.config import config_manager
from src.services.duel import resources_client
from src.services.duel.manager import duel_manager

ACTIONS = {
    "install": lambda: resources_client.install(False),
    "update": lambda: resources_client.install(True),
    "verify": resources_client.verify,
    "rollback": resources_client.rollback,
}
AUTO_DAYS = (0, 7, 30)
_last: Dict[str, Any] = {}
_task: Optional[asyncio.Task] = None


class EngineActionError(ValueError):
    """The action cannot start; the message says why."""


def _version(part: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    part = part or {}
    return {"commit": part.get("commit"), "date": part.get("date"), "repo": part.get("repo"), "license": part.get("license")}


def status() -> Dict[str, Any]:
    found = resources_client.status()
    checks = found.get("checks") or {}
    coverage = found.get("coverage") or {}
    return {
        "installed": bool(found.get("installed")),
        "bundle": found.get("bundle_id"), "protocol": found.get("protocol"),
        "engine": _version(found.get("engine")), "engine_api": checks.get("engine_api"),
        "scripts": _version(found.get("scripts")), "database": _version(found.get("database")),
        "database_files": list((found.get("database") or {}).get("files") or []),
        "cards": coverage.get("cards"), "playable": coverage.get("playable"), "missing_scripts": coverage.get("missing_scripts"),
        "compatible": found.get("compatible"),
        "script_warnings": [str(w) for w in checks.get("script_errors") or []][:20],
        "last_update": found.get("last_update"),
        "last_error": (found.get("last_error") or {}).get("message"),
        "previous": len(found.get("previous") or []),
        "active_duels": duel_manager.active_count(),
        "running": found.get("running"), "output": list(found.get("output") or [])[-30:],
        "last_action": dict(_last) or None,
        "auto_update_days": auto_days(),
    }


def auto_days() -> int:
    try:
        days = int(config_manager.get_value("duel_auto_update_days", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return days if days in AUTO_DAYS else 0


def change(days: int) -> None:
    if days not in AUTO_DAYS:
        raise EngineActionError(f"Automatic updates: one of {', '.join(map(str, AUTO_DAYS))} days")
    config_manager.set_values({"duel_auto_update_days": days})


async def act(action: str) -> None:
    """Starts the action in the background; one at a time."""
    global _task
    if action not in ACTIONS:
        raise EngineActionError(f"Unknown action: {action}")
    if (_task is not None and not _task.done()) or resources_client.status().get("running"):
        raise EngineActionError("Another action of the duel engine is running")

    async def run() -> None:
        started = time.time()
        try:
            out = await ACTIONS[action]()
            ok, error = bool(out.get("ok")), out.get("error") or (None if out.get("ok") else "; ".join((out.get("output") or [])[-3:]))
        except Exception as failure:  # the page must hear of it, not only the log
            ok, error = False, str(failure)
        _last.clear()
        _last.update(action=action, ok=ok, error=error, started=started, ended=time.time())

    _task = asyncio.get_running_loop().create_task(run())
    await asyncio.sleep(0)  # the tool marks itself as running before the answer goes out
