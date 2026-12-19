"""Constrained deck construction and optimisation.

Approach (chosen after comparing against simpler baselines, see ``docs/DeckGenerator.md``):
a *hybrid* of seeded greedy construction and bounded local search.

1. **Seed**: the core of a discovered strategy (its most central cards).
2. **Greedy construction**: one copy at a time; for every eligible card the marginal value
   of adding it is computed *vectorised* against the current deck (pairwise synergy with
   diminishing returns, role coverage, starter consistency, conflicts, dead cards). The
   best few are then scored exactly and the best is added. Card utility therefore depends
   on the other selected cards; the deck is never "the top-40 independent scores".
3. **Extra Deck**: chosen against the Main Deck's actual materials (Synchro levels are
   checked for reachability), then the Main Deck is re-optimised with the Extra Deck fixed.
4. **Local search**: swap moves (remove the weakest copy, add the best candidate), with a
   seeded random component in deep mode; stops at the time budget or on cancellation.

Hard constraints (never violated by any move): available copies (ownership, eligible
printings, reservations, inventory allocated to other decks), banlist limits (Main+Extra+Side
combined), classification rules, Main/Extra/Side sizes. Required mechanics are enforced by
seeding their enablers and by a large penalty; unmet requirements are reported, never hidden.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from math import comb
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from src.services.advisor import vocab as V
from src.services.advisor.mechanics import CLASS_BITS, MechanicRules

from .relations import ROLES, Pool, Relations

RI = {r: i for i, r in enumerate(ROLES)}

GOALS: Dict[str, Dict[str, Any]] = {
    "balanced": {"label": "Balanced"},
    "synergy": {"label": "Maximum synergy", "w": {"syn": 1.6, "coh": 0.8}},
    "consistency": {"label": "Maximum consistency", "w": {"cons": 1.5}, "t": {"starter": 12, "searcher": 9}},
    "combo": {"label": "Combo-focused", "w": {"syn": 1.3}, "t": {"extender": 7, "starter": 10, "interruption": 3}},
    "control": {"label": "Control-focused", "t": {"interruption": 12, "removal": 7, "protection": 2}},
    "aggressive": {"label": "Aggressive", "t": {"boss": 6, "atk_mod": 4, "removal": 5, "interruption": 3}},
    "burn": {"label": "Burn", "t": {"burn": 12}},
    "defensive": {"label": "Defensive", "t": {"interruption": 10, "protection": 4}},
    "competitive": {"label": "Competitive-oriented", "w": {"cons": 1.3}, "t": {"interruption": 9, "starter": 10}},
    "casual": {"label": "Casual", "w": {"syn": 1.2, "roles": 0.4}},
    "nostalgia": {"label": "Nostalgia", "w": {"age": 0.8}},
    "utilization": {"label": "Maximum collection utilization", "w": {"util": 0.8}},
    "budget": {"label": "Budget-oriented", "w": {"cost": 1.0}},
    "archetype": {"label": "Selected archetype", "w": {"coh": 1.0, "strat": 2.2}},
    "mixed": {"label": "Mixed archetype"},
    "mechanic": {"label": "Selected summoning mechanic"},
}
BASE_W = {"syn": 1.0, "roles": 0.6, "cons": 0.6, "coh": 0.4, "dead": 1.2, "conf": 1.0, "extra": 0.6, "req": 2.5,
          "util": 0.0, "cost": 0.0, "age": 0.0, "focus": 0.5, "strat": 1.4, "engine": 0.9, "alt": 0.3,
          "ns": 0.8, "filler": 1.0}
# Relevance of a card to the strategy being built (see Objective.set_strategy).
MEMBER, SUPPORT, GENERIC, NEUTRAL, FOREIGN = 4, 3, 2, 1, 0
RELEVANCE_LABELS = {MEMBER: "core", SUPPORT: "support", GENERIC: "generic interaction", NEUTRAL: "filler",
                    FOREIGN: "other engine"}
BASE_T = {"starter": 8, "searcher": 6, "extender": 4, "boss": 3, "interruption": 6, "removal": 4, "protection": 1,
          "draw": 2}
EFFORT = {"fast": {"local_s": 0.0, "iters": 30, "seeds": 2.0, "anneal": False},
          "balanced": {"local_s": 0.5, "iters": 400, "seeds": 3.0, "anneal": False},
          "deep": {"local_s": 2.5, "iters": 4000, "seeds": 4.0, "anneal": True},
          "expert": {"local_s": 6.0, "iters": 12000, "seeds": 5.0, "anneal": True}}
EFFORT["advanced"] = EFFORT["deep"]
COPY_DECAY = {"starter": 0.95, "searcher": 0.95, "extender": 0.9, "deck_access": 0.9, "draw": 0.85,
              "boss": 0.5, "field": 0.35, "tribute": 0.55}


class Cancelled(Exception):
    pass


def sat(x):
    return 1.0 - np.exp(-np.maximum(x, 0.0))


def p_at_least_one(n: int, k: int, hand: int = 5) -> float:
    if n <= 0 or k <= 0:
        return 0.0
    hand = min(hand, n)
    return 1.0 - comb(n - k, hand) / comb(n, hand) if n - k >= hand else 1.0


@dataclass
class Params:
    main_size: int = 40
    auto_size: bool = False
    rules: MechanicRules = field(default_factory=MechanicRules)
    goal: str = "balanced"
    weights: Dict[str, float] = field(default_factory=dict)       # user multipliers on objective terms
    side_size: int = 0
    effort: str = "balanced"
    time_budget: float = 20.0
    seed: int = 1
    release_year: Optional[np.ndarray] = None                      # per pool position (nostalgia)
    avoid: Optional[np.ndarray] = None                             # pool positions to avoid (engine feedback)

    def objective_weights(self) -> Dict[str, float]:
        w = dict(BASE_W)
        w.update(GOALS.get(self.goal, {}).get("w", {}))
        for k, v in self.weights.items():
            if k in w:
                w[k] = w[k] * float(v)
        return w

    def role_targets(self) -> Dict[str, float]:
        t = dict(BASE_T)
        t.update(GOALS.get(self.goal, {}).get("t", {}))
        if "tribute" in self.rules.focus:
            t["tribute"] = 5
        if "special" in self.rules.focus:
            t["extender"] = max(t.get("extender", 0), 8)
        scale = self.main_size / 40.0
        return {k: v * scale for k, v in t.items()}


class Objective:
    """Exact deck evaluation + vectorised marginal gains."""

    def __init__(self, pool: Pool, rel: Relations, params: Params):
        self.pool, self.rel, self.p = pool, rel, params
        self.w = params.objective_weights()
        self.t = params.role_targets()
        self.n = pool.n
        self.is_extra = pool.is_extra
        kind = pool.kind
        self.kind = kind
        self.level = pool.ix.level[pool.idx].astype(np.int16)
        self.starter = rel.R[:, RI["starter"]] > 0
        decay = np.full(self.n, 0.6, dtype=np.float32)       # value of each further copy (geometric)
        for role in ("starter", "searcher", "extender", "deck_access", "draw"):
            m = rel.R[:, RI[role]] > 0
            decay[m] = np.maximum(decay[m], COPY_DECAY[role])
        for role in ("boss", "field", "tribute"):
            m = rel.R[:, RI[role]] > 0
            decay[m] = np.minimum(decay[m], COPY_DECAY[role])
        self.decay = decay
        mats = rel.mat_rows
        self.mat_e = np.asarray([m[0] for m in mats], dtype=np.int64)
        self.mat_need = np.asarray([m[1] for m in mats], dtype=np.float32)
        self.mat_mask = np.asarray([m[2] for m in mats], dtype=np.float32) if mats else np.zeros((0, self.n), np.float32)
        self.tuner = (kind & V.TUNER) != 0
        self.monster = (kind & V.MONSTER) != 0
        focus = params.rules.focus
        bonus = np.zeros(self.n, dtype=np.float32)
        if "normal_summon" in focus:
            bonus += np.where(self.monster & ~self.is_extra & (self.level <= 4) & (self.level > 0), 0.3, 0.0)
            bonus -= np.where((pool.ix.flags[pool.idx] & V.F_CANNOT_NS) != 0, 0.5, 0.0)
        if "tribute" in focus:
            bonus += np.where(rel.R[:, RI["tribute"]] > 0, 0.5, 0.0)
        if "special" in focus:
            bonus += np.where(rel.R[:, RI["extender"]] > 0, 0.3, 0.0)
        for mech in ("ritual", "fusion", "synchro", "xyz", "pendulum", "link"):
            if mech in focus:
                bonus += np.where((kind & CLASS_BITS[mech]) != 0, 0.5, 0.0)
                bonus += np.where(rel.M[:, (kind & CLASS_BITS[mech]) != 0].sum(axis=1) > 0.5, 0.2, 0.0)
        self.focus_bonus = bonus
        age = np.zeros(self.n, dtype=np.float32)
        if params.release_year is not None:
            yrs = params.release_year.astype(np.float32)
            age = np.where(yrs > 0, np.clip((2026 - yrs) / 24.0, 0, 1), 0)
        self.age = age
        owned_frac = np.where(pool.limit > 0, pool.owned / np.maximum(1, pool.limit), 0).astype(np.float32)
        self.owned_frac = owned_frac
        self.strat = np.zeros(self.n, dtype=np.float32)
        roles_generic = (rel.R[:, RI["interruption"]] + rel.R[:, RI["removal"]] + rel.R[:, RI["hand_trap"]]
                         + rel.R[:, RI["draw"]]) > 0
        ix = pool.ix
        locked = np.zeros(self.n, dtype=bool)
        for p, r in enumerate(pool.idx.tolist()):
            for row in ix.card_actions[int(r)].tolist():
                pr = ix.preds[int(ix.a_pred[row])]
                if pr[0] == "p" and (pr[1] or pr[2]) and not ix.a_opp[row]:   # refers to a specific engine
                    locked[p] = True
                    break
        # Generic interaction works in any deck: interaction roles, not locked to an engine, and
        # either no archetype or an archetype that is itself a family of staples (e.g. Trap Holes),
        # not one interaction card of a real engine (e.g. a Blackwing quick effect).
        arch_cards: Dict[int, List[int]] = {}
        for p, r in enumerate(pool.idx.tolist()):
            for a in ix.card_arch[int(r)]:
                arch_cards.setdefault(a, []).append(p)
        staple_family = {a for a, ps in arch_cards.items()
                         if len(ps) >= 2 and np.mean([bool(roles_generic[q] and not locked[q]) for q in ps]) >= 0.7}
        arch_ok = np.asarray([not ix.card_arch[int(r)] or bool(set(ix.card_arch[int(r)]) & staple_family)
                              for r in pool.idx.tolist()], dtype=bool)
        self.generic = roles_generic & ~locked & arch_ok
        self.arch_cards = arch_cards
        self.locked = locked
        self.has_arch = np.asarray([bool(ix.card_arch[int(r)]) for r in pool.idx.tolist()], dtype=bool)
        # material edges: main monster a can be material for Extra Deck monster e
        self.mat_of = np.zeros((self.n, self.n), dtype=bool) if self.n <= 4000 else None
        # narrow material requirements only (e.g. "a Blackwing Tuner"), for strategy membership;
        # "1+ non-Tuner monsters" matches almost everything and says nothing about strategy
        self.mat_specific = np.zeros((self.n, self.n), dtype=bool) if self.n <= 4000 else None
        n_main_mon = max(1, int((self.monster & ~self.is_extra).sum()))
        if self.mat_of is not None:
            for e, _need, mask in rel.mat_rows:
                m = np.asarray(mask) > 0
                self.mat_of[:, e] |= m
                if m.sum() <= 0.3 * n_main_mon:
                    self.mat_specific[:, e] |= m
        self.payoff = (rel.R[:, RI["boss"]] > 0) | self.is_extra
        # Normal-Summon-dependent starters: monster starters that cannot bring themselves out
        self.ns_starter = self.starter & self.monster & ~self.is_extra & (rel.R[:, RI["extender"]] <= 0) & \
            ((pool.ix.flags[pool.idx] & V.F_CANNOT_NS) == 0)
        self.relevance = np.full(self.n, NEUTRAL, dtype=np.int8)
        self.allowed = np.ones(self.n, dtype=bool)
        self.filler = np.zeros(self.n, dtype=bool)
        self.syn_factor = np.ones(self.n, dtype=np.float32)
        self.role_factor = np.ones(self.n, dtype=np.float32)
        self.starter_eff = self.starter

    def set_strategy(self, members, mixed_archs=None, kind: str = "archetype") -> None:
        """Classify every card for this strategy and derive its adherence.

        core (the strategy's members) > support (relates to at least 25 % of the members, or a member
        searches/summons it, it searches/summons a member, or it is material for a member's Extra
        Deck monster) > generic interaction (hand traps, removal, draw usable by any deck) > filler
        (no relation, no other engine) > other engine (a card of, or locked to, an unrelated named
        engine). Other-engine cards are not eligible at all: a strategy never borrows an unrelated
        archetype to reach the deck size. Filler is only used when nothing else is left and is
        reported as such."""
        ix = self.pool.ix
        rel_cls = np.where(self.generic, GENERIC, NEUTRAL).astype(np.int8)
        if members:
            mem = np.asarray(sorted(set(members)), dtype=np.int64)
            frac = (self.rel.M[:, mem] >= 0.2).mean(axis=1)        # share of members a card relates to
            direct = self.rel.T[:, mem].any(axis=1) | self.rel.T[mem].any(axis=0)
            Ts = self.rel.Ts if self.rel.Ts is not None else self.rel.T
            # a card that specifically searches/summons/needs a member supports the strategy; a card
            # merely targeted by one member (e.g. one supporter card naming another engine) does not
            # turn that whole engine into support - at least two members must point at it
            specific = Ts[:, mem].any(axis=1) | (Ts[mem].sum(axis=0) >= 2)
            ms = self.mat_specific
            mat = ms[:, mem].any(axis=1) if ms is not None else np.zeros(self.n, bool)
            supports_mem = ms[mem].any(axis=0) if ms is not None else np.zeros(self.n, bool)
            mat_link = mat | (supports_mem & self.is_extra)
            # loose evidence (type-based search targets, shared relations) is enough for cards
            # without an engine of their own; a card of another engine needs specific evidence
            support_loose = (frac >= 0.25) | direct | mat_link
            support_strict = (frac >= 0.5) | specific | mat_link
            arch_count: Dict[int, int] = {}
            # pieces that make a mechanic work: Tuners, Extra Deck monsters, and enablers whose
            # targets are Extra Deck monsters (Fusion/Ritual spells, contact summoners)
            core_piece = self.tuner | self.is_extra | (self.rel.needs_target & self.rel.T[:, self.is_extra].any(axis=1))
            for p in mem.tolist():
                if kind == "mechanic" and not core_piece[p]:
                    continue        # non-Tuner bodies of a mechanic deck do not bring their archetype along
                for a in ix.card_arch[int(self.pool.idx[p])]:
                    arch_count[a] = arch_count.get(a, 0) + 1
            # An archetype strategy owns its archetypes. Other strategies (type, attribute, theme,
            # mechanic) only own archetypes that form a real part of them (3+ distinct members);
            # a single member does not open the door to its whole archetype.
            own_archs = set(arch_count) if kind == "archetype" else {a for a, c in arch_count.items() if c >= 3}
            own_archs |= {ix.arch_index[a] for a in (mixed_archs or []) if a in ix.arch_index}
            # Another engine = an archetype with at least 3 different cards in the pool that this
            # strategy does not own. A lone card of some archetype (e.g. one Tri-Brigade monster
            # used as material) is not another engine.
            engines = {a for a, ps in self.arch_cards.items() if len(ps) >= 3}
            other_engine = np.zeros(self.n, dtype=bool)
            for p in range(self.n):
                archs = set(ix.card_arch[int(self.pool.idx[p])]) & engines
                if archs and not (archs & own_archs):
                    other_engine[p] = True
            other_engine |= self.locked & self.has_arch & ~np.isin(np.arange(self.n), mem)
            other_engine &= np.asarray([bool(set(ix.card_arch[int(r)]) & engines) or not self.has_arch[q]
                                        for q, r in enumerate(self.pool.idx.tolist())], dtype=bool)
            support = np.where(other_engine, support_strict, support_loose)
            rel_cls = np.where(support, SUPPORT, rel_cls)
            rel_cls = np.where(other_engine & ~support & ~self.generic, FOREIGN, rel_cls)
            rel_cls[mem] = MEMBER
            b = np.select([rel_cls == MEMBER, rel_cls == SUPPORT, rel_cls == GENERIC, rel_cls == FOREIGN],
                          [1.0, np.where(frac >= 0.25, 0.6, 0.4), 0.45, -0.3], 0.0).astype(np.float32)
        else:
            b = np.full(self.n, 0.5, dtype=np.float32)
            rel_cls[:] = SUPPORT
        if self.p.avoid is not None and self.p.avoid.size:
            b[self.p.avoid] = -1.0                       # never legally playable in measured hands
        self.relevance = rel_cls
        self.allowed = rel_cls != FOREIGN
        self.strat = b
        # synergy only counts fully for on-strategy cards (keeps proposals strategically distinct)
        self.syn_factor = (0.4 + 0.6 * np.clip(b, 0.0, 1.0)).astype(np.float32)
        self.role_factor = np.where(b > 0, 1.0, 0.3).astype(np.float32)
        self.starter_eff = self.starter & (b > 0)
        self.filler = rel_cls == NEUTRAL

    def routes(self, x: np.ndarray, xe: np.ndarray, limit: int = 6, depth: int = 3) -> List[List[int]]:
        """Static starter -> ... -> payoff paths inside the deck (pool positions), shortest first."""
        sel = np.flatnonzero((x > 0) | (xe > 0))
        selset = set(sel.tolist())
        starters = [p for p in sel.tolist() if self.starter_eff[p] and x[p] > 0]
        payoff = {p for p in sel.tolist() if self.payoff[p]}
        out: List[List[int]] = []
        seen_pairs = set()

        def nexts(a: int) -> List[int]:
            nb = [b for b in np.flatnonzero(self.rel.T[a]).tolist() if b in selset]
            if self.mat_of is not None:
                nb += [e for e in np.flatnonzero(self.mat_of[a]).tolist() if e in selset and xe[e] > 0]
            return nb

        for st in sorted(starters, key=lambda p: -int(x[p])):
            frontier = [[st]]
            for _ in range(depth):
                nxt = []
                for path in frontier:
                    for b in nexts(path[-1]):
                        if b in path:
                            continue
                        np_ = path + [b]
                        if b in payoff and (st, b) not in seen_pairs:
                            seen_pairs.add((st, b))
                            out.append(np_)
                        nxt.append(np_)
                frontier = nxt[:60]
            if len(out) >= limit * 8:
                break
        # diverse and informative: multi-step routes first, at most two per starter
        out.sort(key=lambda path: -len(path))
        picked: List[List[int]] = []
        per_start: Dict[int, int] = {}
        for path in out:
            if per_start.get(path[0], 0) >= 2:
                continue
            per_start[path[0]] = per_start.get(path[0], 0) + 1
            picked.append(path)
            if len(picked) >= limit:
                break
        return picked

    def engine_graph(self, x: np.ndarray, xe: np.ndarray) -> Dict[str, float]:
        """Static engine structure of a complete deck (access + material graph inside the deck).

        A route is a path of up to three steps from a starter over "searches/summons" and
        "is material for" edges to a payoff (boss or Extra Deck monster). Static only: it says
        the cards connect, not that the line is legal in every situation (see engine analysis)."""
        sel = np.flatnonzero((x > 0) | (xe > 0))
        if sel.size == 0:
            return {"engine": 0.0, "alt": 0.0, "ns": 0.0, "routes": 0, "payoffs_reached": 0}
        G = self.rel.T[np.ix_(sel, sel)].copy()
        if self.mat_of is not None:
            G |= self.mat_of[np.ix_(sel, sel)] & (xe[sel] > 0)[None, :]
        Gf = G.astype(np.float32)
        reach = Gf.copy()
        step = Gf
        for _ in range(2):
            step = np.minimum(1.0, step @ Gf)
            reach = np.maximum(reach, step)
        pay = self.payoff[sel] & ((x[sel] > 0) | (xe[sel] > 0))
        st = self.starter_eff[sel] & (x[sel] > 0)
        if not st.any() or not pay.any():
            return {"engine": 0.0, "alt": 0.0, "ns": 0.0, "routes": 0, "payoffs_reached": 0}
        hits = reach[np.ix_(st, pay)] > 0                    # starters x payoffs
        st_ok = hits.any(axis=1)
        copies = x[sel][st].astype(np.float32)
        engine = float((copies * st_ok).sum() / max(1.0, copies.sum()))
        reached = int(hits.any(axis=0).sum())
        alt = float(hits.sum(axis=0)[hits.any(axis=0)].mean() / 3.0) if reached else 0.0
        ns_dep = self.ns_starter[sel] & (x[sel] > 0)
        ns_copies = float(x[sel][ns_dep].sum())
        ns = max(0.0, ns_copies - 0.6 * float(copies.sum()) - 3) / max(1, int(x.sum()))
        return {"engine": engine * min(1.0, reached / 2.0), "alt": min(1.0, alt), "ns": ns,
                "routes": int(hits.sum()), "payoffs_reached": reached}

    # ------------------------------------------------------------------ exact
    def extra_fit(self, x: np.ndarray) -> np.ndarray:
        """Fit (0..1) of every Extra Deck monster to the Main Deck's materials."""
        fit = np.zeros(self.n, dtype=np.float32)
        if self.mat_e.size == 0:
            return fit
        copies = self.mat_mask @ x.astype(np.float32)
        row_fit = np.minimum(1.0, copies / (self.mat_need * 2.5))
        best = np.ones(self.n, dtype=np.float32)
        has = np.zeros(self.n, dtype=bool)
        np.minimum.at(best, self.mat_e, row_fit)
        has[self.mat_e] = True
        fit[has] = best[has]
        syn = has & ((self.kind & V.SYNCHRO) != 0)
        if syn.any():
            tl = set(self.level[(x > 0) & self.tuner].tolist())
            nl = set(self.level[(x > 0) & self.monster & ~self.tuner & ~self.is_extra].tolist())
            sums = {t + a for t in tl for a in nl} | {t + a + b for t in tl for a in nl for b in nl}
            for e in np.flatnonzero(syn).tolist():
                if int(self.level[e]) not in sums:
                    fit[e] *= 0.25
        # Fusion / Ritual monsters need an enabler in the deck that can summon them
        enablers = (x > 0) & self.rel.needs_target
        reach = self.rel.T[enablers].any(axis=0) if enablers.any() else np.zeros(self.n, dtype=bool)
        contact = (self.pool.ix.flags[self.pool.idx] & V.F_CONTACT_FUSION) != 0
        fus = has & ((self.kind & V.FUSION) != 0) & ~reach & ~contact
        fit[fus] *= 0.2
        return fit

    def evaluate(self, x: np.ndarray, xe: np.ndarray, detail: bool = False) -> Tuple[float, Dict[str, float]]:
        n_main = max(1, int(x.sum()))
        sel = np.flatnonzero((x > 0) | (xe > 0))
        main_sel = np.flatnonzero(x > 0)
        comp: Dict[str, float] = {}
        if main_sel.size == 0:
            return -1e9, {}
        G = self.rel.M[np.ix_(sel, sel)].sum(axis=1)
        Gm = dict(zip(sel.tolist(), G.tolist()))
        gm = np.asarray([Gm[a] for a in main_sel.tolist()], dtype=np.float32)
        k = x[main_sel].astype(np.float32)
        d = self.decay[main_sel]
        copies_val = np.where(d < 1, (1 - d ** k) / (1 - d + 1e-9), k)
        comp["syn"] = float((copies_val * sat(gm / 2.0) * self.syn_factor[main_sel]).sum() / n_main)
        counts = self.rel.R[main_sel].T @ (k * self.role_factor[main_sel])
        role_score, wsum = 0.0, 0.0
        for role, tgt in self.t.items():
            c = counts[RI[role]]
            role_score += min(1.0, c / tgt) if tgt > 0 else 0
            wsum += 1
        comp["roles"] = role_score / max(1, wsum)
        k_start = int(x[self.starter_eff].sum())
        comp["cons"] = p_at_least_one(n_main, k_start)
        comp["coh"] = float((k * (gm >= 0.6)).sum() / n_main)
        deck_bool = (x > 0) | (xe > 0)
        dead = self.rel.needs_target[main_sel] & ~self.rel.T[np.ix_(main_sel, np.flatnonzero(deck_bool))].any(axis=1)
        comp["dead"] = float((k * dead).sum() / n_main)
        comp["conf"] = float(self.rel.C[np.ix_(sel, sel)].sum() / n_main * 4)
        fit = self.extra_fit(x)
        e_sel = np.flatnonzero(xe > 0)
        comp["extra"] = float((fit[e_sel] * xe[e_sel]).sum() / 15.0) if e_sel.size else 0.0
        comp["extra_dead"] = float((fit[e_sel] < 0.3).sum()) if e_sel.size else 0.0
        comp["req"] = float(len(self.unmet(x, xe, fit)))
        comp["util"] = float((self.owned_frac[main_sel] * k).sum() / n_main)
        missing = np.maximum(0, x - self.pool.owned) + np.maximum(0, xe - self.pool.owned)
        price = np.nan_to_num(self.pool.price, nan=2.0)
        comp["cost"] = float((missing * price).sum() / 50.0)
        comp["age"] = float((self.age[main_sel] * k).sum() / n_main)
        comp["focus"] = float((self.focus_bonus[main_sel] * k).sum() / n_main)
        comp["strat"] = float((self.strat[main_sel] * k).sum() / n_main)
        eg = self.engine_graph(x, xe)
        comp["engine"], comp["alt"], comp["ns"] = eg["engine"], eg["alt"], eg["ns"]
        comp["filler"] = float((k * self.filler[main_sel]).sum() / n_main)
        w = self.w
        f = (w["syn"] * comp["syn"] + w["roles"] * comp["roles"] + w["cons"] * comp["cons"] + w["coh"] * comp["coh"]
             - w["dead"] * comp["dead"] - w["conf"] * comp["conf"] + w["extra"] * comp["extra"]
             - 0.3 * comp["extra_dead"] / 15 - w["req"] * comp["req"] + w["util"] * comp["util"]
             - w["cost"] * comp["cost"] + w["age"] * comp["age"] + w["focus"] * comp["focus"]
             + w["strat"] * comp["strat"] + w["engine"] * comp["engine"] + w["alt"] * comp["alt"]
             - w["ns"] * comp["ns"] - w["filler"] * comp["filler"])
        return f, comp

    def unmet(self, x: np.ndarray, xe: np.ndarray, fit: Optional[np.ndarray] = None) -> List[str]:
        if fit is None:
            fit = self.extra_fit(x)
        out = []
        for mech in self.p.rules.required():
            bit = CLASS_BITS[mech]
            if mech in ("fusion", "synchro", "xyz", "link"):
                good = int(((xe > 0) & ((self.kind & bit) != 0) & (fit >= 0.5)).sum())
                if good < (1 if mech == "fusion" else 2):
                    out.append(mech)
            elif mech == "ritual":
                rit = (x > 0) & ((self.kind & V.RITUAL) != 0) & self.monster
                spells = (x > 0) & self.rel.needs_target & ~self.monster
                if not (rit.any() and spells.any() and self.rel.T[np.ix_(np.flatnonzero(spells),
                                                                       np.flatnonzero(rit))].any()):
                    out.append(mech)
            elif mech == "pendulum":
                if int(x[(self.kind & V.PENDULUM) != 0].sum()) < 4:
                    out.append(mech)
        return out

    # ------------------------------------------------------------------ marginal (vectorised)
    def gains(self, x: np.ndarray, xe: np.ndarray, target_n: int) -> np.ndarray:
        sel = np.flatnonzero((x > 0) | (xe > 0))
        main_sel = np.flatnonzero(x > 0)
        n = max(1, target_n)
        g = np.zeros(self.n, dtype=np.float32)
        if sel.size:
            Gsel = self.rel.M[np.ix_(main_sel, sel)].sum(axis=1)
            base = sat(Gsel / 2.0)
            Mrows = self.rel.M[main_sel]                          # k x n
            after = sat((Gsel[:, None] + Mrows) / 2.0)
            kx = x[main_sel].astype(np.float32)
            dsyn_others = (kx[:, None] * (after - base[:, None])).sum(axis=0)
            Gall = self.rel.M[:, sel].sum(axis=1)
        else:
            dsyn_others = np.zeros(self.n, dtype=np.float32)
            Gall = np.zeros(self.n, dtype=np.float32)
        own = sat(Gall / 2.0) * np.where(x > 0, self.decay ** x, 1.0) * self.syn_factor
        if sel.size:
            dsyn_others = (kx[:, None] * self.syn_factor[main_sel][:, None] * (after - base[:, None])).sum(axis=0)
        g += self.w["syn"] * (own + dsyn_others) / n
        counts = self.rel.R[main_sel].T @ (x[main_sel].astype(np.float32) * self.role_factor[main_sel]) \
            if main_sel.size else np.zeros(len(ROLES))
        m = np.zeros(len(ROLES), dtype=np.float32)
        for role, tgt in self.t.items():
            c = counts[RI[role]]
            if tgt > 0:
                m[RI[role]] = (min(1.0, (c + 1) / tgt) - min(1.0, c / tgt)) / max(1, len(self.t))
        g += self.w["roles"] * (self.rel.R @ m) * self.role_factor
        k_start = int(x[self.starter_eff].sum())
        n_now = max(1, int(x.sum()))
        g += self.w["cons"] * np.where(self.starter_eff, p_at_least_one(max(n, n_now + 1), k_start + 1)
                                       - p_at_least_one(max(n, n_now + 1), k_start), 0.0)
        deck_bool = (x > 0) | (xe > 0)
        if main_sel.size:
            has_t = self.rel.T[:, deck_bool].any(axis=1)
            dead_now = self.rel.needs_target & ~has_t & (x > 0)
            fix = (self.rel.T[dead_now].astype(np.float32).T @ x[dead_now].astype(np.float32)) if dead_now.any() \
                else np.zeros(self.n, dtype=np.float32)
        else:
            has_t = np.zeros(self.n, dtype=bool)
            fix = np.zeros(self.n, dtype=np.float32)
        new_dead = self.rel.needs_target & ~has_t & ~self.rel.T[:, np.flatnonzero(deck_bool)].any(axis=1) \
            if main_sel.size else self.rel.needs_target
        g -= self.w["dead"] * np.where(new_dead, 1.0, 0.0) / n
        g += self.w["dead"] * fix / n
        if sel.size:
            conf = self.rel.C[sel].sum(axis=0) + self.rel.C[:, sel].sum(axis=1)
            g -= self.w["conf"] * conf * 4 / n
        g += self.w["focus"] * self.focus_bonus / n + self.w["util"] * self.owned_frac / n + self.w["age"] * self.age / n
        g += self.w["strat"] * self.strat / n
        g -= self.w["filler"] * self.filler / n
        if self.w["cost"]:
            price = np.nan_to_num(self.pool.price, nan=2.0)
            g -= self.w["cost"] * np.where(x + xe >= self.pool.owned, price, 0) / 50.0
        return g


