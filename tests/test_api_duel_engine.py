"""The duel engine in the settings: status without server paths, automatic updates, actions in the background."""

import asyncio

import pytest

from src.services.duel import resources_client
from src.services.duel import settings as engine
from tests.api_coverage_helpers import build_env, client, env  # noqa: F401

INSTALLED = {
    "installed": True, "root": "/srv/secret/duel", "bundle_id": "b-2026", "protocol": 3,
    "engine": {"repo": "https://github.com/edo9300/ygopro-core.git", "commit": "abc123", "date": "2026-12-01", "license": "AGPL-3.0"},
    "scripts": {"commit": "def456"}, "database": {"commit": "fed789", "files": ["cards.cdb"]}, "strings": {},
    "checks": {"ok": True, "engine_api": "11.0", "script_errors": ["c123.lua: syntax"]}, "coverage": {"cards": 13000, "playable": 12900, "missing_scripts": 100},
    "compatible": True, "last_update": "2026-12-20T10:00:00", "last_error": None, "previous": ["b-2025"], "running": None, "output": [],
}


@pytest.fixture(autouse=True)
def _config(tmp_path, monkeypatch):
    from src.core.config import ConfigManager

    monkeypatch.setattr(engine, "config_manager", ConfigManager(str(tmp_path / "config.json")))
    monkeypatch.setattr(engine, "_last", {})
    monkeypatch.setattr(engine, "_task", None)


def test_the_status_names_versions_and_coverage_but_no_server_path(client, monkeypatch):
    monkeypatch.setattr(resources_client, "status", lambda: dict(INSTALLED))
    answer = client.get("/api/v1/settings/duel-engine")
    assert answer.status_code == 200 and "/srv/secret" not in answer.text
    body = answer.json()
    assert body["installed"] and body["engine"]["commit"] == "abc123" and body["playable"] == 12900
    assert body["previous"] == 1 and body["script_warnings"] == ["c123.lua: syntax"] and body["auto_update_days"] == 0


def test_automatic_updates_are_kept_and_only_known_intervals(client, monkeypatch):
    monkeypatch.setattr(resources_client, "status", lambda: dict(INSTALLED))
    assert client.patch("/api/v1/settings/duel-engine", json={"auto_update_days": 7}).json()["auto_update_days"] == 7
    assert engine.config_manager.get_value("duel_auto_update_days") == 7
    assert client.patch("/api/v1/settings/duel-engine", json={"auto_update_days": 3}).status_code == 422


def test_an_action_runs_in_the_background_and_its_end_is_told(client, monkeypatch):
    state = dict(INSTALLED)
    monkeypatch.setattr(resources_client, "status", lambda: dict(state))
    release = asyncio.Event()

    async def slow_verify():
        state["running"] = "verify"
        await release.wait()
        state["running"] = None
        return {"ok": False, "error": "test duel failed"}

    monkeypatch.setitem(engine.ACTIONS, "verify", slow_verify)
    started = client.post("/api/v1/settings/duel-engine/verify")
    assert started.status_code == 202 and started.json()["running"] == "verify"
    again = client.post("/api/v1/settings/duel-engine/update")
    assert again.status_code == 400 and "running" in again.json()["detail"]
    client.portal.call(release.set)
    for _ in range(50):
        body = client.get("/api/v1/settings/duel-engine").json()
        if body["last_action"]:
            break
        client.portal.call(asyncio.sleep, 0.02)
    assert body["last_action"]["action"] == "verify" and body["last_action"]["ok"] is False
    assert body["last_action"]["error"] == "test duel failed"
    assert client.post("/api/v1/settings/duel-engine/explode").status_code == 422
