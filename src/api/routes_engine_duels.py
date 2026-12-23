"""Engine duels at this device: ``/api/v1/engine-duels`` (docs/DuelEngine.md). A seat is known by its token; the
page keeps it. Reading needs ``read``; starting, deciding and checking need ``write``."""

from __future__ import annotations

from typing import Any, Awaitable, Dict

from fastapi import HTTPException, Query, Response

from src.api.common import _io_bound, bad_request, make_router
from src.api.models_engine_duels import (ChoiceAsk, DeckCheck, DeckCheckAsk, DeckChecks, EngineDuelView, EngineSetup, History,
                                         Names, ReadyAnswer, ReadyAsk, ReplayCheck, RoomAsk, RoomCreated, RoomDeckAsk, RoomNameAsk,
                                         RoomState, StartAsk, Started, TokenAsk)
from src.services.duel import requests as duels
from src.services.duel import rooms

router = make_router("engine duels")


def _guard(work):
    try:
        return work()
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    except PermissionError as error:
        raise HTTPException(403, str(error)) from None
    except duels.DuelRequestError as error:
        raise bad_request(str(error)) from None


async def guarded(work: Awaitable[Any]) -> Any:
    """``_guard`` for work that waits."""
    try:
        return await work
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    except PermissionError as error:
        raise HTTPException(403, str(error)) from None
    except duels.DuelRequestError as error:
        raise bad_request(str(error)) from None


@router.get("/engine-duels/setup", response_model=EngineSetup)
async def engine_setup() -> Dict[str, Any]:
    """Whether the duel engine is installed, its formats and the modes at this device."""
    return await _io_bound(duels.setup)


@router.post("/engine-duels/check", response_model=DeckChecks)
async def check_decks(body: DeckCheckAsk) -> Dict[str, Any]:
    """The decks as the engine would play them in this format: errors and warnings."""
    try:
        return {"decks": await _io_bound(duels.check_saved, body.format, body.decks, body.collection)}
    except duels.DuelRequestError as error:
        raise bad_request(str(error)) from None


@router.post("/engine-duels", response_model=Started, status_code=201)
async def start_duel(body: StartAsk) -> Dict[str, Any]:
    """A duel at this device: two players (hot seat), solo practice or against the AI."""
    try:
        return await duels.start(body.mode, body.format, body.deck, body.deck2, body.first, body.seed, body.ai_kind, body.collection)
    except duels.DuelRequestError as error:
        raise bad_request(str(error)) from None


@router.get("/engine-duels/history", response_model=History)
async def duel_history(limit: int = Query(200, ge=1, le=1000)) -> Dict[str, Any]:
    """Finished duels, the newest first (kept on the server only)."""
    return {"duels": await _io_bound(duels.history, limit)}


@router.post("/engine-duels/history/{duel_id}/replay", response_model=ReplayCheck)
async def replay(duel_id: str) -> Dict[str, Any]:
    """Run a recorded duel again with the same engine, scripts and database, and say whether it ends the same."""
    return await duels.verify_replay(duel_id)


@router.post("/engine-duels/rooms", response_model=RoomCreated, status_code=201)
async def open_room(body: RoomAsk) -> Dict[str, Any]:
    """A private room for a duel with someone else; send the invitation (code and guest token) privately."""
    return _guard(lambda: rooms.create(body.name, body.format, body.time_bank, body.first, body.shared_decks))


@router.get("/engine-duels/rooms/{code}", response_model=RoomState)
async def room_state(code: str, token: str = Query(..., min_length=8, max_length=100)) -> Dict[str, Any]:
    return _guard(lambda: rooms.state(code, token, "host"))


@router.patch("/engine-duels/rooms/{code}", status_code=204)
async def rename_host(code: str, body: RoomNameAsk) -> Response:
    _guard(lambda: rooms.rename(code, body.token, body.name, "host"))
    return Response(status_code=204)


@router.put("/engine-duels/rooms/{code}/deck", response_model=DeckCheck)
async def host_deck(code: str, body: RoomDeckAsk) -> Dict[str, Any]:
    """The host's deck for the next duel, checked for the room's format."""
    return await _io_bound(_guard, lambda: rooms.choose_deck(code, body.token, body.deck, body.ydk, "host"))


@router.post("/engine-duels/rooms/{code}/ready", response_model=ReadyAnswer)
async def host_ready(code: str, body: ReadyAsk) -> Dict[str, Any]:
    """Ready or not; the duel starts when both are ready."""
    return {"duel": await guarded(rooms.set_ready(code, body.token, body.ready, "host"))}


@router.delete("/engine-duels/rooms/{code}", status_code=204)
async def close_room(code: str, token: str = Query(..., min_length=8, max_length=100)) -> Response:
    """Close the room; a running duel there is given up."""
    _guard(lambda: rooms.close(code, token))
    return Response(status_code=204)


@router.get("/engine-duels/{duel_id}", response_model=EngineDuelView)
async def duel_view(duel_id: str, token: str = Query(..., min_length=8, max_length=100)) -> Dict[str, Any]:
    """The board, the decision and the log as this seat sees them."""
    return _guard(lambda: duels.view(duel_id, token))


@router.post("/engine-duels/{duel_id}/choice", status_code=204)
async def decide(duel_id: str, body: ChoiceAsk) -> Response:
    """Answer the engine's question (``seq`` of the decision it answers)."""
    choice = body.choice.model_dump(exclude_none=True, by_alias=True)
    try:
        await duels.answer(duel_id, body.token, body.seq, choice)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    except PermissionError as error:
        raise HTTPException(403, str(error)) from None
    except duels.DuelRequestError as error:
        raise bad_request(str(error)) from None
    return Response(status_code=204)


@router.post("/engine-duels/{duel_id}/surrender", status_code=204)
async def surrender(duel_id: str, body: TokenAsk) -> Response:
    try:
        await duels.surrender(duel_id, body.token)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    except PermissionError as error:
        raise HTTPException(403, str(error)) from None
    return Response(status_code=204)


@router.get("/engine-duels/{duel_id}/names", response_model=Names)
async def names(duel_id: str, token: str = Query(..., min_length=8, max_length=100), q: str = Query("", max_length=60)) -> Dict[str, Any]:
    """Card names to declare (at least three letters)."""
    return {"names": _guard(lambda: duels.announce_options(duel_id, token, q))}
