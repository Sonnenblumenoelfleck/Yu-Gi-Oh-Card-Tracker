"""Decks and collections shared between accounts, read-only (fork; docs/Social.md, stages 2 and 3)."""

import json

from tests.api_coverage_helpers import CARDS
from tests.test_social import three  # noqa: F401  (fixture)
from tests.test_user_isolation import two  # noqa: F401  (fixture)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

API = "/api/v1"


def _befriend(a, b):
    a.post(f"{API}/social/friend-requests", json={"username": b.get(f"{API}/session", headers=WEB).json()["username"]}, headers=WEB)
    request = b.get(f"{API}/social", headers=WEB).json()["incoming"][0]["id"]
    b.post(f"{API}/social/friend-requests/{request}/accept", headers=WEB)


def _collection(client, name, price=None, storage=None):
    client.post(f"{API}/collections", json={"name": name}, headers=WEB)
    if storage:
        client.post(f"{API}/collections/{name}.json/storage", json={"name": storage, "type": "Box"}, headers=WEB)
    card = CARDS[0]
    printing = card.card_sets[0]
    op = {"op": "add", "quantity": 2, "card_id": card.id, "set_code": printing.set_code, "rarity": printing.set_rarity,
          "variant_id": printing.variant_id, **({"purchase_price": price} if price else {}), **({"storage_location": storage} if storage else {})}
    assert client.post(f"{API}/collections/{name}.json/batch", json={"operations": [op]}, headers=WEB).status_code == 200


def test_a_deck_is_shared_with_a_named_account_compared_copied_and_taken_back(three):  # noqa: F811
    alex, _alex_id, bea, _bea_id, admin = three
    deck = [CARDS[0].id] * 3 + [CARDS[1].id] * 2
    alex.post(f"{API}/decks", json={"name": "Alex Secret Deck", "main": deck, "extra": [], "side": []}, headers=WEB)
    made = alex.post(f"{API}/social/shares", json={"kind": "deck", "target": "main/Alex Secret Deck.ydk", "usernames": ["bea"]}, headers=WEB)
    assert made.status_code == 201, made.text
    share = made.json()["id"]
    (seen,) = bea.get(f"{API}/social/shared-with-me", headers=WEB).json()
    assert (seen["name"], seen["owner"]["username"]) == ("Alex Secret Deck", "alex")
    content = bea.get(f"{API}/social/shared-with-me/{share}", headers=WEB).json()
    assert sorted(content["deck"]["main"]) == sorted(deck)
    # Compared with bea's own copies and prices: the deck summary of cards that need not be saved.
    summary = bea.post(f"{API}/decks/summary", json={**content["deck"], "collection": "*"}, headers=WEB)
    assert summary.status_code == 200, summary.text
    # Copied into bea's own decks.
    assert bea.post(f"{API}/decks", json={"name": "From Alex", **content["deck"]}, headers=WEB).status_code == 201
    assert "From Alex" in json.dumps(bea.get(f"{API}/decks", headers=WEB).json())
    # Nobody else sees it; asking for it is the same as for one that is not there.
    theirs, never = admin.get(f"{API}/social/shared-with-me/{share}", headers=WEB), admin.get(f"{API}/social/shared-with-me/nope", headers=WEB)
    assert theirs.status_code == never.status_code == 404 and theirs.json()["detail"] == never.json()["detail"]
    assert admin.get(f"{API}/social/shared-with-me", headers=WEB).json() == []
    assert "shared" in [n["kind"] for n in bea.get(f"{API}/social/notifications", headers=WEB).json()]
    # Taken back: gone at once.
    assert alex.delete(f"{API}/social/shares/{share}", headers=WEB).status_code == 204
    assert bea.get(f"{API}/social/shared-with-me/{share}", headers=WEB).status_code == 404
    assert bea.delete(f"{API}/social/shares/{share}", headers=WEB).status_code == 404


def test_a_share_with_friends_follows_the_friendship_and_a_block(three):  # noqa: F811
    alex, _alex_id, bea, bea_id, _admin = three
    alex.post(f"{API}/decks", json={"name": "For Friends", "main": [CARDS[0].id], "extra": [], "side": []}, headers=WEB)
    share = alex.post(f"{API}/social/shares", json={"kind": "deck", "target": "main/For Friends.ydk", "friends": True}, headers=WEB).json()["id"]
    assert bea.get(f"{API}/social/shared-with-me", headers=WEB).json() == []
    _befriend(alex, bea)
    assert [s["id"] for s in bea.get(f"{API}/social/shared-with-me", headers=WEB).json()] == [share]
    bea.post(f"{API}/social/blocks", json={"username": "alex"}, headers=WEB)
    assert bea.get(f"{API}/social/shared-with-me", headers=WEB).json() == []
    assert bea.get(f"{API}/social/shared-with-me/{share}", headers=WEB).status_code == 404


def test_a_shared_collection_shows_cards_and_counts_and_more_only_when_allowed(three):  # noqa: F811
    alex, _alex_id, bea, _bea_id, _admin = three
    _collection(alex, "Alex Binder", price=12.5, storage="Secret Box")
    plain = alex.post(f"{API}/social/shares", json={"kind": "collection", "target": "Alex Binder.json", "usernames": ["bea"]}, headers=WEB).json()["id"]
    rows = bea.get(f"{API}/social/shared-with-me/{plain}", headers=WEB).json()["collection"]["rows"]
    assert rows and rows[0]["quantity"] == 2
    assert all(r.get("purchase_price") is None and r.get("storage") is None for r in rows)
    assert "Secret Box" not in json.dumps(rows) and "12.5" not in json.dumps(rows)
    full = alex.post(f"{API}/social/shares", json={"kind": "collection", "target": "Alex Binder.json", "usernames": ["bea"],
                                                   "extras": ["prices", "storage"]}, headers=WEB).json()["id"]
    rows = bea.get(f"{API}/social/shared-with-me/{full}", headers=WEB).json()["collection"]["rows"]
    assert rows[0]["purchase_price"] == 12.5 and rows[0]["storage"] == "Secret Box"
    # A deck cannot carry such extras; nobody shares what is not theirs.
    assert alex.post(f"{API}/social/shares", json={"kind": "deck", "target": "main/X.ydk", "usernames": ["bea"], "extras": ["prices"]}, headers=WEB).status_code == 422
    assert bea.post(f"{API}/social/shares", json={"kind": "collection", "target": "Alex Binder.json", "usernames": ["alex"]}, headers=WEB).status_code == 404
    assert bea.post(f"{API}/social/shares", json={"kind": "collection", "target": "../users/x.json", "usernames": ["alex"]}, headers=WEB).status_code == 404


def test_a_deleted_account_leaves_no_shares(three):  # noqa: F811
    alex, alex_id, bea, _bea_id, admin = three
    _collection(alex, "Alex Binder")
    alex.post(f"{API}/social/shares", json={"kind": "collection", "target": "Alex Binder.json", "usernames": ["bea"]}, headers=WEB)
    admin.delete(f"{API}/users/{alex_id}?confirm=alex", headers=WEB)
    assert bea.get(f"{API}/social/shared-with-me", headers=WEB).json() == []
