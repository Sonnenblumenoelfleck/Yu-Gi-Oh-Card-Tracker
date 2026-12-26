"""How much one decision may cost: the levels of the computer opponent and of simulations.

Every search is bounded by all of these at once; whatever runs out first ends it, and the best line found so far is
used. ``OPENYUGI_AI_MAX_LEVEL`` caps the level a server offers (for small machines).
"""
from __future__ import annotations

import os
from typing import Any, Dict

LEVELS: Dict[str, Dict[str, Any]] = {
    # beam: lines kept per step; depth: own actions per line; branch: actions tried per position;
    # sub: alternatives tried for a choice inside an action (targets, materials); worlds: sampled positions of the
    # unknown cards; seconds and nodes: the hard limits of one decision; reply: lines that end the turn are judged after
    # the opponent's next turn, played by a simple model (duel_service/strategy/planner.Search.reply). Off for every
    # level: measured, it made the opponent lose (2:28 against itself without it, docs/StrategicAI-Benchmarks.md).
    "easy": {"beam": 2, "depth": 6, "branch": 6, "sub": 1, "worlds": 1, "seconds": 0.6, "nodes": 60, "caution": 0.0, "reply": False},
    "normal": {"beam": 3, "depth": 10, "branch": 10, "sub": 2, "worlds": 2, "seconds": 1.5, "nodes": 180, "caution": 0.15, "reply": False},
    "hard": {"beam": 4, "depth": 14, "branch": 14, "sub": 3, "worlds": 3, "seconds": 4.0, "nodes": 500, "caution": 0.25, "reply": False},
}
ORDER = ["easy", "normal", "hard"]


def max_level() -> str:
    wanted = os.environ.get("OPENYUGI_AI_MAX_LEVEL", "hard").strip().lower()
    return wanted if wanted in LEVELS else "hard"


def budget(level: str, *, low_memory: bool = False) -> Dict[str, Any]:
    """The limits of ``level``, capped by the server's highest level and, in Low Memory mode, by "easy"."""
    level = level if level in LEVELS else "normal"
    cap = ORDER.index(max_level())
    if low_memory:
        cap = 0
    chosen = dict(LEVELS[ORDER[min(ORDER.index(level), cap)]], level=ORDER[min(ORDER.index(level), cap)])
    switch = os.environ.get("OPENYUGI_AI_REPLY", "").strip().lower()  # for measuring it: on or off for every level
    if switch in ("1", "on", "true", "0", "off", "false"):
        chosen["reply"] = switch in ("1", "on", "true")
    return chosen
