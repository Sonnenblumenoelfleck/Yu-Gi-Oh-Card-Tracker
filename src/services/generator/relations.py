"""Card pool and pairwise relationship matrices for deck generation.

Built from the global synergy index (the same evidence the Deck Advisor explains), restricted
to the eligible pool so that matrices stay small (n = distinct eligible cards):

* ``W[a, b]`` — how much card ``a`` gains when ``b`` is in the deck: ``a`` searches /
  Special Summons / mills / revives ``b``, ``a`` needs ``b`` on the field or in the GY, ``a``
  names ``b``, ``b`` provides a trigger ``a`` waits for, shared archetype (weak). Strength is
  the action weight times predicate specificity, exactly like the advisor's evidence.
* ``T[a, b]`` — ``b`` is a valid target of one of ``a``'s access effects (search, recruit,
  Fusion/Ritual Summon, place). Cards whose access effects find no target are dead cards.
* ``C[a, b]`` — conflict: ``a``'s Special Summon / activation lock excludes ``b`` (or a
  floodgate against ``b``'s Graveyard use), scaled by the lock's duration.
* material rows — Extra Deck requirements as boolean masks over the pool.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from src.services.advisor import vocab as V
from src.services.advisor.index import AdvisorIndex
from src.services.advisor.recommender import ACTION_STRENGTH, INTERACTION_CODES, MAIN_DECK_CODES, REMOVAL_CODES, \
    card_roles

ROLES = ["starter", "extender", "searcher", "deck_access", "boss", "interruption", "removal", "protection",
         "graveyard", "draw", "hand_trap", "tribute", "field", "burn", "tuner", "normal", "atk_mod"]
ACCESS = {V.A_SEARCH, V.A_RECRUIT, V.A_PLACE, V.A_FUSION, V.A_RITUAL, V.A_SYNCHRO, V.A_XYZ, V.A_LINK}
# requirements that make a card dead when the deck has nothing matching (only for specific predicates)
REQUIRES = {V.A_DISCARD, V.A_BANISH_OWN, V.A_TRIBUTE, V.A_REVEAL, V.E_CONTROL, V.A_COST_BANISH_GY, V.E_IN_GY}
TEMPORAL_FACTOR = {V.T_TURN: 0.6, V.T_WHILE: 1.0, V.T_PERMANENT: 1.0, V.T_UNKNOWN: 0.5}


@dataclass
class Pool:
    ix: AdvisorIndex
    idx: np.ndarray                  # advisor index rows (canonical), length n
    avail: np.ndarray                # copies usable (owned & eligible, banlist-limited) — or limit when missing allowed
    owned: np.ndarray                # copies owned (eligible)
    limit: np.ndarray                # banlist limit (0..3)
    price: np.ndarray                # known price (nan = unknown)
    missing_ok: bool = False
    pos: Dict[int, int] = field(default_factory=dict)   # advisor row -> pool position

    @property
    def n(self) -> int:
        return int(self.idx.size)

    @property
    def kind(self) -> np.ndarray:
        return self.ix.kind[self.idx]

    @property
    def is_extra(self) -> np.ndarray:
        return self.ix.is_extra[self.idx]

    def card_id(self, p: int) -> int:
        return int(self.ix.ids[self.idx[p]])


@dataclass
class Relations:
    W: np.ndarray
    M: np.ndarray                    # W + W.T (symmetric relevance)
    T: np.ndarray                    # access targets (bool)
    needs_target: np.ndarray         # card has specific access effects (bool)
    C: np.ndarray                    # conflicts
    R: np.ndarray                    # roles (n x len(ROLES)) float
    mat_rows: List[Tuple[int, int, np.ndarray]]   # (extra pool pos, min count, mask over pool)
    degree: np.ndarray               # summed relevance to the whole pool (for strategy discovery)
    arch_members: Dict[int, np.ndarray]
    Ts: Optional[np.ndarray] = None  # specific links only: named / archetype access or requirement, mentions


def build_pool(ix: AdvisorIndex, owned: Dict[int, int], eligible: Optional[set], banlist: Dict[str, str],
               allowed_mask_fn, missing_ok: bool = False, prices: Optional[Dict[int, float]] = None,
               genesys: bool = False) -> Pool:
    """``owned``: card id -> eligible physical copies. ``eligible``: card ids allowed by the history
    filter (None = all). Cards with 0 owned copies are included only when ``missing_ok``."""
    rows: Dict[int, int] = {}
    owned_by_row: Dict[int, int] = {}
    for cid, q in owned.items():
        r = ix.idx(cid)
        if r is None or q <= 0:
            continue
        owned_by_row[r] = owned_by_row.get(r, 0) + int(q)
    candidates = set(owned_by_row)
    if missing_ok:
        cand = np.arange(ix.n)
        cand = cand[ix.canonical == cand]
        candidates.update(int(c) for c in cand.tolist())
    sel = []
    for r in sorted(candidates):
        if ix.kind[r] & V.TOKEN or not ix.is_canonical(r):
            continue
        cid = int(ix.ids[r])
        if eligible is not None and cid not in eligible:
            continue
        sel.append(r)
    idx = np.asarray(sel, dtype=np.int64)
    if idx.size:
        idx = idx[allowed_mask_fn(ix.kind[idx])]
    limit = np.zeros(idx.size, dtype=np.int16)
    for p, r in enumerate(idx.tolist()):
        status = "" if genesys else banlist.get(str(int(ix.ids[r])), "")
        limit[p] = {"Forbidden": 0, "Banned": 0, "Limited": 1, "Semi-Limited": 2}.get(status, 3)
    own = np.asarray([owned_by_row.get(r, 0) for r in idx.tolist()], dtype=np.int16)
    avail = np.minimum(limit, own) if not missing_ok else limit.copy()
    keep = avail > 0
    idx, limit, own, avail = idx[keep], limit[keep], own[keep], avail[keep]
    price = np.full(idx.size, np.nan, dtype=np.float32)
    if prices:
        for p, r in enumerate(idx.tolist()):
            v = prices.get(int(ix.ids[r]))
            if v is not None:
                price[p] = float(v)
    pool = Pool(ix, idx, avail.astype(np.int16), np.minimum(own, limit).astype(np.int16), limit, price, missing_ok)
    pool.pos = {int(r): p for p, r in enumerate(idx.tolist())}
    return pool


POOL_CAP = 3000      # dense n x n matrices: 3,000 cards ~ 110 MB; 8,000 would need ~1 GB


def reduce_pool_connectivity(pool: Pool, cap: int = POOL_CAP, keep_archetype: Optional[str] = None,
                keep_kind_bits: int = 0, keep_ids: Optional[set] = None) -> Tuple[Pool, int]:
    """Previous selection (kept for benchmarks): the ``cap`` most connected cards.

    Relevance (cheap, sparse): the size of the card's largest archetype inside the pool, card
    mentions between pool cards in either direction, and owned copies. Members of the selected
    archetype and monsters of required mechanics (plus Tuners for Synchro) are kept first.
    Returns the reduced pool and the number of cards dropped (0 = unchanged)."""
    n = pool.n
    if n <= cap:
        return pool, 0
    ix = pool.ix
    rows = pool.idx.tolist()
    in_pool = set(rows)
    arch_size: Dict[int, int] = {}
    for r in rows:
        for a in ix.card_arch[r]:
            arch_size[a] = arch_size.get(a, 0) + 1
    score = np.zeros(n, dtype=np.float32)
    for p, r in enumerate(rows):
        best = max((arch_size[a] for a in ix.card_arch[r]), default=0)
        score[p] += min(best, 15) / 15.0 * 2.0
        cid = int(ix.ids[r])
        links = sum(1 for src in ix.mentioned_by.get(cid, ()) if src in in_pool)
        score[p] += min(links, 6) / 6.0 * 1.5
    # outgoing mentions (cards naming pool cards)
    for cid, srcs in ix.mentioned_by.items():
        t = ix.idx(cid)
        if t is None or t not in in_pool:
            continue
        for src in srcs:
            q = pool.pos.get(int(src))
            if q is not None:
                score[q] += 0.25
    score += pool.avail.astype(np.float32) / 3.0 * 0.5
    must = np.zeros(n, dtype=bool)
    if keep_archetype and keep_archetype in ix.arch_index:
        members = set(ix.arch_members[ix.arch_index[keep_archetype]].tolist())
        must |= np.fromiter((r in members for r in rows), dtype=bool, count=n)
    if keep_kind_bits:
        must |= (pool.kind & keep_kind_bits) != 0
    if keep_ids:
        must |= np.fromiter((int(ix.ids[r]) in keep_ids for r in rows), dtype=bool, count=n)
    score[must] += 100.0
    keep = np.sort(np.argsort(-score, kind="stable")[:cap])
    sub = Pool(ix, pool.idx[keep], pool.avail[keep], pool.owned[keep], pool.limit[keep], pool.price[keep],
               pool.missing_ok)
    sub.pos = {int(r): p for p, r in enumerate(sub.idx.tolist())}
    return sub, n - int(keep.size)


def _engine_neighbourhoods(pool: Pool) -> Dict[int, set]:
    """Archetype engines in the pool (3+ different cards) and their neighbourhoods: members, cards
    the members name, cards that name members, and Extra Deck monsters of the archetype."""
    ix = pool.ix
    rows = pool.idx.tolist()
    members: Dict[int, List[int]] = {}
    for p, r in enumerate(rows):
        for a in ix.card_arch[r]:
            members.setdefault(a, []).append(p)
    out: Dict[int, set] = {}
    for a, ps in members.items():
        if len(ps) < 3 or ix.arch_members[a].size > 400:
            continue
        nb = set(ps)
        for p in ps:
            r = rows[p]
            for target, _src in ix.mentions.get(r, ()):
                t = ix.idx(target)
                q = pool.pos.get(t) if t is not None else None
                if q is not None:
                    nb.add(q)
            for src in ix.mentioned_by.get(int(ix.ids[r]), ()):
                q = pool.pos.get(int(src))
                if q is not None:
                    nb.add(q)
        out[a] = nb
    return out


def reduce_pool(pool: Pool, cap: int = POOL_CAP, keep_archetype: Optional[str] = None,
                keep_kind_bits: int = 0, keep_ids: Optional[set] = None) -> Tuple[Pool, int]:
    """Bound the dense optimisation to ``cap`` cards with staged, strategy-specific retrieval.

    1. protected: the selected archetype's neighbourhood, monsters of required mechanics (and
       Tuners for Synchro), explicitly kept cards;
    2. complete engine neighbourhoods (members, named dependencies in both directions, the
       archetype's Extra Deck monsters), engines ranked by size and owned copies - a niche engine
       enters whole or not at all, so its combo pieces are never cut apart;
    3. the remaining slots by connectivity (archetype mass, card references, owned copies).
    Returns the reduced pool and the number of cards dropped (0 = unchanged)."""
    n = pool.n
    if n <= cap:
        return pool, 0
    ix = pool.ix
    rows = pool.idx.tolist()
    chosen: set = set()
    hoods = _engine_neighbourhoods(pool)
    must = set()
    if keep_archetype and keep_archetype in ix.arch_index:
        ai = ix.arch_index[keep_archetype]
        must |= hoods.get(ai, set()) or {p for p, r in enumerate(rows) if ai in ix.card_arch[r]}
    if keep_kind_bits:
        must |= set(np.flatnonzero((pool.kind & keep_kind_bits) != 0).tolist())
    if keep_ids:
        must |= {p for p, r in enumerate(rows) if int(ix.ids[r]) in keep_ids}
    chosen |= set(sorted(must)[:cap])
    # engines: whole neighbourhoods, largest / best owned first
    ranked = sorted(hoods.items(), key=lambda kv: -(sum(int(pool.avail[p]) for p in kv[1]) + 2 * min(len(kv[1]), 15)))
    for _a, nb in ranked:
        if len(chosen | nb) > cap:
            continue
        chosen |= nb
        if len(chosen) >= cap * 0.85:
            break
    # remaining slots: connectivity (as before)
    if len(chosen) < cap:
        rest, _ = reduce_pool_connectivity(pool, cap)
        for r in rest.idx.tolist():
            if len(chosen) >= cap:
                break
            chosen.add(pool.pos[int(r)])
    keep = np.asarray(sorted(chosen)[:cap], dtype=np.int64)
    sub = Pool(ix, pool.idx[keep], pool.avail[keep], pool.owned[keep], pool.limit[keep], pool.price[keep],
               pool.missing_ok)
    sub.pos = {int(r): p for p, r in enumerate(sub.idx.tolist())}
    return sub, n - int(keep.size)


def build_relations(pool: Pool) -> Relations:
    ix = pool.ix
    n = pool.n
    W = np.zeros((n, n), dtype=np.float32)
    T = np.zeros((n, n), dtype=bool)
    Ts = np.zeros((n, n), dtype=bool)
    C = np.zeros((n, n), dtype=np.float32)
    needs = np.zeros(n, dtype=bool)
    R = np.zeros((n, len(ROLES)), dtype=np.float32)
    idx = pool.idx
    is_extra = pool.is_extra
    pred_cache: Dict[int, np.ndarray] = {}

    def match(pid: int) -> np.ndarray:
        m = pred_cache.get(pid)
        if m is None:
            m = ix.match_idx(ix.preds[pid], idx)
            pred_cache[pid] = m
        return m

    for a, r in enumerate(idx.tolist()):
        rows = ix.card_actions[r].tolist()
        codes = set()
        for row in rows:
            code = int(ix.a_code[row])
            codes.add(code)
            if code not in ACTION_STRENGTH or ix.a_opp[row]:
                continue
            pid = int(ix.a_pred[row])
            p = ix.preds[pid]
            if p[0] == "self":
                continue
            spec = ix.specificity(pid)
            named = p[0] == "p" and bool(p[1])
            if spec < 0.15 and not named:
                continue
            hits = match(pid).copy()
            hits[a] = False
            if code in MAIN_DECK_CODES:
                hits &= ~is_extra
            specific = named or (p[0] == "p" and bool(p[2]))     # names or archetypes
            # a requirement on a narrow group (names, an archetype, or e.g. "a Winged Beast monster",
            # specificity >= 0.3) makes the card dead in a deck without such cards
            gating = code in ACCESS and (spec >= 0.3 or named) or (code in REQUIRES and (specific or spec >= 0.3))
            if not hits.any():
                if gating:
                    needs[a] = True
                continue
            s = ACTION_STRENGTH[code] * max(spec, 0.5 if named else spec)
            W[a, hits] += s
            W[hits, a] += 0.5 * s            # being searchable / summonable by a is valuable too
            if gating:
                needs[a] = True
                T[a, hits] = True
                if specific:
                    Ts[a, hits] = True
        # explicit mentions
        for target, _src in ix.mentions.get(r, ()):
            t = ix.idx(target)
            b = pool.pos.get(t) if t is not None else None
            if b is not None and b != a:
                W[a, b] += 0.8
                W[b, a] += 0.4
                Ts[a, b] = True
        # roles
        roles = card_roles(ix, r, codes)
        k = int(ix.kind[r])
        if V.R_BURN in codes:
            roles.add("burn")
        if k & V.TUNER:
            roles.add("tuner")
        if k & V.NORMAL and k & V.MONSTER:
            roles.add("normal")
        if V.R_ATK_MOD in codes:
            roles.add("atk_mod")
        for i, role in enumerate(ROLES):
            if role in roles:
                R[a, i] = 1.0
        # restrictions: a locks out b
        for rr in ix.card_restrictions[r].tolist():
            scope, pid, temporal = int(ix.r_scope[rr]), int(ix.r_pred[rr]), int(ix.r_temporal[rr])
            if scope not in (V.S_SS_EXTRA, V.S_SS_ALL, V.S_ACTIVATE):
                continue
            allowed = match(pid)
            if scope == V.S_SS_EXTRA:
                victims = is_extra & ~allowed
            elif scope == V.S_SS_ALL:
                victims = (is_extra | ((ix.flags[idx] & (V.F_SELF_SS_HAND | V.F_SELF_SS_GY | V.F_CANNOT_NS)) != 0)) \
                    & ~allowed
            else:
                victims = ~allowed & (np.asarray([ix.card_actions[x].size > 0 for x in idx.tolist()]))
            victims[a] = False
            C[a, victims] += 0.6 * TEMPORAL_FACTOR.get(temporal, 0.5)
        if V.R_GY_HATE in codes:
            gy = R[:, ROLES.index("graveyard")] > 0
            C[a, gy] += 0.5
    # self-trigger feeders: b mills/dumps/discards a and a has a trigger for it
    trig = np.asarray([bool({int(c) for c in ix.a_code[ix.card_actions[r]]} & {
        V.E_SENT_GY, V.E_DISCARDED, V.E_GY_EFFECT}) for r in idx.tolist()]) if n else np.zeros(0, dtype=bool)
    if n:
        W[:, trig] *= 1.3
    # archetype cohesion (weak)
    arch_members: Dict[int, np.ndarray] = {}
    for a, r in enumerate(idx.tolist()):
        for ai in ix.card_arch[r]:
            arch_members.setdefault(ai, []).append(a)
    for ai, members in list(arch_members.items()):
        arr = np.asarray(members, dtype=np.int64)
        arch_members[ai] = arr
        size = max(2, ix.arch_members[ai].size)
        if arr.size >= 2 and size <= 400:
            w = 0.12 / (1.0 + math.log(size) / 4)
            W[np.ix_(arr, arr)] += w
    np.fill_diagonal(W, 0.0)
    np.fill_diagonal(C, 0.0)
    # Extra Deck material rows
    mat_rows: List[Tuple[int, int, np.ndarray]] = []
    main_mon = ((pool.kind & V.MONSTER) != 0) & ~is_extra
    for e in np.flatnonzero(is_extra).tolist():
        r = int(idx[e])
        for mr in ix.card_materials[r].tolist():
            pid = int(ix.m_pred[mr])
            mask = match(pid) & (main_mon | (is_extra if ix.kind[r] & V.LINK else False))
            mat_rows.append((e, max(1, int(ix.m_min[mr])), mask))
            hits = mask & main_mon
            if hits.any():
                spec = max(0.2, ix.specificity(pid))
                W[e, hits] += 0.35 * spec
                W[hits, e] += 0.25 * spec
    M = W + W.T
    degree = M.sum(axis=1)
    return Relations(W, M, T, needs, C, R, mat_rows, degree, arch_members, Ts)


def interaction_codes() -> set:
    return set(INTERACTION_CODES) | set(REMOVAL_CODES)


def roles_of(rel: Relations, p: int) -> List[str]:
    return [ROLES[i] for i in np.flatnonzero(rel.R[p] > 0).tolist()]


def pool_positions(pool: Pool, card_ids: Sequence[int]) -> List[int]:
    out = []
    for cid in card_ids:
        r = pool.ix.idx(cid)
        p = pool.pos.get(r) if r is not None else None
        if p is not None:
            out.append(p)
    return out
