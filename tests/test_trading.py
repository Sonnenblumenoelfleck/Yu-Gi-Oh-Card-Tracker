"""Trading cards between friends (fork; docs/Social.md, stage 4): both confirm, once, atomically, nothing over-allocated."""

import pytest

from src.services import trading as trading_module
from tests.api_coverage_helpers import CARDS
from tests.test_sharing import _befriend
from tests.test_social import three  # noqa: F401  (fixture)
from tests.test_user_isolation import two  # noqa: F401  (fixture)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

API = "/api/v1"


def _stock(client, name, card, copies):
    client.post(f"{API}/collections", json={"name": name}, headers=WEB)
    printing = card.card_sets[0]
    op = {"op": "add", "quantity": copies, "card_id": card.id, "set_code": printing.set_code, "rarity": printing.set_rarity,
          "variant_id": printing.variant_id, "image_id": printing.image_id, "language": "EN", "condition": "Near Mint", "first_edition": False}
    assert client.post(f"{API}/collections/{name}.json/batch", json={"operations": [op]}, headers=WEB).status_code == 200
    return {"collection": f"{name}.json", "card_id": card.id, "set_code": printing.set_code, "rarity": printing.set_rarity,
            "image_id": printing.image_id, "variant_id": printing.variant_id, "language": "EN", "condition": "Near Mint", "first_edition": False}


def _copies(client, file, card_id):
    rows = client.get(f"{API}/collections/{file}", headers=WEB).json()
    return sum(e["quantity"] for c in rows["cards"] if c["card_id"] == card_id for v in c["variants"] for e in v["entries"])


@pytest.fixture
def traders(three):  # noqa: F811
    alex, alex_id, bea, bea_id, admin = three
    _befriend(alex, bea)
    mine = _stock(alex, "Alex Main", CARDS[0], 1)
    theirs = _stock(bea, "Bea Main", CARDS[1], 2)
    (alex_offer,) = alex.put(f"{API}/social/trades/offers", json={"offers": [{**mine, "quantity": 1}]}, headers=WEB).json()
    (bea_offer,) = bea.put(f"{API}/social/trades/offers", json={"offers": [{**theirs, "quantity": 2}]}, headers=WEB).json()
    return alex, alex_id, bea, bea_id, admin, alex_offer, bea_offer


def test_a_trade_needs_both_and_changes_both_collections_once(traders):
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    seen = alex.get(f"{API}/social/trades/friends/{bea_id}", headers=WEB).json()
    assert [o["id"] for o in seen] == [bea_offer["id"]] and "collection" not in seen[0] and "value" in seen[0]
    made = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}],
                                                            "take": [{"offer": bea_offer["id"], "quantity": 1}], "collection": "Alex Main.json"}, headers=WEB)
    assert made.status_code == 201, made.text
    proposal = made.json()["id"]
    assert _copies(alex, "Alex Main.json", CARDS[0].id) == 1  # nothing changes before the other confirms
    assert "trade_proposal" in [n["kind"] for n in bea.get(f"{API}/social/notifications", headers=WEB).json()]
    done = bea.post(f"{API}/social/trades/proposals/{proposal}/accept", json={"collection": "Bea Main.json"}, headers=WEB)
    assert done.status_code == 200 and done.json()["state"] == "done", done.text
    assert (_copies(alex, "Alex Main.json", CARDS[0].id), _copies(alex, "Alex Main.json", CARDS[1].id)) == (0, 1)
    assert (_copies(bea, "Bea Main.json", CARDS[0].id), _copies(bea, "Bea Main.json", CARDS[1].id)) == (1, 1)
    again = bea.post(f"{API}/social/trades/proposals/{proposal}/accept", json={"collection": "Bea Main.json"}, headers=WEB)
    assert again.status_code == 409  # never twice
    assert alex.get(f"{API}/social/trades/offers", headers=WEB).json() == []  # the offered copy is gone from the offers
    assert bea.get(f"{API}/social/trades/offers", headers=WEB).json()[0]["quantity"] == 1


