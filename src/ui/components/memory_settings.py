"""Settings → Performance and memory: the Low Memory mode and what the app detected about its container."""

from __future__ import annotations

from nicegui import ui

from src.services import memory_budget
from src.services.async_utils import io_bound

EXPLANATION = (
    "In Low Memory mode at most one expensive background job runs at a time: price collection, building values, "
    "marketplace links, catalog and localized updates, index builds and deep deck generation wait for each other "
    "instead of running together. Normal work in the collection is never held up. \"Auto\" switches it on when the "
    "container has 6 GB or less; the limits are read from the container (cgroup), not from the host."
)


def memory_section() -> None:
    from src.core.config import config_manager

    ui.separator().classes('q-my-md')
    ui.label('Performance and memory').classes('text-subtitle1 font-bold')
    ui.label(EXPLANATION).classes('text-sm text-grey-5')
    status = ui.label('').classes('text-sm').props('data-testid="memory-status"')

    async def show() -> None:
        found = await io_bound(memory_budget.summary)
        limit = f"{found['memory_limit_mb']:,} MB" if found["memory_limit_mb"] else "not limited"
        running = ", ".join(found["running"]) or "none"
        status.text = (f"Memory limit {limit}, {found['cpus']:g} CPUs · Low Memory mode "
                       f"{'on' if found['low_memory'] else 'off'} ({found['mode']}) · expensive jobs at once: "
                       f"{found['heavy_limit']} · running now: {running} · server process {found['server_mb']:,} MB")

    async def changed(e) -> None:
        await io_bound(config_manager.set_values, {"low_memory_mode": e.value})
        await show()
        ui.notify(f"Low Memory mode: {e.value}", type='positive')

    ui.select({"auto": "Auto (by the container's memory)", "on": "On", "off": "Off"}, label='Low Memory mode',
              value=memory_budget.mode(), on_change=changed).props('outlined data-testid="low-memory-mode"').classes('w-72')
    ui.timer(0.1, show, once=True)
