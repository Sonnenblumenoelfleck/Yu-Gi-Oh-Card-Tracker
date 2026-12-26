"""Multiplayer rooms: what the guest (no account) can reach through /api/v1/duel-public, and nothing more.
Through the whole app, with its middleware: no session, other sites, wrong tokens, decks not shared, pictures."""

import asyncio
import os

import pytest
from fastapi.responses import Response

from src.services.duel.manager import duel_manager
from tests.duel_scenario import (ASH, BEWD, BLACK_LUSTER_SOLDIER, ELF, GIANT_SOLDIER, IMPERMANENCE, MIRROR_FORCE, MST, POLYMERIZATION,
                                 POT_OF_GREED, RING, SALAMANGREAT_GAZELLE, SOLEMN, SUMMONED_SKULL, VOLCANIC_SHELL, engine_bundle,
                                 requires_engine)
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

EVIL = {"Origin": "https://evil.example"}
# Legal in TCG: three of each, no card of a ban list.
LEGAL = [code for code in (BEWD, ELF, GIANT_SOLDIER, SUMMONED_SKULL, BLACK_LUSTER_SOLDIER, MST, IMPERMANENCE, SOLEMN, RING, MIRROR_FORCE,
                           POLYMERIZATION, ASH, VOLCANIC_SHELL, SALAMANGREAT_GAZELLE) for _ in range(3)][:40]


@pytest.fixture
def room():
    made = duel_manager.create_room(format_key="tcg", time_bank=0, first_player="host", host_name="Host",
                                    allowed_guest_decks=["main/Shared.ydk"])
    made.decks["host"] = {"name": "Secret deck", "main": [POT_OF_GREED] * 40, "extra": []}
    yield made
    duel_manager.rooms.pop(made.code, None)


def path(room, rest=""):
    return f"/api/v1/duel-public/rooms/{room.code}{rest}"


def test_the_guest_needs_no_account_but_its_token(server, room):
    guest = server.browser(signed_in=False)
    state = guest.get(path(room), params={"token": room.guest_token}, headers=WEB)
    assert state.status_code == 200, state.text
    body = state.json()
    assert body["role"] == "guest" and body["joined"] is True and body["other_has_deck"] is True
    assert body["guest_token"] is None and "Secret deck" not in state.text  # never the host's deck
    assert body["shared_decks"] == [{"id": "main/Shared.ydk", "label": "main / Shared"}]
    for wrong in ("x" * 32, room.host_token):  # the host's token is no guest token
        assert guest.get(path(room), params={"token": wrong}, headers=WEB).status_code == 403
    assert guest.get("/api/v1/duel-public/rooms/NOROOM00", params={"token": room.guest_token}, headers=WEB).status_code == 404


def test_without_a_session_the_host_routes_and_everything_else_stay_closed(server, room):
    guest = server.browser(signed_in=False)
    assert guest.get(f"/api/v1/engine-duels/rooms/{room.code}", params={"token": room.guest_token}, headers=WEB).status_code == 401
    assert guest.get(f"/api/v1/engine-duels/rooms/{room.code}", params={"token": room.host_token}, headers=WEB).status_code == 401
    assert guest.get("/api/v1/decks", headers=WEB).status_code == 401
    assert guest.post("/api/v1/engine-duels/rooms", json={}, headers=WEB).status_code == 401
    assert guest.get("/media/cards/1", headers=WEB).status_code == 401


def test_changes_from_another_site_and_large_bodies_are_refused(server, room):
    guest = server.browser(signed_in=False)
    renamed = guest.patch(path(room), json={"token": room.guest_token, "name": "Mallory"}, headers=EVIL)
    assert renamed.status_code == 403 and room.guest_name == "Guest"
    assert guest.patch(path(room), json={"token": room.guest_token, "name": "Alex"}, headers=WEB).status_code == 204
    assert room.guest_name == "Alex"
    huge = guest.put(path(room, "/deck"), json={"token": room.guest_token, "ydk": "1\n" * 20000}, headers=WEB)
    assert huge.status_code == 413


def test_the_guest_takes_only_decks_the_host_shared(server, room, monkeypatch):
    guest = server.browser(signed_in=False)
    for other in ("main/Other.ydk", "../config.json"):
        taken = guest.put(path(room, "/deck"), json={"token": room.guest_token, "deck": other}, headers=WEB)
        assert taken.status_code == 403, other
    assert room.decks["guest"] is None


def test_the_guest_sees_pictures_only_of_its_own_and_visible_cards(server, room, monkeypatch):
    from src.web import media

    async def picture(request, image_id, v, size):
        return Response(b"jpeg", media_type="image/jpeg")

    monkeypatch.setattr(media, "card_picture", picture)
    room.decks["guest"] = {"name": "Elves", "main": [ELF] * 40, "extra": []}
    guest = server.browser(signed_in=False)
    assert guest.get(path(room, f"/cards/{ELF}"), params={"token": room.guest_token}, headers=WEB).content == b"jpeg"
    assert guest.get(path(room, f"/cards/{POT_OF_GREED}"), params={"token": room.guest_token}, headers=WEB).status_code == 404  # the host's card


def test_no_duel_yet_and_the_licence_page(server, room, monkeypatch):
    guest = server.browser(signed_in=False)
    assert guest.get(path(room, "/duel"), params={"token": room.guest_token}, headers=WEB).status_code == 404
    from src.services.duel import resources_client

    monkeypatch.setattr(resources_client, "status", lambda: {"engine": {"repo": "https://github.com/edo9300/ygopro-core.git", "commit": "abc", "license": "AGPL-3.0"}, "root": "/secret/path"})
    licences = guest.get("/api/v1/duel-public/licenses", headers=WEB)
    assert licences.status_code == 200 and "/secret/path" not in licences.text
    assert licences.json()["parts"] == [{"label": "Duel engine ygopro-core", "url": "https://github.com/edo9300/ygopro-core/tree/abc", "license": "AGPL-3.0"}]
    assert licences.json()["source"].startswith("https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker")


