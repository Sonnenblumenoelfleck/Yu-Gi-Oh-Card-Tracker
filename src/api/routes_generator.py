"""Deck Generator: ``/api/v1/generator``. Reading needs ``read``; starting, stopping and checking need ``write``.
A proposal is saved with ``POST /api/v1/decks`` like any deck."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException, Response

from src.api.common import _io_bound, bad_request, make_router
from src.api.models_generator import (CheckAsk, GeneratorAsk, GeneratorChoices, GeneratorHands, GeneratorHandsAsk, GeneratorJob, OwnershipCheck,
                                      UpgradeAsk)
from src.services.generator import requests as generator
from src.services.generator.service import TooManyJobs

router = make_router("generator")


def _request(body: GeneratorAsk) -> Dict[str, Any]:
    return body.model_dump(exclude={"deck", "deck_id"}, exclude_none=True)


@router.get("/generator/choices", response_model=GeneratorChoices)
async def generator_choices() -> Dict[str, Any]:
    """Goals, efforts, diversity, ownership, monster classes and summoning focus, with the owner's defaults."""
    return await _io_bound(generator.choices)


@router.post("/generator/jobs", response_model=GeneratorJob, status_code=202)
async def start_generation(body: GeneratorAsk) -> Dict[str, Any]:
    """Build complete decks in the background; ask ``GET /generator/jobs/{id}`` how far it is."""
    try:
        return {**await generator.start(_request(body)), "result": None, "cards": {}}
    except TooManyJobs as error:
        raise HTTPException(429, str(error)) from None
    except ValueError as error:
        raise bad_request(str(error)) from None


@router.post("/generator/upgrades", response_model=GeneratorJob, status_code=202)
async def start_upgrade(body: UpgradeAsk) -> Dict[str, Any]:
    """Missing-card suggestions for one deck: which cards to add or take out, with what they cost."""
    try:
        return {**await generator.start({**_request(body), "deck_id": body.deck_id}, "upgrade", body.deck.model_dump()),
                "result": None, "cards": {}}
    except TooManyJobs as error:
        raise HTTPException(429, str(error)) from None


@router.get("/generator/jobs/{job_id}", response_model=GeneratorJob)
async def generation(job_id: str) -> Dict[str, Any]:
    """Progress, and when done the proposals with every card they name."""
    found = await generator.job(job_id)
    if found is None:
        raise HTTPException(404, "No such generation (they are kept until the server restarts)")
    return found


@router.delete("/generator/jobs/{job_id}", status_code=204)
async def stop_generation(job_id: str) -> Response:
    """Stop a generation; its worker is gone when this answers. Another account's generation is not found."""
    if not generator.is_own(job_id):
        raise HTTPException(404, "There is no such generation")
    if not await generator.cancel(job_id):
        raise HTTPException(409, "This generation is not running")
    return Response(status_code=204)


@router.post("/generator/check", response_model=OwnershipCheck)
async def check_ownership(body: CheckAsk) -> Dict[str, Any]:
    """Whether the collections as they are now still cover a proposal."""
    return await _io_bound(generator.check, body.deck.model_dump(), _request(body))


@router.post("/generator/opening-hands", response_model=GeneratorHands)
async def opening_hands(body: GeneratorHandsAsk) -> Dict[str, Any]:
    """A proposal tested with the rules engine: 200 opening hands and 20 explored first turns (about a minute).
    Needs the duel engine (Settings → Duel engine); without it the answer says so."""
    return await generator.opening_hands(body.model_dump(), body.goal)
