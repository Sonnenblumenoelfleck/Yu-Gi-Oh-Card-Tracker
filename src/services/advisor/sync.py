"""Automatic, incremental synchronisation of the Deck Advisor / Deck Generator data.

Three independent indexes, refreshed only when their own inputs change:

===================== ================================== ===========================================
index                 inputs                             refresh
===================== ================================== ===========================================
global synergy index  card_db.json (relevant fields),    child-process rebuild (~7 s); never for
                      duel resource bundle               price-only or collection changes
historical editions   release sources, YAML Yugi,        child-process rebuild (~2 s)
                      card_db printings
collection            data/collections/*                 in-process: only changed files are re-read
availability                                             (stat, then content hash); revision bump
===================== ================================== ===========================================

Triggers: every successful collection/deck write (change feed, debounced), opening the
Deck Advisor or Deck Generator, and a periodic background check (default every 5 minutes,
no browser needed). An unchanged check costs a few ``stat`` calls.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from src.core import change_feed, user_scope

from .builder import _atomic_write
from .inventory import InventoryIndex

logger = logging.getLogger(__name__)

SYNC_DEFAULTS = {
    "advisor_sync_on_open": True,
    "advisor_sync_on_change": True,
    "advisor_sync_periodic": True,
    "advisor_sync_interval": 5,          # minutes: 1, 5, 10, 15, 30, 60
    "advisor_sync_incremental": True,
}
INTERVALS = [1, 5, 10, 15, 30, 60]
DEBOUNCE_SECONDS = 2.0


class _Holding:
    """One account's availability index and its state."""

    def __init__(self, inventory: InventoryIndex, state: Dict[str, Any], save: Callable[[], None]) -> None:
        self.inventory, self.state, self.save = inventory, state, save
        inventory.revision = int(state.get("collection_revision", 0))
        self.loaded = False
        self.pending = False


