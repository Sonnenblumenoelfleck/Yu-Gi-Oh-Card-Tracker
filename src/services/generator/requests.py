"""The Deck Generator for requests from outside the service (``/api/v1/generator``, assistants).

A request names what the decks may use (collections, ownership, budget, historical card pool, mechanics, ban list) and
how to build them (goal, archetype, sizes, effort, how many). This module turns it into the settings of
``GeneratorService``, starts the job in its worker process, and gives its progress and result with a short entry for
every card the result names. Saving a proposal is upstream's ``POST /api/v1/decks``: a generated deck is then a deck
like any other, in a folder, in the history and undone like any change. Nothing here knows the web.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional, Set

from src.core.config import config_manager
from src.services.advisor.mechanics import ADVANCED, CLASS_LABELS, CLASSES, FOCUS
from src.services.advisor.requests import _ban_list, directory
from src.services.generator.budgets import labels as effort_labels
from src.services.generator.optimizer import GOALS
from src.services.generator.service import GEN_DEFAULTS
from src.services.history.filters import HistoryFilter

DIVERSITY = {"quality": "Highest estimated quality", "balanced": "Balanced diversity",
             "max": "Maximum strategic diversity", "variants": "Optimised variants of one archetype"}
OWNERSHIP = {"owned": "Only cards I own", "owned_suggest": "Owned decks + missing-card suggestions",
             "any": "Any eligible cards (unowned allowed)"}
STAGES = ["Preparing card pool", "Discovering strategies", "Constructing candidate decks", "Optimizing card selections",
          "Validating decks", "Optional simulation", "Ranking proposals"]
KEYS = ("collections", "ownership", "budget", "history", "mechanics", "main_size", "auto_size", "side_size", "goal",
        "archetype", "mechanic", "count", "diversity", "effort", "time_budget", "simultaneous", "reserve_decks",
        "engine_validation", "seed", "avoid", "gauntlet")


def _cfg(key: str) -> Any:
    found = config_manager.get_value(key, GEN_DEFAULTS.get(key))
    return GEN_DEFAULTS.get(key) if found is None else found


def _service():
    from src.services.advisor.runtime import generator_service

    return generator_service


def choices() -> Dict[str, Any]:
    """What the page offers to choose, with the owner's defaults."""
    history = config_manager.get_value("generator_history", None) or {"region": _cfg("generator_region"),
                                                                      "eligibility": _cfg("generator_eligibility")}
    return {
        "goals": [{"key": key, "label": spec["label"]} for key, spec in GOALS.items()],
        "efforts": [{"key": key, "label": label} for key, label in effort_labels().items() if key != "custom"],
        "diversity": [{"key": key, "label": label} for key, label in DIVERSITY.items()],
        "ownership": [{"key": key, "label": label} for key, label in OWNERSHIP.items()],
        "mechanics": [{"key": key, "label": CLASS_LABELS[key], "can_require": key in ADVANCED} for key in CLASSES],
        "focus": [{"key": key, "label": label} for key, label in FOCUS.items()],
        "stages": list(STAGES),
        "defaults": {"collections": list(_cfg("generator_collections") or []), "ownership": "owned",
                     "main_size": int(_cfg("generator_main_size")), "goal": _cfg("generator_goal"),
                     "effort": _cfg("generator_effort"), "count": int(_cfg("generator_count")),
                     "diversity": _cfg("generator_diversity"), "time_budget": int(_cfg("generator_time_budget")),
                     "engine_validation": bool(_cfg("generator_engine_validation")), "history": history},
        "engine_installed": _engine_installed(),
    }


def _engine_installed() -> bool:
    try:
        from src.services.duel.engine_cards import current_bundle

        return bool(current_bundle())
    except Exception:
        return False


def _prices() -> Dict[str, float]:
    """card id -> lowest known value: every card that may be suggested needs its price, or a budget could not hold it back."""
    from src.services.data_services import valuation_service

    cheapest = valuation_service.cheapest_by_card()
    return {str(cid): value for cid, (value, _day) in (cheapest or {}).items()}


def _deck_file(name: str) -> str:
    """A deck below data/decks (``Folder/Deck.ydk`` or ``Deck.ydk``); anything that could leave it is refused."""
    parts = [part for part in str(name).replace("\\", "/").split("/") if part]
    if not parts or any(part in (".", "..") for part in parts) or str(name).startswith("/") or not parts[-1].lower().endswith(".ydk"):
        raise ValueError(f"Not a deck file: {name}")
    return "/".join(parts)


