"""Security and consistency audit of friends, sharing and trading (fork; docs/Social.md)."""

import threading

from src.services import trading as trading_module
from tests.api_coverage_helpers import CARDS
from tests.test_sharing import _befriend, _collection
from tests.test_social import three  # noqa: F401  (fixture)
from tests.test_trading import _copies, traders  # noqa: F401  (fixture)
from tests.test_user_isolation import two  # noqa: F401  (fixture)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

API = "/api/v1"


def _at_once(*calls):
    results, start = [None] * len(calls), threading.Barrier(len(calls))

    def run(place, call):
        start.wait()
        try:
            results[place] = call()
        except Exception as error:  # noqa: BLE001 - the outcome is what is checked
            results[place] = error

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return results


def test_the_same_proposal_accepted_twice_at_once_is_traded_once(traders):  # noqa: F811
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    proposal = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}],
                                                                "take": [{"offer": bea_offer["id"], "quantity": 1}], "collection": "Alex Main.json"}, headers=WEB).json()["id"]
    accept = lambda: trading_module.trading.accept(bea_id, proposal, "Bea Main.json")  # noqa: E731
    results = _at_once(accept, accept)
    done = [r for r in results if isinstance(r, dict) and r["state"] == "done"]
    assert len(done) == 1, results
    assert (_copies(bea, "Bea Main.json", CARDS[0].id), _copies(bea, "Bea Main.json", CARDS[1].id)) == (1, 1)
    assert (_copies(alex, "Alex Main.json", CARDS[0].id), _copies(alex, "Alex Main.json", CARDS[1].id)) == (0, 1)


def test_two_proposals_for_one_copy_accepted_at_once_trade_it_once(traders):  # noqa: F811
    alex, _alex_id, bea, bea_id, _admin, alex_offer, _bea_offer = traders
    body = {"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}], "take": [], "collection": "Alex Main.json"}
    first, second = (alex.post(f"{API}/social/trades/proposals", json=body, headers=WEB).json()["id"] for _ in range(2))
    results = _at_once(lambda: trading_module.trading.accept(bea_id, first, "Bea Main.json"),
                       lambda: trading_module.trading.accept(bea_id, second, "Bea Main.json"))
    states = sorted(r["state"] for r in results if isinstance(r, dict))
    assert states == ["done", "failed"], results
    assert _copies(bea, "Bea Main.json", CARDS[0].id) == 1 and _copies(alex, "Alex Main.json", CARDS[0].id) == 0  # never more than there was


def test_if_the_second_side_cannot_be_done_the_first_is_undone(traders):  # noqa: F811
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    proposal = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}],
                                                                "take": [{"offer": bea_offer["id"], "quantity": 1}], "collection": "Alex Main.json"}, headers=WEB).json()["id"]
    # Bea's copies are gone (sold elsewhere) before the trade runs its second side.
    gone = bea.post(f"{API}/collections/Bea Main.json/batch", json={"operations": [{"op": "set", "quantity": 0, "card_id": CARDS[1].id,
                    "set_code": CARDS[1].card_sets[0].set_code, "rarity": CARDS[1].card_sets[0].set_rarity, "variant_id": CARDS[1].card_sets[0].variant_id,
                    "image_id": CARDS[1].card_sets[0].image_id, "language": "EN", "condition": "Near Mint", "first_edition": False}]}, headers=WEB)
    assert gone.status_code == 200, gone.text
    assert _copies(bea, "Bea Main.json", CARDS[1].id) == 0
    failed = bea.post(f"{API}/social/trades/proposals/{proposal}/accept", json={"collection": "Bea Main.json"}, headers=WEB).json()
    assert failed["state"] == "failed"
    assert _copies(alex, "Alex Main.json", CARDS[0].id) == 1 and _copies(bea, "Bea Main.json", CARDS[0].id) == 0  # alex's copy is back


def test_nobody_trades_into_or_out_of_another_accounts_collection(traders):  # noqa: F811
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    other = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [], "take": [{"offer": bea_offer["id"], "quantity": 1}],
                                                             "collection": "Bea Main.json"}, headers=WEB)
    assert other.status_code == 404  # alex has no collection of that name; bea's is not reachable
    assert alex.put(f"{API}/social/trades/offers", json={"offers": [{**{k: v for k, v in bea_offer.items() if k not in ("id",)}, "collection": "Bea Main.json"}]},
                    headers=WEB).status_code == 404


