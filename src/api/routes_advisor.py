"""Deck Advisor: ``/api/v1/advisor``. Reading needs ``read``; asking about a deck sends it, so like
``POST /decks/summary`` it needs ``write`` though nothing is changed; rebuilding the index needs ``admin``."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import Query

from src.api.common import ADMIN, _io_bound, make_router
from src.api.models_advisor import (AdvisorAsk, AdvisorChoices, AdvisorCompareAsk, AdvisorStatus, Analysis, Archetypes, Comparison,
                                    OpeningHands, OpeningHandsAsk, Recommendations, SetAside, SetAsideChange)
from src.services.advisor import requests as advisor

router = make_router("advisor")


def _ask(body: AdvisorAsk) -> advisor.Ask:
    return advisor.Ask(**body.model_dump(exclude={"after"}))


@router.get("/advisor/status", response_model=AdvisorStatus)
async def advisor_status() -> Dict[str, Any]:
    """Whether the card relationship index is there, being built or out of date."""
    return await advisor.status()


@router.get("/advisor/choices", response_model=AdvisorChoices)
async def advisor_choices() -> Dict[str, Any]:
    """Modes, criteria, categories and ownership filters, with the owner's defaults."""
    return await _io_bound(advisor.choices)


@router.get("/advisor/archetypes", response_model=Archetypes)
async def advisor_archetypes() -> Dict[str, Any]:
    """Archetypes with at least five cards, for starting suggestions when a deck is still empty."""
    return {"archetypes": await advisor.archetypes()}


@router.post("/advisor/index", response_model=AdvisorStatus, dependencies=ADMIN)
async def rebuild_index() -> Dict[str, Any]:
    """Build the card relationship index anew, in the background (several minutes); the status says when it is done."""
    from src.services.advisor.service import advisor_service

    if not advisor_service.building:
        asyncio.ensure_future(advisor_service.ensure_index(force=True))
        await asyncio.sleep(0)
    return await advisor.status()


@router.post("/advisor/recommend", response_model=Recommendations)
async def recommend(body: AdvisorAsk) -> Dict[str, Any]:
    """Cards that fit the deck, best first, each with the reasons, warnings, owned copies and price."""
    return await advisor.recommend(_ask(body))


@router.post("/advisor/analysis", response_model=Analysis)
async def analysis(body: AdvisorAsk) -> Dict[str, Any]:
    """The deck as a whole: sizes, roles, opening hand probabilities, problems and possible swaps."""
    return await advisor.analyse(_ask(body))


@router.post("/advisor/compare", response_model=Comparison)
async def compare(body: AdvisorCompareAsk) -> Dict[str, Any]:
    """The deck before and after a change, measured the same way. Nothing is changed."""
    return await advisor.compare(_ask(body), body.after)


@router.post("/advisor/opening-hands", response_model=OpeningHands)
async def opening_hands(body: OpeningHandsAsk) -> Dict[str, Any]:
    """Opening hands measured with the rules engine, optionally against a changed list on the same seeds.
    Needs the duel engine (Settings → Duel engine); without it the answer says so."""
    return await advisor.opening_hands(body.main, body.extra, body.after.model_dump() if body.after else None, body.hands)


@router.get("/advisor/set-aside", response_model=SetAside)
async def set_aside(deck: str = Query(..., min_length=1, max_length=300, description="`group/name`")) -> Dict[str, Any]:
    """Cards the owner does not want suggested for this deck."""
    return await _io_bound(advisor.set_aside, deck)


@router.put("/advisor/set-aside", response_model=SetAside)
async def change_set_aside(body: SetAsideChange) -> Dict[str, Any]:
    """Replace the cards set aside for this deck; an empty list takes them all back."""
    return await _io_bound(advisor.set_aside_change, body.deck, body.cards)
