"""Settings of the Deck Advisor, the Deck Generator and their indexes (``/api/v1/settings/deck-tools``)."""

from __future__ import annotations

from typing import Any, Dict

from src.core.config import config_manager
from src.services.advisor.service import CONFIG_DEFAULTS
from src.services.advisor.sync import SYNC_DEFAULTS
from src.services.generator.service import GEN_DEFAULTS

KEYS = {**CONFIG_DEFAULTS, **SYNC_DEFAULTS, **GEN_DEFAULTS, "advisor_history": None, "generator_history": None}
INTERVALS = (1, 5, 10, 15, 30, 60)


def values() -> Dict[str, Any]:
    out = {}
    for key, default in KEYS.items():
        found = config_manager.get_value(key, default)
        out[key] = default if found is None and default is not None else found
    return out


def change(wanted: Dict[str, Any]) -> Dict[str, Any]:
    unknown = set(wanted) - set(KEYS)
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    if wanted:
        config_manager.set_values(wanted)
    return values()


def status() -> Dict[str, Any]:
    from src.services.advisor.runtime import index_sync
    from src.services.advisor.service import advisor_service
    from src.services.history.service import edition_service

    advisor = advisor_service.status()
    sync = index_sync.status()
    editions = edition_service.status()
    return {
        "advisor": {"present": bool(advisor.get("present")), "building": bool(advisor.get("building")), "stale": bool(advisor.get("stale")),
                    "cards": int(advisor.get("cards") or 0), "built": advisor.get("built"), "last_error": advisor.get("last_error")},
        "editions": {"present": bool(editions.get("present")), "building": bool(editions.get("building")),
                     "editions": int((editions.get("stats") or {}).get("editions") or 0), "last_error": editions.get("last_error")},
        "collections": {"revision": int(sync.get("collection_revision") or 0), "collections": len(sync.get("collections") or {}),
                        "last_check": str(sync["last_check"]) if sync.get("last_check") else None, "last_error": sync.get("last_error")},
    }


async def act(action: str) -> Dict[str, Any]:
    """refresh: the collection availability; check: every index, rebuilt where it is out of date; rebuild: all anew."""
    import asyncio

    from src.services.advisor.runtime import index_sync
    from src.services.advisor.service import advisor_service
    from src.services.history.service import edition_service

    if action == "refresh":
        await asyncio.to_thread(index_sync.refresh_collections, True)
    elif action == "check":
        asyncio.ensure_future(index_sync.check_all("manual"))
    elif action == "rebuild":
        await asyncio.to_thread(index_sync.refresh_collections, True)
        asyncio.ensure_future(advisor_service.ensure_index(force=True))
        asyncio.ensure_future(edition_service.ensure(force=True))
    else:
        raise ValueError(f"Unknown action: {action}")
    await asyncio.sleep(0)
    return await asyncio.to_thread(status)