def test_a_deactivated_account_trades_and_shares_nothing(traders):  # noqa: F811
    alex, alex_id, bea, bea_id, admin, alex_offer, bea_offer = traders
    alex.post(f"{API}/decks", json={"name": "Alex Deck", "main": [CARDS[0].id], "extra": [], "side": []}, headers=WEB)
    alex.post(f"{API}/social/shares", json={"kind": "deck", "target": "main/Alex Deck.ydk", "usernames": ["bea"]}, headers=WEB)
    proposal = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}], "take": [],
                                                                "collection": "Alex Main.json"}, headers=WEB).json()["id"]
    admin.patch(f"{API}/users/{alex_id}", json={"active": False}, headers=WEB)
    assert bea.get(f"{API}/social/trades/friends/{alex_id}", headers=WEB).status_code == 404
    assert bea.post(f"{API}/social/trades/proposals/{proposal}/accept", json={"collection": "Bea Main.json"}, headers=WEB).status_code == 404
    assert bea.get(f"{API}/social/shared-with-me", headers=WEB).json() == []
    assert all(n["data"].get("from", {}).get("id") != alex_id for n in bea.get(f"{API}/social/notifications", headers=WEB).json())


def test_a_revoked_share_leaves_not_even_its_name_in_the_notifications(three):  # noqa: F811
    alex, _alex_id, bea, _bea_id, _admin = three
    _collection(alex, "Secret Name Binder")
    share = alex.post(f"{API}/social/shares", json={"kind": "collection", "target": "Secret Name Binder.json", "usernames": ["bea"]}, headers=WEB).json()["id"]
    assert "Secret Name Binder" in str(bea.get(f"{API}/social/notifications", headers=WEB).json())
    alex.delete(f"{API}/social/shares/{share}", headers=WEB)
    assert "Secret Name Binder" not in str(bea.get(f"{API}/social/notifications", headers=WEB).json())


def test_blocking_withdraws_sent_duel_invitations_and_their_link(three):  # noqa: F811
    from src.core.actor_context import Actor, acting_as
    from src.services.duel.manager import duel_manager

    alex, alex_id, bea, bea_id, _admin = three
    _befriend(alex, bea)
    with acting_as(Actor(kind="user", name="alex", user_id=alex_id)):
        room = duel_manager.create_room(format_key="tcg", time_bank=0, first_player="host", host_name="Alex")
    try:
        alex.post(f"{API}/social/duel-invitations", json={"friend": bea_id, "room": room.code}, headers=WEB)
        token = next(n for n in bea.get(f"{API}/social/notifications", headers=WEB).json() if n["kind"] == "duel_invitation")["data"]["token"]
        alex.post(f"{API}/social/blocks", json={"username": "bea"}, headers=WEB)
        assert not any(n["kind"] == "duel_invitation" for n in bea.get(f"{API}/social/notifications", headers=WEB).json())
        assert bea.get(f"/api/v1/duel-public/rooms/{room.code}", params={"token": token}, headers=WEB).status_code >= 400  # the old link is dead
        assert alex.post(f"{API}/social/duel-invitations", json={"friend": bea_id, "room": room.code}, headers=WEB).status_code == 403
    finally:
        duel_manager.rooms.pop(room.code, None)


def test_a_blocked_account_cannot_reach_through_an_existing_share(three):  # noqa: F811
    alex, _alex_id, bea, _bea_id, _admin = three
    _collection(alex, "Alex Binder")
    share = alex.post(f"{API}/social/shares", json={"kind": "collection", "target": "Alex Binder.json", "usernames": ["bea"]}, headers=WEB).json()["id"]
    alex.post(f"{API}/social/blocks", json={"username": "bea"}, headers=WEB)
    assert bea.get(f"{API}/social/shared-with-me/{share}", headers=WEB).status_code == 404
    assert alex.get(f"{API}/social/shares", headers=WEB).json() == []  # the named share with bea ended
