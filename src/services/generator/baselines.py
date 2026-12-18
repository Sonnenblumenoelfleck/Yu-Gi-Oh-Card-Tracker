"""Baseline deck constructions used to evaluate the generator (tests and documentation).

* ``random_legal``: uniformly random legal deck from the eligible pool (same hard constraints).
* ``archetype_only``: all copies of the strategy's archetype members, filled randomly.
* ``independent_ranking``: cards ranked once by their *independent* Deck Advisor score against
  the strategy core, top copies taken without re-evaluating interactions.

All baselines respect the same hard constraints (availability, Main Deck size) so that the
comparison isolates the construction method. They are evaluated with the same metrics.
"""
from __future__ import annotations

from typing import Dict

import numpy as np

from src.services.advisor.recommender import DEFAULT_WEIGHTS, DeckProfile, Options, Recommender

from .optimizer import Deck, Objective
from .relations import Pool, Relations


def _deck(obj: Objective, x: np.ndarray, xe: np.ndarray) -> Deck:
    f, comp = obj.evaluate(x, xe)
    return Deck(x, xe, np.zeros_like(x), f, comp)


def _fill_random(x: np.ndarray, cap: np.ndarray, main_ok: np.ndarray, n: int, rng) -> np.ndarray:
    while int(x.sum()) < n:
        room = np.flatnonzero(main_ok & (cap - x > 0))
        if room.size == 0:
            break
        x[int(rng.choice(room))] += 1
    return x


def random_legal(pool: Pool, obj: Objective, n: int, seed: int = 1) -> Deck:
    rng = np.random.default_rng(seed)
    x = _fill_random(np.zeros(pool.n, dtype=np.int16), pool.avail, ~pool.is_extra, n, rng)
    return _deck(obj, x, np.zeros(pool.n, dtype=np.int16))


def archetype_only(pool: Pool, obj: Objective, members, n: int, seed: int = 1) -> Deck:
    rng = np.random.default_rng(seed)
    x = np.zeros(pool.n, dtype=np.int16)
    for p in members:
        if not pool.is_extra[p] and int(x.sum()) < n:
            x[p] = min(int(pool.avail[p]), n - int(x.sum()))
    x = _fill_random(x, pool.avail, ~pool.is_extra, n, rng)
    return _deck(obj, x, np.zeros(pool.n, dtype=np.int16))


def independent_ranking(pool: Pool, rel: Relations, obj: Objective, core, n: int) -> Deck:
    rec = Recommender(pool.ix)
    core_ids = [pool.card_id(p) for p in core if not pool.is_extra[p]]
    prof = DeckProfile(pool.ix, core_ids, [])
    scores: Dict[int, float] = {}
    for p in range(pool.n):
        if pool.is_extra[p]:
            continue
        r = rec.score_card(int(pool.idx[p]), prof, dict(DEFAULT_WEIGHTS), 0.5, Options(), exclude_self=True)
        scores[p] = r.score if r else 0.0
    x = np.zeros(pool.n, dtype=np.int16)
    for p in sorted(scores, key=lambda q: -scores[q]):
        if int(x.sum()) >= n:
            break
        x[p] = min(int(pool.avail[p]), 3, n - int(x.sum()))
    return _deck(obj, x, np.zeros(pool.n, dtype=np.int16))


def metrics(pool: Pool, rel: Relations, obj: Objective, d: Deck) -> Dict[str, float]:
    """Construction-independent metrics: linked cards, dead cards, conflicts, starter odds, cohesion."""
    x = d.x
    sel = np.flatnonzero(x > 0)
    if sel.size == 0:
        return {}
    M = rel.M[np.ix_(sel, sel)]
    linked = float((x[sel] * ((M > 0.3).sum(axis=1) >= 2)).sum() / max(1, x.sum()))
    dead = rel.needs_target[sel] & ~rel.T[np.ix_(sel, sel)].any(axis=1)
    return {"linked_share": round(linked, 3), "dead_cards": int((x[sel] * dead).sum()),
            "conflict": round(float(rel.C[np.ix_(sel, sel)].sum()), 3),
            "starter_5": round(float(d.comp.get("cons", 0)), 3), "synergy": round(float(d.comp.get("syn", 0)), 3),
            "objective": round(float(d.score), 3)}
