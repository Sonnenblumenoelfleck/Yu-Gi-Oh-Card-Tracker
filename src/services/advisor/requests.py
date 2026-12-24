"""The Deck Advisor for requests from outside the service (``/api/v1/advisor``, assistants).

A request names the cards of a deck, the collection that owned copies are counted in, the ban list and the choices of
the advisor. This module turns that into the service's ``Options`` and ``Filters`` (owned copies, prices, the
historical card pool, the cards set aside for this deck), runs it, and adds a short entry for every card the answer
names, so that a page can show names and pictures without asking again. Nothing here knows the web.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

from src.core.config import config_manager
from src.services.advisor.recommender import CATEGORY_LABELS, CRITERIA, CRITERIA_LABELS, MODES, Options
from src.services.advisor.service import CONFIG_DEFAULTS, OWNERSHIP_CHOICES, Filters, advisor_service
from src.services.history.filters import HistoryFilter

ALL_COLLECTIONS = "*"
BANNED = {0: "Forbidden", 1: "Limited", 2: "Semi-Limited"}


@dataclass
class Ask:
    """One question to the advisor."""

    main: List[int]
    extra: List[int] = field(default_factory=list)
    side: List[int] = field(default_factory=list)
    deck: str = ""  # "group/name" of a saved deck: its set-aside cards; empty: none
    collection: Optional[str] = None  # file to count owned copies in; "*": all; None: owned copies are not known
    storage: Optional[str] = None
    banlist: Optional[str] = None  # a list or a family (upstream's deck_rules.find); None or "": none
    mode: Optional[str] = None
    weights: Optional[Dict[str, float]] = None
    ownership: Optional[str] = None
    max_price: Optional[float] = None
    budget: Optional[float] = None
    include_unknown_price: bool = False
    prefer_owned: bool = False
    prefer_cheap: bool = False
    category: str = ""
    placement: str = "all"
    rarity: str = ""  # only cards with a printing of this rarity (in the editions, if given)
    editions: List[str] = field(default_factory=list)  # set names: only cards printed in one of them
    limit: Optional[int] = None
    seed_archetype: Optional[str] = None
    history: Optional[Dict[str, Any]] = None  # a HistoryFilter as a dict; None: the one in the settings
    dismissed: List[int] = field(default_factory=list)  # set aside for this question only


def choices() -> Dict[str, Any]:
    """What a page can offer to choose, with the owner's defaults."""
    cfg = {key: config_manager.get_value(key, default) for key, default in CONFIG_DEFAULTS.items()}
    return {
        "modes": [{"key": key, "label": spec["label"]} for key, spec in MODES.items()],
        "criteria": [{"key": key, "label": CRITERIA_LABELS[key]} for key in CRITERIA],
        "categories": [{"key": key, "label": label} for key, label in CATEGORY_LABELS.items()],
        "ownership": [{"key": key, "label": label} for key, label in OWNERSHIP_CHOICES.items()],
        "defaults": {"mode": cfg["advisor_mode"] or "balanced", "weights": dict(cfg["advisor_weights"] or {}),
                     "ownership": cfg["advisor_ownership"] or "all", "max_price": cfg["advisor_max_price"],
                     "budget": cfg["advisor_budget"], "limit": int(cfg["advisor_limit"] or 30),
                     "history": config_manager.get_value("advisor_history", None)},
        "enabled": bool(cfg["advisor_enabled"]),
    }


def _canon(cid: int) -> Optional[int]:
    ix = advisor_service._index
    r = ix.idx(cid) if ix is not None else None
    return int(ix.ids[r]) if r is not None else int(cid)


def _ban_list(choice: Optional[str]) -> Tuple[Dict[str, str], bool]:
    """(card id -> status, Genesys) of upstream's list; nothing found: no list."""
    if not choice:
        return {}, False
    from src.services import deck_rules

    found = deck_rules.find(choice, deck_rules.ban_lists.all())
    if found is None:
        return {}, False
    if found.kind == "points":
        return {}, True
    return {str(cid): BANNED[copies] for cid, copies in found.limits.items() if copies in BANNED}, False


def _rule(spec: HistoryFilter):
    """The compiled historical card pool and the cards it allows (None: every card)."""
    if not spec.active:
        return None, None
    from src.services.advisor.runtime import generator_service

    rule = generator_service.history_rule(spec)
    ix = advisor_service._index
    allowed = None
    if ix is not None and not rule.errors:
        allowed, _ = rule.eligible_cards(int(ix.ids[i]) for i in range(ix.n) if ix.is_canonical(i))
    return rule, allowed