@dataclass(eq=False)
class Deck:
    x: np.ndarray
    xe: np.ndarray
    xs: np.ndarray
    score: float
    comp: Dict[str, float]
    strategy: Any = None
    incomplete: List[str] = field(default_factory=list)
    unmet: List[str] = field(default_factory=list)
    log: List[str] = field(default_factory=list)
    filler: int = 0
    notes: List[str] = field(default_factory=list)
    relevance: Optional[np.ndarray] = None
    engine: Dict[str, Any] = field(default_factory=dict)

    def card_list(self, pool: Pool, which: str = "main") -> List[int]:
        arr = {"main": self.x, "extra": self.xe, "side": self.xs}[which]
        out = []
        for p in np.flatnonzero(arr > 0).tolist():
            out += [pool.card_id(p)] * int(arr[p])
        return out


class Builder:
    def __init__(self, pool: Pool, rel: Relations, params: Params, cancel: Callable[[], bool] = lambda: False):
        self.pool, self.rel, self.p = pool, rel, params
        self.obj = Objective(pool, rel, params)
        self.cancel = cancel
        self.rng = np.random.default_rng(params.seed)
        self.main_ok = ~pool.is_extra
        self.extra_ok = pool.is_extra.copy()

    def is_extra_mask(self) -> np.ndarray:
        return self.pool.is_extra

    def _check(self):
        if self.cancel():
            raise Cancelled()

    def remaining(self, x, xe, xs, cap) -> np.ndarray:
        return cap - x - xe - xs

    # -------------------------------------------------------------- extra deck
    def choose_extra(self, x: np.ndarray, cap: np.ndarray, xs: np.ndarray) -> np.ndarray:
        xe = np.zeros(self.pool.n, dtype=np.int16)
        limit = self.p.rules.extra_limit()
        if limit == 0 or not self.extra_ok.any():
            return xe
        fit = self.obj.extra_fit(x)
        sel = np.flatnonzero(x > 0)
        G = self.rel.M[:, sel].sum(axis=1) if sel.size else np.zeros(self.pool.n, dtype=np.float32)
        boss = self.rel.R[:, RI["boss"]] > 0
        value = fit * (0.6 + 0.4 * sat(G / 2.0)) * np.where(boss, 1.1, 1.0) * (0.5 + 0.5 * np.clip(self.obj.strat, 0, 1))
        cand = np.flatnonzero(self.extra_ok & (fit >= 0.5) & (cap - x - xs > 0))
        order = cand[np.argsort(-value[cand], kind="stable")]
        required = set(self.p.rules.required())
        per_type: Dict[Tuple[int, int], int] = {}
        picked = 0
        # required mechanics first
        for mech in ("fusion", "synchro", "xyz", "link"):
            if mech not in required:
                continue
            bit = CLASS_BITS[mech]
            for e in order.tolist():
                if picked >= limit:
                    break
                if self.pool.kind[e] & bit and xe[e] == 0 and fit[e] >= 0.5:
                    xe[e] = 1
                    picked += 1
                    if int(((xe > 0) & ((self.pool.kind & bit) != 0)).sum()) >= 3:
                        break
        for e in order.tolist():
            if picked >= limit:
                break
            key = (int(self.pool.kind[e] & V.EXTRA), int(self.obj.level[e]))
            if xe[e] > 0 or per_type.get(key, 0) >= 3:
                continue
            if value[e] < 0.4:
                continue
            xe[e] = 1
            per_type[key] = per_type.get(key, 0) + 1
            picked += 1
        # second copies for the strongest generic targets when space remains
        for e in order.tolist():
            if picked >= limit:
                break
            if xe[e] == 1 and cap[e] - x[e] - xs[e] >= 2 and value[e] >= 0.8:
                xe[e] = 2
                picked += 1
        return xe

    # -------------------------------------------------------------- construction
    def build(self, strategy, cap: np.ndarray, deadline: float) -> Deck:
        n = self.pool.n
        x = np.zeros(n, dtype=np.int16)
        xe = np.zeros(n, dtype=np.int16)
        xs = np.zeros(n, dtype=np.int16)
        target = self.p.main_size
        log: List[str] = []
        self.obj.set_strategy(getattr(strategy, "members", None) or (strategy.core if strategy else None),
                              getattr(strategy, "archetypes", None) if getattr(strategy, "kind", "") == "mixed" else None,
                              getattr(strategy, "kind", "archetype") or "archetype")
        # other engines are not eligible for this strategy (never used to reach the deck size)
        cap = np.where(self.obj.allowed, cap, 0).astype(cap.dtype)
        # seed with the core (central cards first), respecting availability
        core = [p for p in (strategy.core if strategy else []) if self.main_ok[p] and cap[p] > 0][:12]
        for p in core:
            if int(x.sum()) >= target * 0.6:
                break
            want = 3 if (self.rel.R[p, RI["starter"]] or self.rel.R[p, RI["searcher"]] or
                         self.rel.R[p, RI["extender"]]) else 2
            x[p] = min(int(cap[p]), want)
        # required mechanic enablers
        self._seed_requirements(x, cap)
        # provisional Extra Deck so Main Deck choices see their Extra Deck targets
        xe = self.choose_extra(x, cap, xs)
        x = self._fill(x, xe, xs, cap, target, deadline)
        xe = self.choose_extra(x, cap, xs)
        x = self._fill(x, xe, xs, cap, target, deadline)
        if self.p.auto_size:
            x = self._auto_size(x, xe, xs, cap)
        x = self._local_search(x, xe, xs, cap, deadline)
        xe = self.choose_extra(x, cap, xs)
        if self.p.side_size:
            xs = self._side(x, xe, cap)
        score, comp = self.obj.evaluate(x, xe)
        deck = Deck(x, xe, xs, score, comp, strategy, log=log)
        if int(x.sum()) < target:
            deck.incomplete.append(f"Main Deck has {int(x.sum())} of {target} cards: the collection has no more "
                                   "cards that fit this strategy (cards of unrelated engines are never used).")
        # a deck needs a win condition: monsters to attack with, or real burn
        mon_copies = int(x[self.obj.monster & ~self.is_extra_mask()].sum())
        burn_copies = int(x[self.rel.R[:, RI["burn"]] > 0].sum()) if "burn" in RI else 0
        if mon_copies < 8 and burn_copies < 6:
            deck.notes.append(f"Only {mon_copies} monsters and {burn_copies} burn cards: this deck has no reliable "
                              "way to win.")
            deck.score = score * 0.5 if score > 0 else score * 1.5
        n_fill = int(x[self.obj.filler].sum())
        deck.relevance = self.obj.relevance.copy()
        deck.engine = self.obj.engine_graph(x, xe)
        deck.engine["route_paths"] = self.obj.routes(x, xe)
        if n_fill:
            deck.filler = n_fill
            deck.notes.append(f"{n_fill} filler card(s) without a strategic role: the collection has no more "
                              "cards for this strategy.")
        deck.unmet = self.obj.unmet(x, xe)
        return deck

    def _seed_requirements(self, x: np.ndarray, cap: np.ndarray) -> None:
        kind = self.pool.kind
        for mech in self.p.rules.required():
            if mech == "synchro":
                tuners = np.flatnonzero(self.obj.tuner & self.main_ok & (cap > 0))
                tuners = tuners[np.argsort(-self.rel.degree[tuners])][:3]
                for p in tuners.tolist():
                    x[p] = max(x[p], min(int(cap[p]), 2))
            elif mech == "xyz":
                xyz = np.flatnonzero((kind & V.XYZ) != 0)
                best_lv, best = None, 0
                for lv in set(int(v) for v in self.obj.level[xyz].tolist()):
                    mats = np.flatnonzero(self.obj.monster & self.main_ok & (self.obj.level == lv) &
                                          ((kind & V.LINK) == 0))
                    c = int(cap[mats].sum())
                    if c > best:
                        best, best_lv = c, lv
                if best_lv is not None:
                    mats = np.flatnonzero(self.obj.monster & self.main_ok & (self.obj.level == best_lv))
                    mats = mats[np.argsort(-self.rel.degree[mats])]
                    added = 0
                    for p in mats.tolist():
                        if added >= 8:
                            break
                        add = min(int(cap[p]) - int(x[p]), 3 - int(x[p]))
                        if add > 0:
                            x[p] += add
                            added += add
            elif mech in ("fusion", "ritual"):
                enablers = np.flatnonzero(self.rel.needs_target & self.main_ok & (cap > 0) &
                                          self.rel.T[:, (kind & CLASS_BITS[mech]) != 0].any(axis=1))
                enablers = enablers[np.argsort(-self.rel.degree[enablers])][:2]
                for p in enablers.tolist():
                    x[p] = max(x[p], min(int(cap[p]), 2))
                if mech == "ritual":
                    rit = np.flatnonzero(((kind & V.RITUAL) != 0) & self.obj.monster & (cap > 0) &
                                         self.rel.T[enablers].any(axis=0)) if enablers.size else np.zeros(0, int)
                    for p in rit[:2].tolist():
                        x[p] = max(x[p], min(int(cap[p]), 2))
            elif mech == "pendulum":
                pend = np.flatnonzero(((kind & V.PENDULUM) != 0) & self.main_ok & (cap > 0))
                pend = pend[np.argsort(-self.rel.degree[pend])][:4]
                for p in pend.tolist():
                    x[p] = max(x[p], min(int(cap[p]), 2))

    def _fill(self, x, xe, xs, cap, target, deadline) -> np.ndarray:
        x = x.copy()
        guard = 0
        while int(x.sum()) < target:
            self._check()
            guard += 1
            if guard > 200:
                break
            room = (cap - x - xe - xs > 0) & self.main_ok
            if not room.any():
                break
            g = self.obj.gains(x, xe, target)
            g = np.where(room, g, -np.inf)
            top = np.argsort(-g)[:6]
            best, best_f = None, -np.inf
            for c in top.tolist():
                if not np.isfinite(g[c]):
                    continue
                x[c] += 1
                f, _ = self.obj.evaluate(x, xe)
                x[c] -= 1
                if f > best_f:
                    best, best_f = c, f
            if best is None:
                break
            x[best] += 1
        # too many (seed larger than target): remove weakest copies
        while int(x.sum()) > target:
            x = self._remove_weakest(x, xe)
        return x

    def _contribution(self, x, xe) -> np.ndarray:
        base, _ = self.obj.evaluate(x, xe)
        contrib = np.full(self.pool.n, np.inf, dtype=np.float64)
        for p in np.flatnonzero(x > 0).tolist():
            x[p] -= 1
            f, _ = self.obj.evaluate(x, xe)
            x[p] += 1
            contrib[p] = base - f
        return contrib

    def _remove_weakest(self, x, xe):
        c = self._contribution(x, xe)
        p = int(np.argmin(c))
        x[p] -= 1
        return x

    def _auto_size(self, x, xe, xs, cap):
        f0, _ = self.obj.evaluate(x, xe)
        for _ in range(20):
            if int(x.sum()) >= 60:
                break
            room = (cap - x - xe - xs > 0) & self.main_ok
            if not room.any():
                break
            g = np.where(room, self.obj.gains(x, xe, int(x.sum()) + 1), -np.inf)
            c = int(np.argmax(g))
            x[c] += 1
            f1, _ = self.obj.evaluate(x, xe)
            if f1 <= f0 + 1e-4:
                x[c] -= 1
                break
            f0 = f1
        return x

    def _local_search(self, x, xe, xs, cap, deadline) -> np.ndarray:
        eff = EFFORT.get(self.p.effort, EFFORT["balanced"])
        end = min(deadline, time.time() + eff["local_s"])
        iters = 0
        f_cur, _ = self.obj.evaluate(x, xe)
        temp = 0.02
        while iters < eff["iters"] and time.time() < end:
            self._check()
            iters += 1
            contrib = self._contribution(x, xe)
            order = np.argsort(contrib)
            pick = 0 if not eff["anneal"] else int(self.rng.integers(0, min(3, int((x > 0).sum()))))
            out = int(order[pick])
            if not np.isfinite(contrib[out]):
                break
            x[out] -= 1
            room = (cap - x - xe - xs > 0) & self.main_ok
            room[out] = False
            g = np.where(room, self.obj.gains(x, xe, self.p.main_size), -np.inf)
            cands = np.argsort(-g)[:5]
            best, best_f = None, -np.inf
            for c in cands.tolist():
                if not np.isfinite(g[c]):
                    continue
                x[c] += 1
                f, _ = self.obj.evaluate(x, xe)
                x[c] -= 1
                if f > best_f:
                    best, best_f = c, f
            accept = best is not None and (best_f > f_cur + 1e-6 or (
                eff["anneal"] and best_f > f_cur - temp and self.rng.random() < 0.1))
            if accept:
                x[best] += 1
                f_cur = best_f
                temp *= 0.97
            else:
                x[out] += 1
                if not eff["anneal"]:
                    break
        return x

    def _side(self, x, xe, cap) -> np.ndarray:
        xs = np.zeros(self.pool.n, dtype=np.int16)
        roles = (self.rel.R[:, RI["interruption"]] + self.rel.R[:, RI["removal"]] +
                 self.rel.R[:, RI["protection"]] + self.rel.R[:, RI["hand_trap"]])
        sel = np.flatnonzero((x > 0) | (xe > 0))
        conf = self.rel.C[sel].sum(axis=0) + self.rel.C[:, sel].sum(axis=1) if sel.size else 0
        value = roles - conf + 0.05 * sat(self.rel.degree)
        cand = np.flatnonzero(self.main_ok & (cap - x - xe > 0) & (roles > 0))
        order = cand[np.argsort(-value[cand], kind="stable")]
        total = 0
        for p in order.tolist():
            if total >= self.p.side_size:
                break
            q = min(int(cap[p] - x[p] - xe[p]), 2, self.p.side_size - total)
            if q > 0:
                xs[p] = q
                total += q
        return xs


