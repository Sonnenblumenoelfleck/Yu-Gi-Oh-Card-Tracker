"""What works without signing in for engine duels: ``/api/v1/duel-public`` (docs/DuelEngine.md).

The deliberate exception to "everything under /api needs a session": the guest of a multiplayer room has no
account. Each guest route needs the room's guest token, works only for the guest's own side and reaches nothing
but that room: the lobby, its deck (one the host shared, or a pasted list), its view of the duel, its decisions,
and the pictures of cards it may see. The licence page is public, as the AGPL asks of a program used over a
network. The middleware still refuses changes from other sites and large bodies here (``auth_middleware``).
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from src.api.auth import public_route
from src.api.common import _io_bound
from src.api.models_engine_duels import (ChoiceAsk, DeckCheck, DuelLicenses, EngineDuelView, Names, ReadyAnswer, ReadyAsk,
                                         RoomDeckAsk, RoomNameAsk, RoomState, TokenAsk)
from src.api.routes_engine_duels import _guard, guarded
from src.services.duel import requests as duels
from src.services.duel import rooms

PREFIX = "/api/v1/duel-public"
public_router = APIRouter(prefix=PREFIX, tags=["duel guests"], dependencies=[Depends(public_route)])
TOKEN = Query(..., min_length=8, max_length=100)
SOURCE = "https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker"
UPSTREAM = "https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker"
PARTS = (("engine", "Duel engine ygopro-core"), ("scripts", "CardScripts"), ("database", "Card database (BabelCDB)"),
         ("strings", "Prompt strings (Distribution)"))


@public_router.get("/licenses", response_model=DuelLicenses)
async def licenses() -> Dict[str, Any]:
    """Where the source code of everything a duel runs is, and under which licence."""
    from src.services.backup_service import app_version
    from src.services.duel.resources_client import status

    found = await _io_bound(status)
    parts = []
    for key, label in PARTS:
        part = found.get(key) or {}
        if part.get("repo"):
            commit = part.get("commit") or ""
            parts.append({"label": label, "url": part["repo"].removesuffix(".git") + (f"/tree/{commit}" if commit else ""),
                          "license": part.get("license")})
    version = await _io_bound(app_version)
    return {"source": SOURCE if version == "unknown" else f"{SOURCE}/tree/{version}", "version": version, "upstream": UPSTREAM, "parts": parts}


def _picture(code: str, token: str):
    return lambda card: f"{PREFIX}/rooms/{code}/cards/{card}?token={token}"


@public_router.get("/rooms/{code}", response_model=RoomState)
async def guest_room(code: str, token: str = TOKEN) -> Dict[str, Any]:
    return _guard(lambda: rooms.state(code, token, "guest"))


@public_router.patch("/rooms/{code}", status_code=204)
async def guest_name(code: str, body: RoomNameAsk) -> Response:
    _guard(lambda: rooms.rename(code, body.token, body.name, "guest"))
    return Response(status_code=204)


@public_router.put("/rooms/{code}/deck", response_model=DeckCheck)
async def guest_deck(code: str, body: RoomDeckAsk) -> Dict[str, Any]:
    return await _io_bound(_guard, lambda: rooms.choose_deck(code, body.token, body.deck, body.ydk, "guest"))


@public_router.post("/rooms/{code}/ready", response_model=ReadyAnswer)
async def guest_ready(code: str, body: ReadyAsk) -> Dict[str, Any]:
    return {"duel": await guarded(rooms.set_ready(code, body.token, body.ready, "guest"))}


@public_router.get("/rooms/{code}/duel", response_model=EngineDuelView)
async def guest_duel(code: str, token: str = TOKEN) -> Dict[str, Any]:
    def work():
        duel, seat_token = rooms.duel_of(code, token, "guest")
        return duels.view(duel, seat_token, image_url=_picture(code, token))
    return _guard(work)


@public_router.post("/rooms/{code}/choice", status_code=204)
async def guest_choice(code: str, body: ChoiceAsk) -> Response:
    duel, seat_token = _guard(lambda: rooms.duel_of(code, body.token, "guest"))
    await guarded(duels.answer(duel, seat_token, body.seq, body.choice.model_dump(exclude_none=True, by_alias=True)))
    return Response(status_code=204)


@public_router.post("/rooms/{code}/surrender", status_code=204)
async def guest_surrender(code: str, body: TokenAsk) -> Response:
    duel, seat_token = _guard(lambda: rooms.duel_of(code, body.token, "guest"))
    await guarded(duels.surrender(duel, seat_token))
    return Response(status_code=204)


@public_router.get("/rooms/{code}/names", response_model=Names)
async def guest_names(code: str, token: str = TOKEN, q: str = Query("", max_length=60)) -> Dict[str, Any]:
    def work():
        duel, seat_token = rooms.duel_of(code, token, "guest")
        return {"names": duels.announce_options(duel, seat_token, q)}
    return _guard(work)


@public_router.get("/rooms/{code}/cards/{card}", response_class=Response,
                   responses={200: {"content": {"image/jpeg": {}}, "description": "The picture"}})
async def guest_picture(request: Request, code: str, card: int = Path(..., ge=1, lt=10 ** 12), token: str = TOKEN) -> Response:
    """Only cards of the guest's own deck or cards the guest can see: no picture tells it the other deck."""
    if not _guard(lambda: rooms.picture_allowed(code, token, card)):
        raise HTTPException(404, "No picture")
    from src.web.media import card_picture

    return await card_picture(request, card, None, "normal")
