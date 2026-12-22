"""How long the start takes, step by step, in the log.

The web server only opens its port after every startup step has finished. A slow step shows up here
("Startup step ... took 12.3 s"), and the last line says when the port opens, so ``journalctl -u openyugi`` tells
where a slow start goes.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from typing import Any, Callable

logger = logging.getLogger("openyugi.startup")
BOOT = time.monotonic()
SLOW = 0.5  # seconds: quicker steps are not logged


def timed(label: str, func: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a startup handler (sync or async) so that a slow run is logged."""
    if asyncio.iscoroutinefunction(func):
        @functools.wraps(func)
        async def run_async(*args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            try:
                return await func(*args, **kwargs)
            finally:
                _note(label, time.monotonic() - started)
        return run_async

    @functools.wraps(func)
    def run(*args: Any, **kwargs: Any) -> Any:
        started = time.monotonic()
        try:
            result = func(*args, **kwargs)
        finally:
            _note(label, time.monotonic() - started)
        return result
    return run


def _note(label: str, seconds: float) -> None:
    if seconds >= SLOW:
        logger.info("Startup step %s took %.1f s", label, seconds)


def finished() -> None:
    """The last startup handler: the port opens right after it."""
    logger.info("Startup finished %.1f s after the process started; the web server opens its port now",
                time.monotonic() - BOOT)
