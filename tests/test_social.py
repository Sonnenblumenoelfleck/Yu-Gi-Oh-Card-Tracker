"""Friends, blocking, privacy, notifications and duel invitations between accounts (fork; docs/Social.md)."""

import json

import pytest

from tests.test_user_isolation import two  # noqa: F401  (fixture)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

API = "/api/v1"


@pytest.fixture
def three(two):  # noqa: F811
    from starlette.testclient import TestClient

    admin, alex, alex_id = two
    bea_id = admin.post(f"{API}/users", json={"username": "bea", "password": "bea-password"}, headers=WEB).json()["id"]
    bea = TestClient(admin.app, follow_redirects=False)
    assert bea.post(f"{API}/session", json={"username": "bea", "password": "bea-password"}, headers=WEB).status_code == 200
    return alex, alex_id, bea, bea_id, admin


def test_friends_by_request_accepted_and_removed(three):
    alex, alex_id, bea, bea_id, _admin = three
    assert alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB).json()["message"]
    incoming = bea.get(f"{API}/social", headers=WEB).json()["incoming"]
    assert [r["from"]["username"] for r in incoming] == ["alex"]
    assert [n["kind"] for n in bea.get(f"{API}/social/notifications", headers=WEB).json()] == ["friend_request"]
    accepted = bea.post(f"{API}/social/friend-requests/{incoming[0]['id']}/accept", headers=WEB).json()
    assert [f["username"] for f in accepted["friends"]] == ["alex"]
    assert [f["id"] for f in alex.get(f"{API}/social", headers=WEB).json()["friends"]] == [bea_id]
    assert "friend_accepted" in [n["kind"] for n in alex.get(f"{API}/social/notifications", headers=WEB).json()]
    assert alex.delete(f"{API}/social/friends/{bea_id}", headers=WEB).json()["friends"] == []
    assert bea.get(f"{API}/social", headers=WEB).json()["friends"] == []


def test_nobody_learns_which_accounts_exist_or_refuse(three):
    alex, _alex_id, bea, _bea_id, _admin = three
    bea.put(f"{API}/social/privacy", json={"requests": "nobody"}, headers=WEB)
    answers = {name: alex.post(f"{API}/social/friend-requests", json={"username": name}, headers=WEB) for name in ("bea", "nobody-is-called-this")}
    assert {a.status_code for a in answers.values()} == {200} and len({a.text for a in answers.values()}) == 1
    assert bea.get(f"{API}/social", headers=WEB).json()["incoming"] == []
    assert bea.get(f"{API}/social/notifications", headers=WEB).json() == []


def test_a_block_ends_everything_and_keeps_requests_out(three):
    alex, alex_id, bea, bea_id, _admin = three
    alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
    request = bea.get(f"{API}/social", headers=WEB).json()["incoming"][0]["id"]
    bea.post(f"{API}/social/friend-requests/{request}/accept", headers=WEB)
    blocked = bea.post(f"{API}/social/blocks", json={"username": "alex"}, headers=WEB).json()
    assert blocked["friends"] == [] and [b["username"] for b in blocked["blocked"]] == ["alex"]
    assert alex.get(f"{API}/social", headers=WEB).json()["friends"] == []
    same = alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
    assert same.status_code == 200  # the same answer as ever, and nothing arrives
    assert bea.get(f"{API}/social", headers=WEB).json()["incoming"] == []
    assert bea.delete(f"{API}/social/blocks/{alex_id}", headers=WEB).json()["blocked"] == []


def test_both_asking_makes_friends_and_requests_are_withdrawn(three):
    alex, _alex_id, bea, bea_id, _admin = three
    alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
    (sent,) = alex.get(f"{API}/social", headers=WEB).json()["outgoing"]
    assert alex.delete(f"{API}/social/friend-requests/{sent['id']}", headers=WEB).json()["outgoing"] == []
    assert bea.get(f"{API}/social", headers=WEB).json()["incoming"] == []
    alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
    bea.post(f"{API}/social/friend-requests", json={"username": "alex"}, headers=WEB)
    assert [f["id"] for f in alex.get(f"{API}/social", headers=WEB).json()["friends"]] == [bea_id]


def test_nobody_answers_or_reads_for_another_account(three):
    alex, _alex_id, bea, bea_id, admin = three
    alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
    request = bea.get(f"{API}/social", headers=WEB).json()["incoming"][0]["id"]
    assert admin.post(f"{API}/social/friend-requests/{request}/accept", headers=WEB).status_code == 404  # not the admin's
    assert alex.post(f"{API}/social/friend-requests/{request}/accept", headers=WEB).status_code == 404  # nor the sender's
    assert admin.get(f"{API}/social/notifications", headers=WEB).json() == []
    assert "alex" not in json.dumps(admin.get(f"{API}/social", headers=WEB).json())
    assert bea.post(f"{API}/social/notifications/read", json={}, headers=WEB).json()["marked"] == 1
    assert all(n["read"] for n in bea.get(f"{API}/social/notifications", headers=WEB).json())


def test_duel_invitations_go_to_friends_only_and_for_own_rooms(three):
    from src.core.actor_context import Actor, acting_as
    from src.services.duel.manager import duel_manager

    alex, alex_id, bea, bea_id, admin = three
    with acting_as(Actor(kind="user", name="alex", user_id=alex_id)):
        room = duel_manager.create_room(format_key="tcg", time_bank=0, first_player="host", host_name="Alex")
    try:
        body = {"friend": bea_id, "room": room.code}
        assert alex.post(f"{API}/social/duel-invitations", json=body, headers=WEB).status_code == 403  # not friends yet
        alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
        bea.post(f"{API}/social/friend-requests/{bea.get(f'{API}/social', headers=WEB).json()['incoming'][0]['id']}/accept", headers=WEB)
        assert alex.post(f"{API}/social/duel-invitations", json=body, headers=WEB).status_code == 204
        invitation = next(n for n in bea.get(f"{API}/social/notifications", headers=WEB).json() if n["kind"] == "duel_invitation")
        assert invitation["data"]["room"] == room.code and invitation["data"]["token"] == room.guest_token
        assert bea.post(f"{API}/social/duel-invitations", json={"friend": alex_id, "room": room.code}, headers=WEB).status_code == 404  # not bea's room
    finally:
        duel_manager.rooms.pop(room.code, None)


def test_a_deleted_account_leaves_no_relations(three):
    alex, alex_id, bea, bea_id, admin = three
    alex.post(f"{API}/social/friend-requests", json={"username": "bea"}, headers=WEB)
    bea.post(f"{API}/social/friend-requests/{bea.get(f'{API}/social', headers=WEB).json()['incoming'][0]['id']}/accept", headers=WEB)
    assert admin.delete(f"{API}/users/{alex_id}?confirm=alex", headers=WEB).status_code == 200
    assert bea.get(f"{API}/social", headers=WEB).json()["friends"] == []
    assert all(n["data"].get("from", {}).get("id") != alex_id for n in bea.get(f"{API}/social/notifications", headers=WEB).json())