def settings(request: Dict[str, Any]) -> Dict[str, Any]:
    """The service's settings from a request: unset keys are the owner's defaults."""
    defaults = choices()["defaults"]
    out = {key: request[key] for key in KEYS if request.get(key) is not None}
    for key in ("collections", "main_size", "goal", "effort", "count", "diversity", "time_budget", "engine_validation"):
        out.setdefault(key, defaults[key])
    out.setdefault("mechanics", {"states": {c: "allowed" for c in CLASSES}, "extra_deck": "auto", "extra_max": 15, "focus": []})
    if out.get("reserve_decks"):
        out["reserve_decks"] = [_deck_file(name) for name in out["reserve_decks"]]
    out["history"] = HistoryFilter.from_dict(out.get("history") or defaults["history"]).as_dict()
    banlist, genesys = _ban_list(request.get("banlist"))
    out["banlist"], out["genesys"] = banlist, genesys
    wanted = request.get("ownership") or defaults["ownership"]
    out["ownership"] = "any" if wanted == "any" else "owned"
    out["engine_validation"] = bool(out["engine_validation"]) and _engine_installed()
    out.setdefault("seed", 1)
    return out


def _job_settings(request: Dict[str, Any], op: str, deck: Optional[Dict[str, List[int]]]) -> Dict[str, Any]:
    wanted = settings(request)
    if op == "upgrade":
        wanted.update({"deck": {"main": list((deck or {}).get("main", [])), "extra": list((deck or {}).get("extra", []))},
                       "deck_id": request.get("deck_id") or "deck", "prices": _prices()})
    return wanted


async def start(request: Dict[str, Any], op: str = "generate", deck: Optional[Dict[str, List[int]]] = None) -> Dict[str, Any]:
    """The settings are worked out off the loop (prices, ban list); the job itself is a task of the loop."""
    wanted = await asyncio.to_thread(_job_settings, request, op, deck)
    return _service().start(op, wanted).public()


def _named(result: Dict[str, Any]) -> Set[int]:
    ids: Set[int] = set()
    for deck in result.get("decks") or []:
        ids.update(deck.get("main") or [])
        ids.update(deck.get("extra") or [])
        ids.update(deck.get("side") or [])
        for row in (deck.get("explanation") or {}).get("cards") or []:
            if isinstance(row.get("card_id"), int):
                ids.add(row["card_id"])
        for route in deck.get("static_routes") or []:
            ids.update(c for c in route.get("cards") or [] if isinstance(c, int))
        ids.update(m["card_id"] for m in deck.get("missing") or [] if isinstance(m.get("card_id"), int))
    for side in ("add", "remove"):
        ids.update(row["card_id"] for row in result.get(side) or [] if isinstance(row.get("card_id"), int))
    return ids


def _clean(result: Dict[str, Any]) -> Dict[str, Any]:
    """JSON keys are text; the settings the job used are left out (the page has them, and they hold prices)."""
    out = {key: value for key, value in result.items() if key not in ("settings",)}
    for deck in out.get("decks") or []:
        if isinstance(deck.get("card_relevance"), dict):
            deck["card_relevance"] = {str(k): v for k, v in deck["card_relevance"].items()}
    return out


async def job(job_id: str) -> Optional[Dict[str, Any]]:
    found = _service().own_job(job_id)  # multi-user (fork): another account's job is not found
    if found is None:
        return None
    out = {**found.public(), "result": None, "cards": {}}
    if found.status == "done" and found.result is not None:
        result = _clean(found.result)
        out["result"] = result
        out["cards"] = await asyncio.to_thread(directory, _named(found.result))
    return out


async def cancel(job_id: str) -> bool:
    return await _service().cancel(job_id)


def is_own(job_id: str) -> bool:
    """Whether the current account started this job (multi-user, fork)."""
    return _service().own_job(job_id) is not None


def check(deck: Dict[str, Any], request: Dict[str, Any]) -> Dict[str, Any]:
    """Whether the current inventory still covers a proposal (``short``: card id -> copies missing)."""
    found = _service().revalidate(deck, settings(request))
    found["short"] = {str(k): v for k, v in (found.get("short") or {}).items()}
    return found


def collections() -> List[str]:
    from src.core.persistence import persistence

    return list(persistence.list_collections())




async def opening_hands(deck: Dict[str, Any], goal: Optional[str] = None) -> Dict[str, Any]:
    """A proposal tested with the rules engine: 200 opening hands, then 20 first turns explored (going first, a
    bounded search; "no line found" means not found within the budget). Needs the duel engine."""
    from src.services.advisor import requests as advisor_requests

    main, extra = [int(c) for c in deck.get("main") or []], [int(c) for c in deck.get("extra") or []]
    measured = await advisor_requests.opening_hands(main, extra)
    if not measured["ok"]:
        return {"ok": False, "error": measured["error"]}
    proposal = {"main": main, "extra": extra, "side": [], "goal_key": goal or "balanced"}
    service = _service()
    if await service.advisor.index() is None:  # the roles of the cards (starters, payoffs) come from the advisor's index
        return {"ok": True, "hands": measured["before"], "lines": None,
                "lines_error": "The first turns need the Deck Advisor's index (Settings → Deck tools → Rebuild)"}
    await service._lines(proposal, {"hands": 20, "beam": 3, "depth": 6, "decks": 1}, 1, time.time() + 90)
    engine = proposal.get("engine") or {}
    return {"ok": True, "hands": measured["before"], "lines": engine.get("lines"), "lines_error": engine.get("lines_error")}
