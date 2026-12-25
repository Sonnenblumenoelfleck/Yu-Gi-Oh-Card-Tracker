"""The computer opponents a server offers on /api/v1/engine-duels, and that no other can be asked for."""

from tests.api_coverage_helpers import build_env, client, env  # noqa: F401

from src.services.duel import requests as duels


def test_the_setup_lists_the_opponents_and_the_highest_level_caps_them(client, monkeypatch):
    keys = [c["key"] for c in client.get("/api/v1/engine-duels/setup").json()["ai_kinds"]]
    assert keys == ["basic", "strategic-easy", "strategic-normal", "strategic-hard"]
    monkeypatch.setenv("OPENYUGI_AI_MAX_LEVEL", "easy")
    keys = [c["key"] for c in client.get("/api/v1/engine-duels/setup").json()["ai_kinds"]]
    assert keys == ["basic", "strategic-easy"]


def test_an_opponent_that_is_not_offered_is_refused_before_anything_starts(client, monkeypatch):
    monkeypatch.setattr(duels, "current_bundle", lambda: "/bundle")
    monkeypatch.setenv("OPENYUGI_AI_MAX_LEVEL", "normal")
    for kind in ("strategic-hard", "human", "passive", "windbot"):
        answer = client.post("/api/v1/engine-duels", json={"mode": "ai", "deck": "A.ydk", "deck2": "B.ydk", "ai_kind": kind})
        assert answer.status_code == 400 and "Unknown computer opponent" in answer.json()["detail"], kind
