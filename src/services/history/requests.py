"""The historical card pool for requests from outside the service (``/api/v1/editions``): what can be chosen, the
editions of a region, and what a pool means (in words, its problems, how many cards it allows). Nothing here knows the web."""

from __future__ import annotations

from typing import Any, Dict, List

from src.services.history.editions import REGION_LABELS
from src.services.history.filters import ERA_LABELS, MODES, HistoryFilter

ELIGIBILITY = {"logical": "Original card availability", "strict": "Strict historical printings"}


def _editions():
    from src.services.history.service import edition_service

    return edition_service


def choices() -> Dict[str, Any]:
    status = _editions().status()
    return {"modes": [{"key": k, "label": v} for k, v in MODES.items()],
            "eras": [{"key": k, "label": v} for k, v in ERA_LABELS.items()],
            "regions": [{"key": k, "label": v} for k, v in REGION_LABELS.items()],
            "eligibility": [{"key": k, "label": v} for k, v in ELIGIBILITY.items()],
            "present": bool(status.get("present")), "building": bool(status.get("building")),
            "last_error": status.get("last_error")}


def search(region: str, query: str = "", limit: int = 50) -> List[Dict[str, Any]]:
    index = _editions().index()
    if index is None:
        return []
    region = region if region in REGION_LABELS else "eu"
    return [{"id": e["id"], "label": e["label"] + (" ≈" if e["confidence"] == "inferred" else ""), "code": e["code"],
             "date": e["date"], "confidence": e["confidence"], "type": e["type"]}
            for e in index.search(query, region, limit=max(0, min(3000, limit)))]


def describe(pool: Dict[str, Any]) -> Dict[str, Any]:
    """The pool in words and its problems; how many cards it allows when the advisor's index is loaded."""
    from src.services.advisor.runtime import generator_service

    spec = HistoryFilter.from_dict(pool)
    rule = generator_service.history_rule(spec)
    out: Dict[str, Any] = {"description": rule.description, "errors": list(rule.errors), "active": spec.active,
                           "eligible_cards": None, "inferred_dates": None}
    from src.services.advisor.service import advisor_service

    index = advisor_service._index
    if spec.active and index is not None and not rule.errors:
        eligible, reasons = rule.eligible_cards(int(index.ids[i]) for i in range(index.n) if index.is_canonical(i))
        out["eligible_cards"], out["inferred_dates"] = len(eligible), int(reasons.get("inferred_date", 0))
    return out