def _owned(ask: Ask, spec: HistoryFilter, rule: Any) -> Dict[int, int]:
    if ask.collection is None:
        return {}
    from src.services.advisor.runtime import index_sync

    index_sync.ensure_collections_current()
    names = None if ask.collection == ALL_COLLECTIONS else [ask.collection]
    printing_ok = None
    if rule is not None and spec.eligibility == "strict":
        def printing_ok(p: Any) -> bool:
            c = _canon(p.card_id)
            return c is not None and rule.printing_ok(c, p.set_code, p.language)[0]
    return index_sync.inventory.owned(names, _canon, storage=ask.storage, printing_ok=printing_ok)


def _card(cid: int) -> Any:
    from src.services.ygo_api import ygo_service

    lang = str(config_manager.get_value("language", "en") or "en")
    for wanted in dict.fromkeys((int(cid), _canon(int(cid)))):  # an alternate artwork has an id of its own
        if wanted is None:
            continue
        for language in dict.fromkeys((lang, "en")):
            found = ygo_service.get_card(wanted, language)
            if found is not None:
                return found
    return None


def price_lookup(card: Any) -> Tuple[Optional[float], str, Optional[str]]:
    """(lowest euro value of the card's printings that the pricing mode counts, where from, day); unknown: None."""
    from src.services.data_services import valuation_service

    cheapest = valuation_service.cheapest_by_card()
    if cheapest is not None:
        hit = cheapest.get(int(card.id))
        return (hit[0], "price book", hit[1]) if hit else (None, "", None)
    best = None
    for printing in getattr(card, "card_sets", None) or []:
        try:
            quote = valuation_service.quote_variant(card.id, printing.set_code, printing.set_rarity,
                                                    getattr(printing, "variant_id", None), card)
        except Exception:
            continue
        if quote.has_price and (best is None or quote.price < best.price):
            best = quote
    return (best.price, best.metric or "", best.as_of) if best else (None, "", None)


def _setup(ask: Ask) -> Tuple[Options, Filters, Dict[str, Any]]:
    defaults = choices()["defaults"]
    spec = HistoryFilter.from_dict(ask.history if ask.history is not None else defaults["history"])
    rule, allowed = _rule(spec)
    banlist, genesys = _ban_list(ask.banlist)
    excluded = (advisor_service.exclusions(ask.deck) if ask.deck else set()) | {int(i) for i in ask.dismissed}
    mode = ask.mode if ask.mode in MODES else defaults["mode"]
    weights = {k: float(v) for k, v in (ask.weights if ask.weights is not None else defaults["weights"]).items() if k in CRITERIA}
    options = Options(mode=mode, weights=weights, banlist=banlist, genesys=genesys, excluded=excluded,
                      seed_archetypes=[ask.seed_archetype] if ask.seed_archetype else [], allowed=allowed,
                      allowed_key=spec.key() if allowed is not None else "")
    ownership = ask.ownership if ask.ownership in OWNERSHIP_CHOICES else defaults["ownership"]
    filters = Filters(ownership=ownership if ask.collection is not None else "all", owned=_owned(ask, spec, rule),
                      max_price=ask.max_price if ask.max_price is not None else defaults["max_price"],
                      budget=ask.budget if ask.budget is not None else defaults["budget"],
                      category=ask.category if ask.category in CATEGORY_LABELS else "",
                      placement=ask.placement if ask.placement in ("all", "main", "extra", "side") else "all",
                      rarity=ask.rarity.strip(), editions=[name.strip() for name in ask.editions if name.strip()],
                      include_unknown_price=ask.include_unknown_price, prefer_owned=ask.prefer_owned,
                      prefer_cheap=ask.prefer_cheap, limit=max(1, min(200, int(ask.limit or defaults["limit"]))))
    context = {"history": rule.description if rule is not None else None, "history_errors": list(rule.errors) if rule is not None else [],
               "owned_known": ask.collection is not None, "excluded": sorted(excluded), "genesys": genesys}
    return options, filters, context


def _named(found: Any, out: Set[int]) -> None:
    """Every card a result names: ``{"card": id}`` in a text, and the usual id fields."""
    if isinstance(found, dict):
        for key, value in found.items():
            if key == "card" and isinstance(value, int):
                out.add(value)
            elif key in ("card_id", "add", "remove") and isinstance(value, int):
                out.add(value)
            elif key in ("cards", "deck_cards") and isinstance(value, list):
                out.update(v for v in value if isinstance(v, int))
            else:
                _named(value, out)
    elif isinstance(found, list):
        for value in found:
            _named(value, out)


def directory(ids: Iterable[int]) -> Dict[str, Dict[str, Any]]:
    """id -> name, kind and picture of every card named (unknown ids are left out)."""
    out: Dict[str, Dict[str, Any]] = {}
    for cid in sorted(set(ids)):
        card = _card(cid)
        if card is None:
            continue
        images = getattr(card, "card_images", None) or []
        picture = next((i.id for i in images if i.id == cid), images[0].id if images else cid)
        out[str(cid)] = {"id": int(card.id), "name": card.name, "type": getattr(card, "type", "") or "",
                         "image_id": int(picture), "text": getattr(card, "desc", "") or ""}
    return out



