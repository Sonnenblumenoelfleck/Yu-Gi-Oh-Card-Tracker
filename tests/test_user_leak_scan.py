"""Multi-user audit (fork, milestone I): every GET route of the API, asked by a second account, never answers with the first
account's sentinel data. The first account fills as many places as it can; path parameters are filled with its own
names and ids, so that asking for them directly is tried as well."""

import re

from src.core.actor_context import Actor, acting_as
from src.services.duel import history
from tests.test_user_isolation import SENTINEL_A, _buy, two  # noqa: F401  (fixture)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

DECK = "Sentinel Admin Deck"
NEVER = "Never Existed Anywhere"


def _fill(admin):
    assert admin.post("/api/v1/collections", json={"name": SENTINEL_A}, headers=WEB).status_code == 201
    admin.post(f"/api/v1/collections/{SENTINEL_A}.json/storage", json={"name": "Sentinel Admin Box", "type": "Box"}, headers=WEB)
    admin.post("/api/v1/decks", json={"name": DECK, "main": [1001] * 40, "extra": [], "side": []}, headers=WEB)
    admin.patch("/api/v1/preferences", json={"collection": f"{SENTINEL_A}.json"}, headers=WEB)
    admin.put("/api/v1/advisor/set-aside", json={"deck": f"main/{DECK}", "cards": [1001]}, headers=WEB)
    transaction = _buy(admin, SENTINEL_A)
    with acting_as(Actor(kind="user", name="admin", user_id=None)):
        history.record_duel({"id": "sentineladminduel", "mode": "solo", "participants": [{"name": SENTINEL_A}]}, owner=None)
    values = {"filename": f"{SENTINEL_A}.json", "collection": f"{SENTINEL_A}.json", "transaction_id": transaction,
              "duel_id": "sentineladminduel", "name": "Sentinel Admin Box", "deck": DECK, "folder": "main", "card_id": "1",
              "entry_id": transaction, "ref": f"card/1/{SENTINEL_A}"}
    # The first account's own ids, taken from its own lists, to be asked for by the other account.
    found = admin.get("/api/v1/history").json()
    entries = found.get("entries") or found.get("items") or [] if isinstance(found, dict) else found
    if entries:
        values["entry_id"] = str(entries[0].get("id"))
    events = admin.get("/api/v1/history/events").json()
    events = events.get("events") or [] if isinstance(events, dict) else events
    if events:
        values["event_id"] = str(events[0].get("id"))
    orders = admin.get("/api/v1/purchases").json()
    orders = orders.get("orders") or orders.get("purchases") or [] if isinstance(orders, dict) else orders
    if orders:
        values["order_id"] = str(orders[0].get("id") or orders[0].get("order_id"))
    return values


def test_no_get_route_tells_another_account_the_first_ones_data(two, monkeypatch):  # noqa: F811
    monkeypatch.delenv("OPENYUGI_DUEL_HISTORY_DIR", raising=False)
    admin, alex, _ = two
    values = _fill(admin)
    from src.api.auth import iter_routes

    app = alex.app
    leaks, asked, skipped = [], 0, []
    for route in iter_routes(app.router.routes):
        path = getattr(route, "path", "")
        if "GET" not in (getattr(route, "methods", None) or ()) or not path.startswith("/api/v1/") or path.startswith("/api/v1/duel-public"):
            continue
        names = re.findall(r"{([^}:]+)(?::[^}]*)?}", path)
        if any(n not in values for n in names):
            skipped.append(path)
            continue
        url = re.sub(r"{([^}:]+)(?::[^}]*)?}", lambda m: values[m.group(1)], path)
        answer = alex.get(url, headers=WEB)
        asked += 1
        if SENTINEL_A in url or DECK in url:
            # Asked by the other's name: the answer must be the same as for a name that never existed (no existence told).
            control = alex.get(url.replace(SENTINEL_A, NEVER).replace(DECK, NEVER), headers=WEB)
            same = (answer.status_code == control.status_code
                    and answer.text.replace(SENTINEL_A, NEVER).replace(DECK, NEVER) == control.text)
            if not same:
                leaks.append(f"{url} -> {answer.status_code} (unknown name: {control.status_code})")
        elif SENTINEL_A in answer.text or DECK in answer.text:
            leaks.append(f"{url} -> {answer.status_code}")
    assert asked > 120, asked  # the scan reached the API
    assert leaks == [], leaks