def overlap(a: Deck, b: Deck) -> float:
    sa = set(np.flatnonzero((a.x > 0) | (a.xe > 0)).tolist())
    sb = set(np.flatnonzero((b.x > 0) | (b.xe > 0)).tolist())
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


DIVERSITY = {"quality": (0.2, 0.85), "balanced": (0.8, 0.6), "max": (1.4, 0.4), "variants": (0.3, 0.85)}


def select_diverse(decks: List[Deck], count: int, diversity: str = "balanced") -> Tuple[List[Deck], List[str]]:
    lam, max_ov = DIVERSITY.get(diversity, DIVERSITY["balanced"])
    pool = sorted(decks, key=lambda d: -d.score)
    if not pool:
        return [], []
    top = max(abs(pool[0].score), 1e-6)
    chosen: List[Deck] = []
    notes: List[str] = []
    while pool and len(chosen) < count:
        best, best_v = None, -math.inf
        for d in pool:
            ov = max((overlap(d, c) for c in chosen), default=0.0)
            if ov > max_ov:
                continue
            v = d.score / top - lam * ov
            if v > best_v:
                best, best_v = d, v
        if best is None:
            notes.append(f"Only {len(chosen)} sufficiently different deck(s) can be built from this pool; the "
                         "remaining candidates overlap too much with the proposals above.")
            break
        chosen.append(best)
        pool.remove(best)
    return chosen, notes
