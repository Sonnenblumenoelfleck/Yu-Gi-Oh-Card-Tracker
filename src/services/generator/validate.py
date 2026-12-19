"""Independent constraint validation of final proposals.

Deliberately separate from the optimiser: it re-checks a finished deck (card ids) against
the request using only the card index, so an optimiser bug cannot produce an accepted deck
that breaks ownership, the historical pool, mechanic rules, the banlist or sizes.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from src.services.advisor import vocab as V
from src.services.advisor.mechanics import CLASS_BITS, MechanicRules

LIMITS = {"Forbidden": 0, "Banned": 0, "Limited": 1, "Semi-Limited": 2}


def validate_deck(ix, deck: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    """Return a list of violations (empty = valid)."""
    problems: List[str] = []
    main, extra, side = list(deck.get("main") or []), list(deck.get("extra") or []), list(deck.get("side") or [])
    rules = MechanicRules.from_dict(req.get("mechanics"))
    if not 40 <= len(main) <= 60 and not deck.get("incomplete"):
        problems.append(f"Main Deck size {len(main)} outside 40-60")
    if len(extra) > 15 or len(side) > 15:
        problems.append("Extra or Side Deck larger than 15")
    if rules.extra_deck == "none" and extra:
        problems.append("Extra Deck must be empty")
    banlist = {} if req.get("genesys") else (req.get("banlist") or {})
    owned = {int(k): int(v) for k, v in (req.get("owned") or {}).items()}
    eligible = set(int(c) for c in req["eligible"]) if req.get("eligible") is not None else None
    forbidden = rules.forbidden_bits()
    canon = {}
    for cid in main + extra + side:
        r = ix.idx(int(cid))
        if r is None:
            problems.append(f"unknown card {cid}")
            continue
        canon[int(cid)] = int(ix.ids[r])
    counts = Counter(canon.get(int(c), int(c)) for c in main + extra + side)
    for cid, n in counts.items():
        r = ix.idx(cid)
        limit = LIMITS.get(banlist.get(str(cid), ""), 3)
        if n > limit:
            problems.append(f"{ix.names[r]}: {n} copies, banlist allows {limit}")
        if req.get("ownership", "owned") == "owned" and n > owned.get(cid, 0) and not deck.get("upgrade"):
            problems.append(f"{ix.names[r]}: {n} copies, {owned.get(cid, 0)} owned")
        if eligible is not None and cid not in eligible:
            problems.append(f"{ix.names[r]}: outside the historical card pool")
        kind = int(ix.kind[r])
        if kind & V.MONSTER and kind & forbidden:
            problems.append(f"{ix.names[r]}: forbidden classification")
    for cid in main:
        r = ix.idx(int(cid))
        if r is not None and int(ix.kind[r]) & V.EXTRA:
            problems.append(f"{ix.names[r]} is an Extra Deck monster in the Main Deck")
    for cid in extra:
        r = ix.idx(int(cid))
        if r is not None and not int(ix.kind[r]) & V.EXTRA:
            problems.append(f"{ix.names[r]} is not an Extra Deck monster")
    for mech in rules.required():
        bit = CLASS_BITS[mech]
        have = sum(1 for c in main + extra if ix.idx(int(c)) is not None and int(ix.kind[ix.idx(int(c))]) & bit)
        if have == 0:
            problems.append(f"required {mech} missing")
    return problems
