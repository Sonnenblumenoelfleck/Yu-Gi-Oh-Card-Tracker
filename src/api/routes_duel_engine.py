"""The duel engine in the settings: ``/api/v1/settings/duel-engine`` (admin, like every setting; docs/DuelEngine.md)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.api.common import ADMIN, _io_bound, bad_request, make_router
from src.services.duel import settings as engine

router = make_router("duel engine")


class EngineVersion(BaseModel):
    commit: Optional[str] = None
    date: Optional[str] = None
    repo: Optional[str] = None
    license: Optional[str] = None


class EngineAction(BaseModel):
    action: str
    ok: bool
    error: Optional[str] = None
    started: float
    ended: float


class DuelEngineStatus(BaseModel):
    installed: bool
    bundle: Optional[str] = None
    protocol: Optional[str | int] = None
    engine: EngineVersion
    engine_api: Optional[str] = None
    scripts: EngineVersion
    database: EngineVersion
    database_files: List[str] = []
    cards: Optional[int] = None
    playable: Optional[int] = None
    missing_scripts: Optional[int] = None
    compatible: Optional[bool] = None
    script_warnings: List[str] = []
    last_update: Optional[str] = None
    last_error: Optional[str] = None
    previous: int = Field(0, description="Versions kept for a rollback")
    active_duels: int
    running: Optional[str] = Field(None, description="The action running now")
    output: List[str] = []
    last_action: Optional[EngineAction] = None
    auto_update_days: Literal[0, 7, 30]


class DuelEngineChange(BaseModel):
    model_config = {"extra": "forbid"}

    auto_update_days: Literal[0, 7, 30]


@router.get("/settings/duel-engine", response_model=DuelEngineStatus, dependencies=ADMIN)
async def duel_engine_status() -> Dict[str, Any]:
    """What is installed (engine, card scripts, card database), what runs, the last action and the automatic updates."""
    return await _io_bound(engine.status)


@router.patch("/settings/duel-engine", response_model=DuelEngineStatus, dependencies=ADMIN)
async def change_duel_engine(body: DuelEngineChange) -> Dict[str, Any]:
    await _io_bound(engine.change, body.auto_update_days)
    return await _io_bound(engine.status)


@router.post("/settings/duel-engine/{action}", response_model=DuelEngineStatus, status_code=202, dependencies=ADMIN)
async def duel_engine_action(action: Literal["install", "update", "verify", "rollback"]) -> Dict[str, Any]:
    """Install the pinned versions, update to the newest checked ones, check, or go back to the previous version.
    Runs in the background (installing builds the engine: minutes); the status says when it has ended."""
    try:
        await engine.act(action)
    except engine.EngineActionError as error:
        raise bad_request(str(error)) from None
    return await _io_bound(engine.status)
