"""Persisted status of every data source and a cross-process update lock."""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import os
import threading
from typing import Any, Dict, Iterator, List, Optional

from src.services.multisource.downloader import atomic_write_json, utc_now_iso

logger = logging.getLogger(__name__)

try:  # POSIX advisory locks (Linux/macOS). Windows falls back to in-process locking.
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - platform specific
    fcntl = None  # type: ignore

SOURCE_YGOPRODECK = "ygoprodeck"
SOURCE_YAML_YUGI = "yaml_yugi"
SOURCE_CM_CATALOG = "cardmarket_catalog"
SOURCE_CM_PRICE_GUIDE = "cardmarket_price_guide"
SOURCE_VALUATION = "collection_valuation"

SOURCE_LABELS = {
    SOURCE_YGOPRODECK: "YGOPRODeck card database",
    SOURCE_YAML_YUGI: "YAML Yugi localized card data",
    SOURCE_CM_CATALOG: "Cardmarket product catalog",
    SOURCE_CM_PRICE_GUIDE: "Cardmarket price guide",
    SOURCE_VALUATION: "Collection valuation",
}

MAX_MESSAGES = 50


def _empty_state(source: str) -> Dict[str, Any]:
    return {
        "source": source,
        "label": SOURCE_LABELS.get(source, source),
        "last_attempt": None,
        "last_success": None,
        "last_changed": None,
        "status": "never",  # never | ok | warning | error | running
        "errors": [],
        "warnings": [],
        "stats": {},
        "duration_seconds": None,
    }


class SourceStateStore:
    """Thread-safe JSON store of per-source update status."""

    def __init__(self, path: str = os.path.join("data", "sources", "state.json")):
        self.path = path
        self._lock = threading.RLock()
        self._state: Dict[str, Dict[str, Any]] = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable source state %s: %s", self.path, exc)
            return {}

    def _save(self) -> None:
        try:
            atomic_write_json(self.path, self._state, indent=2)
        except OSError as exc:
            logger.error("Failed to persist source state: %s", exc)

    def reload(self) -> None:
        """Re-read the file (another process, e.g. the update worker, wrote it)."""
        with self._lock:
            self._state = self._load()

    def get(self, source: str) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._state.get(source) or _empty_state(source))

    def all(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            result = {s: _empty_state(s) for s in SOURCE_LABELS}
            for key, value in self._state.items():
                result[key] = copy.deepcopy(value)
            return result

    def _entry(self, source: str) -> Dict[str, Any]:
        entry = self._state.get(source)
        if entry is None:
            entry = _empty_state(source)
            self._state[source] = entry
        return entry

    def mark_attempt(self, source: str) -> None:
        with self._lock:
            entry = self._entry(source)
            entry["last_attempt"] = utc_now_iso()
            entry["status"] = "running"
            self._save()

    def mark_result(
        self,
        source: str,
        ok: bool,
        *,
        changed: Optional[bool] = None,
        stats: Optional[Dict[str, Any]] = None,
        errors: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
        duration: Optional[float] = None,
        merge_stats: bool = False,
    ) -> None:
        with self._lock:
            entry = self._entry(source)
            now = utc_now_iso()
            entry["last_attempt"] = entry.get("last_attempt") or now
            if ok:
                entry["last_success"] = now
                if changed:
                    entry["last_changed"] = now
            entry["errors"] = list(errors or [])[:MAX_MESSAGES]
            entry["warnings"] = list(warnings or [])[:MAX_MESSAGES]
            if not ok:
                entry["status"] = "error"
            elif entry["warnings"] or entry["errors"]:
                entry["status"] = "warning"
            else:
                entry["status"] = "ok"
            if stats is not None:
                if merge_stats:
                    entry.setdefault("stats", {}).update(stats)
                else:
                    entry["stats"] = stats
            if duration is not None:
                entry["duration_seconds"] = round(duration, 2)
            self._save()

    def update_stats(self, source: str, stats: Dict[str, Any]) -> None:
        with self._lock:
            self._entry(source).setdefault("stats", {}).update(stats)
            self._save()


class UpdateLock:
    """Serializes update jobs within the process and across processes.

    The in-process lock prevents concurrent jobs started from the UI and the
    scheduler; the advisory file lock prevents two OpenYuGi processes sharing
    one data directory from writing databases at the same time.
    """

    def __init__(self, path: str = os.path.join("data", ".update.lock")):
        self.path = path
        self._thread_lock = threading.Lock()
        self.holder: Optional[str] = None

    @property
    def locked(self) -> bool:
        return self._thread_lock.locked()

    @contextlib.contextmanager
    def acquire(self, holder: str, blocking: bool = False) -> Iterator[bool]:
        got = self._thread_lock.acquire(blocking=blocking)
        if not got:
            yield False
            return
        handle = None
        try:
            if fcntl is not None:
                os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
                handle = open(self.path, "a+")
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
                except OSError:
                    handle.close()
                    handle = None
                    yield False
                    return
            self.holder = holder
            yield True
        finally:
            self.holder = None
            if handle is not None:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                finally:
                    handle.close()
            self._thread_lock.release()
