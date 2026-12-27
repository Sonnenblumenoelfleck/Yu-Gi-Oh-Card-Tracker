"""Duel simulations of the account's own decks (docs/StrategicAI.md, "Whole duels: simulation").

Starting one needs the scope ``write`` (it costs the server time); reading the own ones ``read``. Another account's
simulation does not exist for anyone: the same 404 as for an id that never was.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field

from src.api.common import make_router
from src.core import user_scope
from src.services.strategy.sim_jobs import SimulationRefused, simulation_jobs

router = make_router("simulations")
GONE = "No such simulation (they are kept until the server restarts)"


class SimulationAsk(BaseModel):
    model_config = {"extra": "forbid"}

    deck: str = Field(..., max_length=200, description="A deck file of the own library")
    opponents: List[str] = Field(..., min_length=1, max_length=5, description="Deck files of the own library")
    seeds: int = Field(2, ge=1, le=10, description="Every seed is played from both sides")
    level: Literal["easy", "normal", "hard", "basic"] = "easy"


class SimulationOpponent(BaseModel):
    name: Optional[str] = None
    wins: int = 0
    losses: int = 0
    draws: int = 0
    win_rate: Optional[float] = None
    interval: List[float] = []
    turns_median: Optional[int] = None


class SimulationResult(BaseModel):
    played: int = 0
    planned: int = 0
    stopped: bool = False
    wins: int = 0
    losses: int = 0
    draws: int = 0
    errors: int = 0
    win_rate: Optional[float] = Field(None, description="Of the decided duels")
    interval: List[float] = Field(default_factory=list, description="95 % range of the win rate (Wilson)")
    opponents: List[SimulationOpponent] = []
    seconds: Optional[float] = None


class Simulation(BaseModel):
    id: str
    status: Literal["queued", "running", "stopping", "stopped", "done", "error"]
    deck: str
    opponents: List[str]
    seeds: int
    level: str
    played: int = 0
    planned: int = 0
    started: float
    error: Optional[str] = None
    result: Optional[SimulationResult] = None


def _public(job: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in job.items() if k != "owner"}


@router.post("/simulations", response_model=Simulation, status_code=202)
async def start_simulation(body: SimulationAsk) -> Dict[str, Any]:
    """Simulated duels of an own deck against own decks, both sides played by the computer opponent."""
    try:
        job = simulation_jobs.start(user_scope.current_user_id(), body.deck, body.opponents, seeds=body.seeds, level=body.level)
    except SimulationRefused as error:
        raise HTTPException(400, str(error)) from None
    return _public(job)


@router.get("/simulations", response_model=List[Simulation])
async def own_simulations() -> List[Dict[str, Any]]:
    return [_public(j) for j in simulation_jobs.list(user_scope.current_user_id())]


@router.get("/simulations/{job_id}", response_model=Simulation)
async def simulation(job_id: str) -> Dict[str, Any]:
    job = simulation_jobs.get(job_id, user_scope.current_user_id())
    if job is None:
        raise HTTPException(404, GONE)
    return _public(job)


@router.delete("/simulations/{job_id}", status_code=204)
async def stop_simulation(job_id: str) -> Response:
    """Stops it; what it measured so far stays its result."""
    if not simulation_jobs.stop(job_id, user_scope.current_user_id()):
        raise HTTPException(404, GONE)
    return Response(status_code=204)
