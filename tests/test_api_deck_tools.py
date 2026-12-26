"""Settings of the deck tools and the historical card pool on /api/v1: values, changes, actions, editions, pools."""

import json
from types import SimpleNamespace

import pytest

from tests.api_coverage_helpers import build_env, client, env, history  # noqa: F401

from src.core import config as app_config_module
from src.core.config import ConfigManager
from src.services.advisor import settings as deck_tools
from src.services.history import requests as editions


@pytest.fixture
def settings_files(tmp_path, monkeypatch):
    manager = ConfigManager(str(tmp_path / "config.json"))
    monkeypatch.setattr(app_config_module, "config_manager", manager)
    monkeypatch.setattr(deck_tools, "config_manager", manager)
    monkeypatch.setattr(deck_tools, "status", lambda: {
        "advisor": {"present": True, "building": False, "stale": False, "cards": 12000, "built": "2026-12-20T10:00:00", "last_error": None},
        "editions": {"present": True, "building": False, "editions": 900, "last_error": None},
        "collections": {"revision": 7, "collections": 2, "last_check": None, "last_error": None}})
    return manager


def test_the_settings_have_the_defaults_and_a_change_is_saved_with_its_history(client, settings_files):
    body = client.get("/api/v1/settings/deck-tools").json()
    assert body["settings"]["advisor_limit"] == 30 and body["settings"]["generator_main_size"] == 40
    assert body["status"]["advisor"]["cards"] == 12000 and body["status"]["collections"]["revision"] == 7
    changed = client.patch("/api/v1/settings/deck-tools", json={"advisor_limit": 50, "generator_region": "na", "advisor_max_price": 2.5}).json()
    assert changed["settings"]["advisor_limit"] == 50 and changed["settings"]["generator_region"] == "na"
    saved = json.loads(open(settings_files.config_file).read())
    assert saved["advisor_limit"] == 50 and saved["advisor_max_price"] == 2.5
    assert client.patch("/api/v1/settings/deck-tools", json={"clear": ["advisor_max_price"]}).json()["settings"]["advisor_max_price"] is None
    assert "config" in {e["entity_id"] for e in history("settings")}


def test_wrong_settings_are_refused(client, settings_files):
    for wrong in ({"advisor_limit": 1}, {"advisor_sync_interval": 7}, {"generator_region": "mars"}, {"unknown": 1}, {}):
        assert client.patch("/api/v1/settings/deck-tools", json=wrong).status_code in (400, 422), wrong


def test_the_actions_reach_the_indexes(client, settings_files, monkeypatch):
    done = []

    async def act(action):
        done.append(action)
        return {}

    monkeypatch.setattr(deck_tools, "act", act)
    for action in ("refresh", "check", "rebuild"):
        assert client.post(f"/api/v1/settings/deck-tools/{action}").status_code == 200
    assert done == ["refresh", "check", "rebuild"]
    assert client.post("/api/v1/settings/deck-tools/explode").status_code == 422


def test_editions_are_found_by_region_and_words(client, monkeypatch):
    found = [{"id": "e1", "label": "LOB – Legend of Blue Eyes White Dragon – 2002", "code": "LOB", "date": "2002-03-08",
              "confidence": "verified", "type": "booster", "name": "", "codes": [], "names": {}},
             {"id": "e2", "label": "SDK – Starter Deck: Kaiba – 2002", "code": "SDK", "date": None, "confidence": "inferred",
              "type": "starter", "name": "", "codes": [], "names": {}}]
    asked = []
    index = SimpleNamespace(search=lambda q, region, limit: asked.append((q, region, limit)) or found)
    monkeypatch.setattr(editions, "_editions", lambda: SimpleNamespace(index=lambda: index, status=lambda: {"present": True, "building": False}))
    body = client.get("/api/v1/editions", params={"region": "na", "q": "2002", "limit": 10}).json()
    assert [e["code"] for e in body["editions"]] == ["LOB", "SDK"] and body["editions"][1]["label"].endswith(" ≈")
    assert asked == [("2002", "na", 10)]
    assert client.get("/api/v1/editions", params={"region": "mars"}).status_code == 422
    choices = client.get("/api/v1/editions/choices").json()
    assert {"all", "upto", "era"} <= {m["key"] for m in choices["modes"]} and choices["present"] is True


def test_a_pool_is_described_with_its_problems(client, monkeypatch):
    rule = SimpleNamespace(description="Released up to and including LOB (European TCG)", errors=[])
    monkeypatch.setattr("src.services.advisor.runtime.generator_service.history_rule", lambda spec: rule, raising=False)
    monkeypatch.setattr("src.services.advisor.service.advisor_service._index", None)
    body = client.post("/api/v1/editions/pool", json={"mode": "upto", "edition_a": "e1", "region": "eu"}).json()
    assert body == {"description": "Released up to and including LOB (European TCG)", "errors": [], "active": True,
                    "eligible_cards": None, "inferred_dates": None}
