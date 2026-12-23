"""The fork's background work starts with the app, and obeys upstream's switch for automatic requests."""

import pytest

from src.web import fork_services


@pytest.mark.parametrize(("env", "expected"), [
    ({}, True),
    ({"OPENYUGI_AUTO_UPDATES": "off"}, False),  # upstream's switch: nothing is fetched (the browser tests rely on it)
    ({"OPENYUGI_AUTO_UPDATES": "0"}, False),
    ({"OPENYUGI_DISABLE_SCHEDULER": "1"}, False),  # the fork's own, kept
    ({"OPENYUGI_AUTO_UPDATES": "on"}, True),
])
def test_automatic_requests_follow_both_switches(monkeypatch, env, expected):
    for name in ("OPENYUGI_AUTO_UPDATES", "OPENYUGI_DISABLE_SCHEDULER"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert fork_services.automatic_requests() is expected


def test_with_updates_off_neither_the_data_scheduler_nor_the_engine_updates_start(monkeypatch):
    import asyncio

    from src.services import data_services
    from src.services.duel import resources_client

    monkeypatch.setenv("OPENYUGI_AUTO_UPDATES", "off")
    monkeypatch.setenv("OPENYUGI_ADVISOR_AUTOBUILD", "0")
    started = []
    monkeypatch.setattr(data_services, "warm_up", lambda: None)
    monkeypatch.setattr(data_services, "install", lambda start_scheduler=None: started.append(("data", start_scheduler)))
    monkeypatch.setattr(fork_services, "_migrate_manual_mappings", lambda: None)

    async def engine_updates(days):
        started.append(("engine", True))

    monkeypatch.setattr(resources_client, "auto_update_loop", engine_updates)

    async def go():
        await fork_services.start()
        await asyncio.sleep(0)
        await fork_services.stop()

    asyncio.run(go())
    assert started == [("data", False)]