def test_one_copy_in_two_proposals_is_traded_once_and_the_other_changes_nothing(traders):
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    body = {"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}], "take": [], "collection": "Alex Main.json"}
    first = alex.post(f"{API}/social/trades/proposals", json=body, headers=WEB).json()["id"]
    second = alex.post(f"{API}/social/trades/proposals", json=body, headers=WEB).json()["id"]
    assert bea.post(f"{API}/social/trades/proposals/{first}/accept", json={"collection": "Bea Main.json"}, headers=WEB).json()["state"] == "done"
    failed = bea.post(f"{API}/social/trades/proposals/{second}/accept", json={"collection": "Bea Main.json"}, headers=WEB).json()
    assert failed["state"] == "failed" and "no longer there" in failed["problem"]
    assert _copies(bea, "Bea Main.json", CARDS[0].id) == 1 and _copies(alex, "Alex Main.json", CARDS[0].id) == 0


def test_only_friends_trade_and_only_what_is_owned_is_offered(traders):
    alex, _alex_id, bea, bea_id, admin, alex_offer, bea_offer = traders
    assert admin.get(f"{API}/social/trades/friends/{bea_id}", headers=WEB).status_code == 404  # as for nobody
    assert admin.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [], "take": [{"offer": bea_offer["id"], "quantity": 1}],
                                                            "collection": "x.json"}, headers=WEB).status_code in (403, 404)
    too_many = {**{k: v for k, v in alex_offer.items() if k != "id"}, "quantity": 5}
    assert alex.put(f"{API}/social/trades/offers", json={"offers": [too_many]}, headers=WEB).status_code == 409
    more = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [], "take": [{"offer": bea_offer["id"], "quantity": 3}],
                                                            "collection": "Alex Main.json"}, headers=WEB)
    assert more.status_code == 422  # more than offered
    proposal = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [], "take": [{"offer": bea_offer["id"], "quantity": 1}],
                                                                "collection": "Alex Main.json"}, headers=WEB).json()["id"]
    assert alex.post(f"{API}/social/trades/proposals/{proposal}/accept", json={"collection": "Alex Main.json"}, headers=WEB).status_code == 404  # not alex's to accept
    assert bea.delete(f"{API}/social/trades/proposals/{proposal}", headers=WEB).status_code == 404  # only the proposer cancels
    assert alex.delete(f"{API}/social/trades/proposals/{proposal}", headers=WEB).json()["state"] == "cancelled"
    assert bea.post(f"{API}/social/trades/proposals/{proposal}/accept", json={"collection": "Bea Main.json"}, headers=WEB).status_code == 409


def test_a_trade_cut_off_after_one_side_is_finished_at_the_next_start(traders, monkeypatch):
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    proposal = alex.post(f"{API}/social/trades/proposals", json={"to": bea_id, "give": [{"offer": alex_offer["id"], "quantity": 1}],
                                                                "take": [{"offer": bea_offer["id"], "quantity": 1}], "collection": "Alex Main.json"}, headers=WEB).json()["id"]
    real, calls = trading_module._run_side, []

    def cut(*args, **more):
        calls.append(args[0])
        if len(calls) == 2:
            raise KeyboardInterrupt  # the process ends between the two sides
        return real(*args, **more)

    monkeypatch.setattr(trading_module, "_run_side", cut)
    with pytest.raises(KeyboardInterrupt):
        trading_module.trading.accept(bea_id, proposal, "Bea Main.json")
    monkeypatch.setattr(trading_module, "_run_side", real)
    assert _copies(alex, "Alex Main.json", CARDS[0].id) == 0 and _copies(bea, "Bea Main.json", CARDS[0].id) == 0  # half done
    assert trading_module.trading.finish_interrupted() == [proposal]
    assert _copies(bea, "Bea Main.json", CARDS[0].id) == 1 and _copies(alex, "Alex Main.json", CARDS[1].id) == 1
    assert [p["state"] for p in bea.get(f"{API}/social/trades/proposals", headers=WEB).json()] == ["done"]
    assert trading_module.trading.finish_interrupted() == []


def test_matches_name_what_a_friend_offers_that_my_decks_miss(traders):
    alex, _alex_id, bea, bea_id, _admin, alex_offer, bea_offer = traders
    assert alex.get(f"{API}/social/trades/matches", headers=WEB).json() == []
    alex.post(f"{API}/decks", json={"name": "Needs Bea's Card", "main": [CARDS[1].id] * 2, "extra": [], "side": []}, headers=WEB)
    (match,) = alex.get(f"{API}/social/trades/matches", headers=WEB).json()
    assert match["friend"]["id"] == bea_id and [o["id"] for o in match["they_offer"]] == [bea_offer["id"]]
    assert all("collection" not in o for o in match["they_offer"])
    assert any(o["wanted"] for o in alex.get(f"{API}/social/trades/friends/{bea_id}", headers=WEB).json())