@pytest.fixture
def engine(server, tmp_path, monkeypatch):
    if not engine_bundle():
        pytest.skip("no duel resource bundle")
    monkeypatch.setenv("OPENYUGI_DUEL_HISTORY_DIR", str(tmp_path / "duels"))
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(engine_bundle())))
    from src.core import persistence as persistence_module
    from src.core.models import Deck
    from src.core.persistence import PersistenceManager

    pm = PersistenceManager(data_dir=str(tmp_path / "collections"), decks_dir=str(tmp_path / "decks"))
    os.makedirs(tmp_path / "collections", exist_ok=True)
    os.makedirs(tmp_path / "decks", exist_ok=True)
    monkeypatch.setattr(persistence_module, "persistence", pm)
    pm.save_deck(Deck(name="Legal", main=LEGAL), "Legal.ydk")
    return server


@requires_engine
def test_a_room_duel_between_host_and_guest(engine):
    from fastapi.testclient import TestClient

    with TestClient(engine.app) as client:  # one event loop, as in the server: the engine's worker belongs to it
        _room_duel(client, {**WEB, **engine.bearer("write")})


def _room_duel(client, as_host):
    host = guest = client  # the host by its key; the guest has nothing but its token
    opened = host.post("/api/v1/engine-duels/rooms", json={"format": "tcg", "first": "host", "name": "Host"}, headers=as_host)
    assert opened.status_code == 201, opened.text
    code, token, guest_token = opened.json()["code"], opened.json()["token"], opened.json()["guest_token"]
    room_path = f"/api/v1/duel-public/rooms/{code}"
    try:
        assert host.get(f"/api/v1/engine-duels/rooms/{code}", params={"token": token}, headers=as_host).json()["guest_token"] == guest_token
        assert host.put(f"/api/v1/engine-duels/rooms/{code}/deck", json={"token": token, "deck": "Legal.ydk"}, headers=as_host).json()["ok"]
        ydk = "#main\n" + "".join(f"{code}\n" for code in LEGAL) + "#extra\n!side\n"
        checked = guest.put(f"{room_path}/deck", json={"token": guest_token, "ydk": ydk}, headers=WEB).json()
        assert checked["ok"], checked
        assert host.post(f"/api/v1/engine-duels/rooms/{code}/ready", json={"token": token, "ready": True}, headers=as_host).json()["duel"] is None
        started = guest.post(f"{room_path}/ready", json={"token": guest_token, "ready": True}, headers=WEB).json()["duel"]
        assert started
        for _ in range(200):
            seen = guest.get(f"{room_path}/duel", params={"token": guest_token}, headers=WEB).json()
            mine = host.get(f"/api/v1/engine-duels/{started}", params={"token": token}, headers=as_host).json()
            if (mine["panel"]["prompt"] or {}).get("type") == "idle":
                break
            asyncio.run(asyncio.sleep(0.05))
        assert seen["seat"] == 1 and seen["board"]["p1"]["deck_name"].startswith("Guest")  # the guest sits at the bottom of its own view
        assert all(card["kind"] == "hidden" for card in seen["board"]["p2"]["hand"])
        assert all(f"/duel-public/rooms/{code}/cards/" in (card.get("image_url") or f"/duel-public/rooms/{code}/cards/") for card in seen["board"]["p1"]["hand"])
        assert seen["panel"]["prompt"] is None and seen["panel"]["waiting_for"]  # the host goes first
        assert guest.get(f"/api/v1/engine-duels/{started}", params={"token": guest_token}, headers=WEB).status_code == 401  # only through the room
        assert guest.post(f"{room_path}/surrender", json={"token": guest_token}, headers=WEB).status_code == 204
        for _ in range(50):
            state = host.get(f"/api/v1/engine-duels/rooms/{code}", params={"token": token}, headers=as_host).json()
            if state["last"]:
                break
            asyncio.run(asyncio.sleep(0.05))
        assert state["last"]["winner"] == "Host" and state["duel"] is None and state["ready"] is False
    finally:
        host.delete(f"/api/v1/engine-duels/rooms/{code}", params={"token": token}, headers=as_host)


def test_a_seat_that_stops_asking_counts_as_gone_and_comes_back(monkeypatch):
    from types import SimpleNamespace

    from src.services.duel import requests as duels
    from src.services.duel.session import Seat

    clock = [1000.0]
    monkeypatch.setattr(duels.time, "monotonic", lambda: clock[0])
    seats = [Seat(0, "human", "Host", "A", token="h" * 10), Seat(1, "human", "Guest", "B", token="g" * 10)]

    def connect(index):
        seats[index].connections += 1
        seats[index].disconnected_at = None

    def disconnect(index):
        seats[index].connections = max(0, seats[index].connections - 1)
        seats[index].disconnected_at = 1.0 if seats[index].connections == 0 else None

    session = SimpleNamespace(id="presence", mode="multiplayer", status="active", seats=seats, connect=connect, disconnect=disconnect)
    gone = lambda: [s.name for s in seats if s.kind == "human" and s.connections <= 0 and s.disconnected_at]  # noqa: E731  as presenter.panel
    duels._presence(session, seats[1])
    assert gone() == []  # the host has not asked yet: not "lost"
    duels._presence(session, seats[0])
    clock[0] += duels.GONE_AFTER + 1
    duels._presence(session, seats[1])
    assert gone() == ["Host"]  # stopped asking: its grace time runs
    duels._presence(session, seats[0])
    assert gone() == [] and seats[0].connections == 1
