"""Process-wide change notifications for persisted user data.

``persistence`` publishes after every successful collection or deck write, so every
modification path (UI pages, scanner, imports, REST API, other browser sessions) reaches
subscribers without page-specific refresh code. Subscribers must be cheap and must not raise;
the Deck Advisor / Generator synchronisation only marks data as stale and debounces work.

The feed is an in-memory accelerator. Durable change detection (after restarts or for
changes made by other processes) uses content fingerprints in the synchronisation service.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Dict, List

logger = logging.getLogger(__name__)

Listener = Callable[[str, str], None]
_listeners: List[Listener] = []
_lock = threading.Lock()
_counters: Dict[str, int] = {}
_last: Dict[str, float] = {}


def subscribe(listener: Listener) -> Callable[[], None]:
    with _lock:
        _listeners.append(listener)

    def unsubscribe() -> None:
        with _lock:
            if listener in _listeners:
                _listeners.remove(listener)
    return unsubscribe


def notify(kind: str, name: str = "") -> None:
    """Publish a change of ``kind`` ("collection", "deck", ...) for item ``name``."""
    with _lock:
        _counters[kind] = _counters.get(kind, 0) + 1
        _last[kind] = time.time()
        listeners = list(_listeners)
    for fn in listeners:
        try:
            fn(kind, name)
        except Exception:  # pragma: no cover - a listener must never break a save
            logger.exception("change listener failed")


def counter(kind: str) -> int:
    with _lock:
        return _counters.get(kind, 0)


def last_change(kind: str) -> float:
    with _lock:
        return _last.get(kind, 0.0)
