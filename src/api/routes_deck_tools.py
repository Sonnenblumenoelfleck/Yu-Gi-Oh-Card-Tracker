"""Deck Advisor and Generator settings, and the historical card pool.

``/api/v1/settings/deck-tools`` (admin, like every setting) and ``/api/v1/editions`` (reading needs ``read``; asking what
a pool means sends it, so it needs ``write``; rebuilding the edition index needs ``admin``)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, Query
from pydantic import BaseModel, Field

from src.api.auth import require_scope
from src.api.common import ADMIN, _io_bound, bad_request, make_router
from src.api.models_advisor import Choice, HistoryPool
from src.services.advisor import settings as deck_tools
from src.services.history import requests as editions

router = make_router("deck tools")


class DeckToolsSettings(BaseModel):
    advisor_enabled: bool
    advisor_mode: str
    advisor_weights: Dict[str, float] = {}
    advisor_auto_refresh: bool
    advisor_auto_index: bool
    advisor_simulation: bool
    advisor_ownership: str
    advisor_max_price: Optional[float] = None
    advisor_budget: Optional[float] = None
    advisor_cooccurrence: bool
    advisor_limit: int
    advisor_sync_on_open: bool
    advisor_sync_on_change: bool
    advisor_sync_periodic: bool
    advisor_sync_interval: int
    advisor_sync_incremental: bool
    generator_collections: List[str] = []
    generator_region: str
    generator_eligibility: str
    generator_main_size: int
    generator_goal: str
    generator_effort: str
    generator_time_budget: int
    generator_max_workers: int
    generator_count: int
    generator_diversity: str
    generator_engine_validation: bool
    generator_memory_mb: int
    advisor_history: Optional[HistoryPool] = Field(None, description="The advisor's card pool from the last visit")
    generator_history: Optional[HistoryPool] = Field(None, description="The generator's card pool from the last visit")


class DeckToolsChange(BaseModel):
    model_config = {"extra": "forbid"}

    advisor_enabled: Optional[bool] = None
    advisor_mode: Optional[str] = Field(None, max_length=40)
    advisor_auto_refresh: Optional[bool] = None
    advisor_auto_index: Optional[bool] = None
    advisor_simulation: Optional[bool] = None
    advisor_ownership: Optional[Literal["all", "owned", "not_owned", "sufficient"]] = None
    advisor_max_price: Optional[float] = Field(None, ge=0)
    advisor_budget: Optional[float] = Field(None, ge=0)
    advisor_cooccurrence: Optional[bool] = None
    advisor_limit: Optional[int] = Field(None, ge=5, le=100)
    advisor_sync_on_open: Optional[bool] = None
    advisor_sync_on_change: Optional[bool] = None
    advisor_sync_periodic: Optional[bool] = None
    advisor_sync_interval: Optional[Literal[1, 5, 10, 15, 30, 60]] = None
    advisor_sync_incremental: Optional[bool] = None
    generator_collections: Optional[List[str]] = Field(None, max_length=100)
    generator_region: Optional[Literal["eu", "na", "ocg"]] = None
    generator_eligibility: Optional[Literal["logical", "strict"]] = None
    generator_main_size: Optional[int] = Field(None, ge=40, le=60)
    generator_goal: Optional[str] = Field(None, max_length=40)
    generator_effort: Optional[Literal["fast", "balanced", "advanced", "expert"]] = None
    generator_time_budget: Optional[int] = Field(None, ge=5, le=1800)
    generator_max_workers: Optional[int] = Field(None, ge=1, le=4)
    generator_count: Optional[int] = Field(None, ge=1, le=10)
    generator_diversity: Optional[Literal["quality", "balanced", "max", "variants"]] = None
    generator_engine_validation: Optional[bool] = None
    generator_memory_mb: Optional[int] = Field(None, ge=512, le=3072)
    advisor_history: Optional[HistoryPool] = None
    generator_history: Optional[HistoryPool] = None
    clear: List[Literal["advisor_max_price", "advisor_budget"]] = Field(default_factory=list, description="Settings to set back to none")


class IndexState(BaseModel):
    present: bool
    building: bool
    stale: bool = False
    cards: int = 0
    editions: int = 0
    built: Optional[str] = None
    last_error: Optional[str] = None


class CollectionsState(BaseModel):
    revision: int
    collections: int
    last_check: Optional[str] = None
    last_error: Optional[str] = None


class DeckToolsStatus(BaseModel):
    advisor: IndexState
    editions: IndexState
    collections: CollectionsState


class DeckToolsAnswer(BaseModel):
    settings: DeckToolsSettings
    status: DeckToolsStatus


class EditionChoices(BaseModel):
    modes: List[Choice]
    eras: List[Choice]
    regions: List[Choice]
    eligibility: List[Choice]
    present: bool = Field(..., description="Whether the edition index is there")
    building: bool
    last_error: Optional[str] = None


class Edition(BaseModel):
    id: str
    label: str
    code: str = ""
    date: Optional[str] = None
    confidence: str = Field(..., description="verified, inferred or unknown release date in this region")
    type: str = ""


class Editions(BaseModel):
    editions: List[Edition]


class PoolMeaning(BaseModel):
    description: str
    errors: List[str] = []
    active: bool
    eligible_cards: Optional[int] = Field(None, description="Cards the pool allows, when the advisor's index is loaded")
    inferred_dates: Optional[int] = None


def _answer() -> Dict[str, Any]:
    return {"settings": deck_tools.values(), "status": deck_tools.status()}


@router.get("/settings/deck-tools", response_model=DeckToolsAnswer, dependencies=ADMIN)
async def get_deck_tools() -> Dict[str, Any]:
    """The settings of the Deck Advisor, the Deck Generator and their indexes, and how far the indexes are."""
    return await _io_bound(_answer)


@router.patch("/settings/deck-tools", response_model=DeckToolsAnswer, dependencies=ADMIN)
async def change_deck_tools(body: DeckToolsChange) -> Dict[str, Any]:
    wanted = {k: v for k, v in body.model_dump(exclude={"clear"}, exclude_unset=True).items() if v is not None}
    wanted.update({key: None for key in body.clear})
    if not wanted:
        raise bad_request("No changes given")
    await _io_bound(deck_tools.change, wanted)
    return await _io_bound(_answer)


@router.post("/settings/deck-tools/{action}", response_model=DeckToolsAnswer, dependencies=ADMIN)
async def deck_tools_action(action: Literal["refresh", "check", "rebuild"]) -> Dict[str, Any]:
    """refresh: count the collections again; check: every index, rebuilt where out of date; rebuild: all anew (minutes)."""
    await deck_tools.act(action)
    return await _io_bound(_answer)


@router.get("/editions/choices", response_model=EditionChoices)
async def edition_choices() -> Dict[str, Any]:
    """Kinds of card pools, eras, regions and eligibility, and whether the edition index is there."""
    return await _io_bound(editions.choices)


@router.get("/editions", response_model=Editions)
async def find_editions(region: Literal["eu", "na", "ocg"] = "eu", q: str = Query("", max_length=100),
                        limit: int = Query(50, ge=1, le=3000)) -> Dict[str, Any]:
    """Editions with their release date in a region, by code, name or year, oldest first."""
    return {"editions": await _io_bound(editions.search, region, q, limit)}


@router.post("/editions/pool", response_model=PoolMeaning)
async def pool_meaning(body: HistoryPool) -> Dict[str, Any]:
    """A card pool in words, its problems, and how many cards it allows."""
    return await _io_bound(editions.describe, body.model_dump())


@router.post("/editions/index", response_model=EditionChoices, dependencies=ADMIN)
async def rebuild_editions() -> Dict[str, Any]:
    """Build the edition index anew in the background."""
    from src.services.history.service import edition_service

    asyncio.ensure_future(edition_service.ensure(force=True))
    await asyncio.sleep(0)
    return await _io_bound(editions.choices)