def _price_signature() -> Any:
    """The market's prices and the current account's own decisions (multi-user, fork)."""
    from src.services import value_rule
    from src.services.data_services import valuation_service
    from src.services.personal_prices import personal_prices

    return valuation_service.price_signature(), value_rule.stamp(), personal_prices.revision()


async def status() -> Dict[str, Any]:
    from src.services.advisor.runtime import index_sync

    found = advisor_service.status()
    return {"enabled": bool(found.get("enabled")), "present": bool(found.get("present")), "building": bool(found.get("building")),
            "stale": bool(found.get("stale")), "cards": int(found.get("cards") or 0), "built": found.get("built"),
            "seconds": found.get("seconds"),
            "last_error": found.get("last_error"), "revision": int(getattr(index_sync.inventory, "revision", 0) or 0)}


async def recommend(ask: Ask) -> Dict[str, Any]:
    from src.services.data_services import valuation_service

    options, filters, context = await asyncio.to_thread(_setup, ask)
    try:
        advisor_service.reset_prices(await asyncio.to_thread(_price_signature))
    except Exception:
        pass
    found = await advisor_service.recommend(ask.main, ask.extra, ask.side, options, filters, _card, price_lookup)
    if not found.get("ok"):
        if found.get("error") == "index_missing" and not advisor_service.building:
            asyncio.ensure_future(advisor_service.ensure_index())
        return {"ok": False, "error": found.get("error") or "failed", "context": context, "cards": {}}
    named: Set[int] = set(ask.main) | set(ask.extra) | set(ask.side)
    _named(found.get("recommendations"), named)
    _named(found.get("profile"), named)
    return {**found, "ok": True, "context": context, "cards": await asyncio.to_thread(directory, named)}


async def analyse(ask: Ask) -> Dict[str, Any]:
    options, _filters, context = await asyncio.to_thread(_setup, ask)
    found = await advisor_service.analyse(ask.main, ask.extra, ask.side, options)
    if not found.get("ok"):
        return {"ok": False, "error": found.get("error") or "failed", "context": context, "cards": {}}
    named: Set[int] = set(ask.main) | set(ask.extra) | set(ask.side)
    _named(found, named)
    contributions = {str(cid): share for cid, share in (found.get("contributions") or {}).items()}  # JSON keys are text
    return {**found, "contributions": contributions, "context": context, "cards": await asyncio.to_thread(directory, named)}


async def compare(ask: Ask, after: Mapping[str, List[int]]) -> Dict[str, Any]:
    options, _filters, _context = await asyncio.to_thread(_setup, ask)
    before = {"main": list(ask.main), "extra": list(ask.extra), "side": list(ask.side)}
    changed = {zone: list(after.get(zone, before[zone])) for zone in before}
    found = await advisor_service.compare(before, changed, options)
    named: Set[int] = set(before["main"]) | set(changed["main"])
    _named(found, named)
    return {**found, "cards": await asyncio.to_thread(directory, named)}


def set_aside(deck: str) -> Dict[str, Any]:
    ids = sorted(advisor_service.exclusions(deck))
    return {"deck": deck, "cards": ids, "named": directory(ids)}


def set_aside_change(deck: str, ids: Iterable[int]) -> Dict[str, Any]:
    advisor_service.set_exclusions(deck, ids)
    return set_aside(deck)


async def archetypes(least: int = 5) -> List[str]:
    """Archetypes with at least ``least`` cards: what an empty deck can start from."""
    index = await advisor_service.index()
    if index is None:
        return []
    return sorted(index.arch_names[a] for a in range(len(index.arch_names)) if index.arch_members[a].size >= least)


async def opening_hands(main: List[int], extra: List[int], after: Optional[Mapping[str, List[int]]] = None, hands: int = 200) -> Dict[str, Any]:
    """Opening hands measured with the rules engine (going first, the same seeds for both lists): how often a legal
    play, a usable starter, or nothing but a Set is in the hand. Needs the duel engine; says so otherwise."""
    if not 40 <= len(main) <= 60:
        return {"ok": False, "error": "Measuring opening hands needs a Main Deck of 40 to 60 cards"}
    changed = {"main": list(after.get("main") or []), "extra": list(after.get("extra") or extra)} if after else None
    found = await advisor_service.simulate({"main": list(main), "extra": list(extra)}, changed, hands=hands)
    return {"ok": bool(found.get("ok")), "error": found.get("error"), "hands": found.get("hands"),
            "before": found.get("before"), "after": found.get("after")}
