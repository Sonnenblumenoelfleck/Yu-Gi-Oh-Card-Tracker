"""Mapping between OpenYuGi card identities and duel-engine card codes.

OpenYuGi identifies cards by YGOPRODeck IDs (= printed passwords), alternative
artwork IDs, alternative/beta passwords and Konami database IDs. The duel engine
identifies executable cards by password; alternate artworks are separate engine
rows carrying an ``alias`` to the base card.

Resolution order (first hit wins, every result is labelled):

1. ``exact``   – the ID itself is an engine card (keeps the chosen artwork)
2. ``artwork`` – another artwork/password of the same OpenYuGi card is an engine card
3. ``name``    – the card's English name matches exactly one engine card
4. ``missing`` – no engine card; the card is reported, never substituted silently
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional

from .engine_cards import EngineCardIndex


@dataclass
class Resolution:
    card_id: int
    engine_code: Optional[int]
    method: str
    name: str = ""
    playable: bool = False
    note: str = ""

    def to_dict(self) -> Dict:
        return {"card_id": self.card_id, "engine_code": self.engine_code, "method": self.method, "name": self.name,
                "playable": self.playable, "note": self.note}


def parse_card_id(raw) -> Optional[int]:
    """Accept ints and strings with leading zeros ('0089631139'); reject anything else."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    if isinstance(raw, str):
        s = raw.strip()
        if s.isdigit():
            v = int(s)
            return v if v > 0 else None
    return None


@dataclass
class IdentityResolver:
    index: EngineCardIndex
    api_lookup: Optional[Callable[[int], object]] = None
    _cache: Dict[int, Resolution] = field(default_factory=dict)

    def resolve(self, raw_id) -> Resolution:
        card_id = parse_card_id(raw_id)
        if card_id is None:
            return Resolution(card_id=-1, engine_code=None, method="missing", note=f"invalid card id {raw_id!r}")
        if card_id in self._cache:
            return self._cache[card_id]
        res = self._resolve(card_id)
        self._cache[card_id] = res
        return res

    def _done(self, card_id: int, code: int, method: str, note: str = "") -> Resolution:
        c = self.index.get(code)
        return Resolution(card_id, code, method, c.name if c else "", self.index.playable(code), note)

    def _resolve(self, card_id: int) -> Resolution:
        if self.index.get(card_id):
            return self._done(card_id, card_id, "exact")
        api = None
        if self.api_lookup:
            try:
                api = self.api_lookup(card_id)
            except Exception:
                api = None
        if api is not None:
            candidates: List[int] = [getattr(api, "id", 0)]
            candidates += [img.id for img in (getattr(api, "card_images", None) or []) if getattr(img, "id", None)]
            candidates += list(getattr(api, "alt_ids", None) or [])
            for cand in candidates:
                if cand and cand > 0 and self.index.get(cand):
                    return self._done(card_id, cand, "artwork", f"via OpenYuGi card {api.id}")
            for name in (getattr(api, "name_en", None), getattr(api, "name", None)):
                if not name:
                    continue
                hits = self.index.by_name.get(name.casefold(), [])
                bases = {self.index.get(h).base_code for h in hits}
                if len(bases) == 1:
                    return self._done(card_id, min(hits), "name", f"matched English name '{name}'")
                if len(bases) > 1:
                    return Resolution(card_id, None, "missing", name, False, "ambiguous name in duel database")
            return Resolution(card_id, None, "missing", getattr(api, "name", ""), False,
                              "card not in the duel database (new, unreleased or not scripted yet)")
        return Resolution(card_id, None, "missing", "", False, "unknown card id")

    def resolve_many(self, ids: Iterable) -> List[Resolution]:
        return [self.resolve(i) for i in ids]
