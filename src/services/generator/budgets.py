"""Optimisation budgets (Settings and the Deck Generator).

Every budget runs in the background worker and is cancellable; longer budgets are only used
when explicitly selected. ``static`` is the optimiser effort (see optimizer.EFFORT); the engine
parts need the duel engine and are skipped without it.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Optional

BUDGETS: Dict[str, Dict[str, Any]] = {
    "fast": {"label": "Fast (static analysis only)", "static": "fast", "time": 10,
             "opening": 0, "opening_decks": 0, "lines": None, "rounds": 0},
    "balanced": {"label": "Balanced (+ engine opening hands for the best)", "static": "balanced", "time": 30,
                 "opening": 100, "opening_decks": 3, "lines": None, "rounds": 0},
    "advanced": {"label": "Advanced (+ multi-step engine lines, one improvement round)", "static": "deep",
                 "time": 150, "opening": 100, "opening_decks": 5,
                 "lines": {"hands": 12, "beam": 3, "depth": 6, "decks": 3}, "rounds": 1},
    "expert": {"label": "Expert (more hands, deeper lines, up to three improvement rounds, simulated duels)", "static": "expert",
               "time": 600, "opening": 200, "opening_decks": 5,
               "lines": {"hands": 30, "beam": 4, "depth": 8, "decks": 5}, "rounds": 3,
               # whole simulated duels (src/services/strategy/simulation.py): the best proposals against each
               # other (and the chosen decks), and an improvement only if it also wins the direct comparison
               "duels": {"seeds": 2, "decks": 3, "opponents": 2, "level": "easy", "head_to_head": 3}},
}
ALIASES = {"deep": "advanced"}
CUSTOM_LIMITS = {"time": (10, 1800), "hands": (4, 60), "beam": (1, 6), "depth": (2, 10), "rounds": (0, 5),
                 "decks": (1, 10), "duel_seeds": (0, 10), "head_to_head": (0, 10)}


def labels() -> Dict[str, str]:
    out = {k: v["label"] for k, v in BUDGETS.items()}
    out["custom"] = "Custom (your own time, hands, beam, depth, rounds, simulated duels)"
    return out


def budget_for(effort: Optional[str], custom: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    effort = ALIASES.get(effort or "balanced", effort or "balanced")
    if effort == "custom":
        b = copy.deepcopy(BUDGETS["advanced"])
        c = custom or {}

        def clamp(key, default):
            lo, hi = CUSTOM_LIMITS[key]
            try:
                return max(lo, min(hi, int(c.get(key, default))))
            except (TypeError, ValueError):
                return default
        b["time"] = clamp("time", b["time"])
        b["rounds"] = clamp("rounds", b["rounds"])
        b["lines"] = {"hands": clamp("hands", 12), "beam": clamp("beam", 3), "depth": clamp("depth", 6),
                      "decks": clamp("decks", 3)}
        seeds, h2h = clamp("duel_seeds", 0), clamp("head_to_head", 0)
        b["duels"] = {"seeds": seeds, "decks": min(5, b["lines"]["decks"]), "opponents": 2, "level": "easy",
                      "head_to_head": h2h} if seeds or h2h else None
        b["static"] = "expert" if b["time"] >= 300 else "deep"
        b["label"] = "Custom"
        b["name"] = "custom"
        return b
    b = copy.deepcopy(BUDGETS.get(effort) or BUDGETS["balanced"])
    b["name"] = effort if effort in BUDGETS else "balanced"
    return b