class IndexSync:
    def __init__(self, data_dir: str, advisor_dir: str, advisor_service: Any, edition_service: Any,
                 config_get: Optional[Callable[[str, Any], Any]] = None):
        self.data_dir = data_dir
        self.dir = advisor_dir
        self.advisor = advisor_service
        self.editions = edition_service
        # Multi-user (fork): what an account owns is its own; the synergy and edition indexes stay shared.
        self._holdings = user_scope.UserScoped(self._holding_for)
        self._cfg = config_get
        self.state_path = os.path.join(advisor_dir, "sync_state.json")
        self.state: Dict[str, Any] = self._load_state()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._debounce: Optional[asyncio.TimerHandle] = None
        self._refreshing = False
        self._rerun = False
        self.pending: Dict[str, Any] = {}
        self._lock = threading.Lock()
        self._unsubscribe = change_feed.subscribe(self._on_change)
        self._bg: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------ config / state
    def cfg(self, key: str) -> Any:
        default = SYNC_DEFAULTS.get(key)
        if self._cfg is None:
            return default
        try:
            v = self._cfg(key, default)
        except Exception:
            return default
        return default if v is None else v

    def _load_state(self) -> Dict[str, Any]:
        try:
            with open(self.state_path) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        try:
            _atomic_write(self.state_path, json.dumps(self.state, indent=1, sort_keys=True).encode())
        except OSError as exc:
            logger.warning("could not persist sync state: %s", exc)

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    # ------------------------------------------------------------------ collections (per account)
    def _holding_for(self, root: str) -> "_Holding":
        if root == user_scope.DATA_ROOT:  # the taken-over account: its state stays in sync_state.json
            return _Holding(InventoryIndex(self.data_dir), self.state, self._save_state)
        path = os.path.join(root, "advisor", "collections_state.json")
        try:
            with open(path, encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, ValueError):
            state = {}

        def save() -> None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            os.replace(path + ".tmp", path)
        return _Holding(InventoryIndex(root), state, save)

    @property
    def inventory(self) -> InventoryIndex:
        """What the current account owns."""
        return self._holdings.inventory

    @property
    def loaded(self) -> bool:
        return self._holdings.loaded

    def refresh_collections(self, force: bool = False) -> Dict[str, Any]:
        """Synchronous (thread-safe) refresh of the current account's collection availability index."""
        holding: _Holding = self._holdings.current()
        with self._lock:
            t0 = time.perf_counter()
            full = force or not self.cfg("advisor_sync_incremental")
            state, inventory = holding.state, holding.inventory
            known = state.get("collections") or {}
            res = inventory.refresh(force=full, known=known if not holding.loaded else None)
            if not holding.loaded:
                # first load after start: the revision only changes if content differs from the persisted state
                holding.loaded = True
                changed = inventory.shas() != known
                inventory.revision = int(state.get("collection_revision", 0)) + (1 if changed else 0)
                res["revision"] = inventory.revision
            state["collections"] = inventory.shas()
            state["collection_revision"] = inventory.revision
            state["last_collection_refresh"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            state["last_collection_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            holding.save()
            holding.pending = False
            return res

    def ensure_collections_current(self) -> Dict[str, Any]:
        """Cheap check used before every ownership-dependent result (stat only when unchanged)."""
        holding: _Holding = self._holdings.current()
        changed, gone = holding.inventory.stat_changes()
        if changed or gone or not holding.loaded or holding.pending:
            return self.refresh_collections()
        return {"unchanged": True, "revision": holding.inventory.revision}

    # ------------------------------------------------------------------ change feed (debounced)
    def _on_change(self, kind: str, name: str) -> None:
        if kind not in ("collection", "deck"):
            return
        if kind == "collection":
            self._holdings.pending = True  # the account whose collection changed (the context of the write)
        self.pending["collections" if kind == "collection" else "decks"] = time.time()
        if kind != "collection" or not self.cfg("advisor_sync_on_change") or self._loop is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._schedule_debounced)
        except RuntimeError:
            pass

    def _schedule_debounced(self) -> None:
        if self._debounce is not None:
            self._debounce.cancel()
        self._debounce = self._loop.call_later(DEBOUNCE_SECONDS, lambda: asyncio.ensure_future(self._debounced()))

    async def _debounced(self) -> None:
        if self._refreshing:
            self._rerun = True       # never lose a newer revision: run again afterwards
            return
        self._refreshing = True
        try:
            while True:
                self._rerun = False
                await asyncio.to_thread(self.refresh_collections)
                if not self._rerun:
                    break
        except Exception as exc:  # pragma: no cover
            self.state["last_error"] = str(exc)
        finally:
            self._refreshing = False

    # ------------------------------------------------------------------ all indexes
    async def check_all(self, reason: str = "check", rebuild: bool = True) -> Dict[str, Any]:
        t0 = time.perf_counter()
        out: Dict[str, Any] = {"reason": reason}
        try:
            out["collections"] = await asyncio.to_thread(self.ensure_collections_current)
        except Exception as exc:
            out["collections"] = {"error": str(exc)}
            self.state["last_error"] = f"collections: {exc}"
        try:
            st = self.advisor.status()
            facts = self.advisor._facts_outdated()
            out["global"] = {"present": st["present"], "stale": st["stale"] or facts}
            if rebuild and (not st["present"] or st["stale"] or facts) and not st["building"]:
                self.pending["global"] = time.time()
                out["global"]["rebuild"] = await self.advisor.ensure_index()
                self.pending.pop("global", None)
        except Exception as exc:
            out["global"] = {"error": str(exc)}
            self.state["last_error"] = f"global index: {exc}"
        try:
            stale = await asyncio.to_thread(self.editions.stale)
            out["editions"] = {"stale": stale}
            if rebuild and stale and not self.editions.building:
                self.pending["editions"] = time.time()
                out["editions"]["rebuild"] = await self.editions.ensure()
                self.pending.pop("editions", None)
        except Exception as exc:
            out["editions"] = {"error": str(exc)}
            self.state["last_error"] = f"editions: {exc}"
        out["ms"] = round((time.perf_counter() - t0) * 1000, 2)
        self.state["last_check"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self.state["last_check_ms"] = out["ms"]
        if any(isinstance(v, dict) and (v.get("rebuild") or v.get("updated")) for v in out.values()):
            self.state["last_update"] = self.state["last_check"]
        self._save_state()
        return out

    async def on_open(self) -> Dict[str, Any]:
        """Called when the Deck Advisor or Deck Generator opens: refresh what changed, rebuild in background."""
        if not self.cfg("advisor_sync_on_open"):
            return {"skipped": True}
        res = {"collections": await asyncio.to_thread(self.ensure_collections_current)}
        if self._bg is None or self._bg.done():
            self._bg = asyncio.ensure_future(self.check_all("open"))
        return res

    async def loop(self, initial_delay: float = 20.0) -> None:
        await asyncio.sleep(initial_delay)
        while True:
            interval = self.cfg("advisor_sync_interval")
            try:
                interval = int(interval)
            except (TypeError, ValueError):
                interval = 5
            if interval not in INTERVALS:
                interval = 5
            try:
                if self.cfg("advisor_sync_periodic") and not os.environ.get("OPENYUGI_DISABLE_SCHEDULER"):
                    await self.check_all("periodic")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover
                self.state["last_error"] = str(exc)
            await asyncio.sleep(interval * 60)

    def status(self) -> Dict[str, Any]:
        adv = self.advisor.status()
        return {
            "collection_revision": self.inventory.revision,
            "collections": self.inventory.summary()["collections"],
            "last_check": self.state.get("last_check"), "last_check_ms": self.state.get("last_check_ms"),
            "last_update": self.state.get("last_update"),
            "last_collection_refresh": self.state.get("last_collection_refresh"),
            "last_collection_ms": self.state.get("last_collection_ms"),
            "pending": {k: time.strftime("%H:%M:%S", time.localtime(v)) for k, v in self.pending.items()},
            "last_error": self.state.get("last_error"),
            "global_index": {"fingerprint": (adv.get("last_build") or {}).get("fingerprint") or adv.get("version"),
                             "built": adv.get("built"), "stale": adv.get("stale"), "building": adv.get("building")},
            "editions": {k: v for k, v in self.editions.status().items() if k in ("present", "building", "meta",
                                                                                  "last_error", "version")},
        }

    def close(self) -> None:
        self._unsubscribe()


_instances: List[IndexSync] = []
