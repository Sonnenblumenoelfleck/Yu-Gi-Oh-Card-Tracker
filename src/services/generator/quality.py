"""Deck quality metrics and explanations for generated decks.

Probabilities are *exact* (hypergeometric) where a closed form exists and *reproducible Monte
Carlo* (fixed seed) otherwise. They are computed for the heuristic role classification
(starter, extender, ...) and are not win probabilities. The quality score is a heuristic
summary (0–100), never a promise that a deck wins.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from src.services.advisor import vocab as V
from src.services.advisor.analysis import p_at_least
from src.services.advisor.recommender import DEFAULT_WEIGHTS, DeckProfile, Options, Recommender

from .optimizer import RI, Deck, Objective, sat
from .relations import ROLES, Pool, Relations

MC_HANDS = 20000


def monte_carlo(main_roles: List[set], hand: int = 5, seed: int = 12345, hands: int = MC_HANDS,
                situational: Optional[List[bool]] = None, names: Optional[List[int]] = None) -> Dict[str, float]:
    n = len(main_roles)
    if n < hand:
        return {}
    rng = np.random.default_rng(seed)
    starter = np.array([("starter" in r) for r in main_roles])
    searcher = np.array([("searcher" in r or "deck_access" in r) for r in main_roles])
    extender = np.array([("extender" in r) for r in main_roles])
    playable_alone = starter | searcher
    brick_card = np.array([bool(r & {"tribute", "boss"}) and not (r & {"starter", "extender"}) for r in main_roles])
    sit = np.array(situational) if situational is not None else np.zeros(n, dtype=bool)
    ids = np.array(names) if names is not None else np.arange(n)
    hands_idx = np.argpartition(rng.random((hands, n)), hand - 1, axis=1)[:, :hand]   # vectorised draws
    s = playable_alone[hands_idx].sum(axis=1)
    e = extender[hands_idx].sum(axis=1)
    b = brick_card[hands_idx].sum(axis=1)
    no_play = int((s == 0).sum())
    brick = int(((s == 0) & (b >= 2)).sum())
    combo = int(((s >= 1) & ((e >= 1) | (s >= 2))).sum())
    hs_ids = np.where(sit[hands_idx], ids[hands_idx], -1 - np.arange(hand)[None, :])
    srt = np.sort(hs_ids, axis=1)
    dup_sit = int(((srt[:, 1:] == srt[:, :-1]) & (srt[:, 1:] >= 0)).any(axis=1).sum())
    return {"no_starter_or_searcher": round(100 * no_play / hands, 1),
            "brick_hand": round(100 * brick / hands, 1),
            "starter_plus_followup": round(100 * combo / hands, 1),
            "duplicate_situational": round(100 * dup_sit / hands, 1),
            "hands": hands, "seed": seed}


def deck_quality(pool: Pool, rel: Relations, obj: Objective, deck: Deck) -> Dict[str, Any]:
    x = deck.x
    n = int(x.sum())
    main_sel = np.flatnonzero(x > 0)
    roles_by_pos = {p: {ROLES[i] for i in np.flatnonzero(rel.R[p] > 0).tolist()} for p in main_sel.tolist()}
    copies = {r: int(sum(int(x[p]) for p in main_sel.tolist() if r in roles_by_pos[p])) for r in ROLES}
    main_list_roles: List[set] = []
    situational: List[bool] = []
    names: List[int] = []
    for p in main_sel.tolist():
        rs = roles_by_pos[p]
        sit = bool(rs & {"field", "boss", "tribute"}) or (bool(rs & {"removal", "interruption"}) and
                                                          not rs & {"starter", "searcher", "extender"})
        for _ in range(int(x[p])):
            main_list_roles.append(rs)
            situational.append(sit)
            names.append(p)
    starters = copies["starter"]
    searchers = copies["searcher"] + copies["deck_access"]
    probs = {
        "starter_5": round(100 * p_at_least(n, starters, 5), 1),
        "starter_6": round(100 * p_at_least(n, starters, 6), 1),
        "searcher_5": round(100 * p_at_least(n, searchers, 5), 1),
        "interruption_5": round(100 * p_at_least(n, copies["interruption"], 5), 1),
    }
    mc = monte_carlo(main_list_roles, situational=situational, names=names)
    comp = deck.comp
    inter_density = (copies["interruption"] + copies["removal"]) / max(1, n)
    resources = copies["searcher"] + copies["draw"] + copies["graveyard"] + copies["deck_access"]
    score = (35 * sat(comp.get("syn", 0) * 2) + 20 * comp.get("cons", 0) + 15 * comp.get("roles", 0)
             + 10 * comp.get("coh", 0) + 10 * min(1.0, comp.get("extra", 0) * 3 if deck.xe.sum() else 0.5)
             + 10 * min(1.0, inter_density / 0.2))
    score -= 30 * comp.get("dead", 0) + 10 * min(1.0, comp.get("conf", 0)) + 15 * comp.get("req", 0)
    if deck.incomplete:
        score *= 0.5
    return {
        "quality": round(max(0.0, min(100.0, score)), 1),
        "synergy": round(100 * sat(comp.get("syn", 0) * 2), 1),
        "consistency": probs["starter_5"],
        "cohesion": round(100 * comp.get("coh", 0), 1),
        "dead_cards": round(comp.get("dead", 0) * n, 1),
        "conflicts": round(comp.get("conf", 0), 2),
        "interaction_density": round(100 * inter_density, 1),
        "resource_cards": resources,
        "roles": {k: v for k, v in copies.items() if v},
        "probabilities": probs,
        "monte_carlo": mc,
        "objective": {k: round(v, 4) for k, v in comp.items()},
        "estimate_note": "Heuristic estimates for the role classification; not win probabilities.",
    }


def _ids(pool: Pool, positions: Sequence[int]) -> List[int]:
    return [pool.card_id(p) for p in positions]


def explain(pool: Pool, rel: Relations, deck: Deck, rec: Recommender, limit_evidence: int = 2) -> Dict[str, Any]:
    """Per-card reasons (role, quantity, evidence) and the deck's strategy narrative."""
    ix = pool.ix
    main = deck.card_list(pool, "main")
    extra = deck.card_list(pool, "extra")
    prof = DeckProfile(ix, main, extra)
    weights = dict(DEFAULT_WEIGHTS)
    x, xe = deck.x, deck.xe
    sel = np.flatnonzero((x > 0) | (xe > 0))
    G = rel.M[np.ix_(sel, sel)].sum(axis=1)
    Gm = dict(zip(sel.tolist(), G.tolist()))
    cards: List[Dict[str, Any]] = []
    targeted_by: Dict[int, List[int]] = {}
    for a in np.flatnonzero(x > 0).tolist():
        for b in np.flatnonzero(rel.T[a] & ((x > 0) | (xe > 0))).tolist():
            targeted_by.setdefault(b, []).append(a)
    for p in sel.tolist():
        cid = pool.card_id(p)
        roles = [ROLES[i] for i in np.flatnonzero(rel.R[p] > 0).tolist()]
        q = int(x[p] or xe[p])
        avail = int(pool.avail[p])
        limit = int(pool.limit[p])
        if x[p] == 0:
            reason = "Extra Deck: the Main Deck provides suitable materials."
        elif q == avail and avail < limit and avail < 3:
            reason = f"{q} cop{'y' if q == 1 else 'ies'} because only {avail} eligible cop{'y is' if avail == 1 else 'ies are'} available."
        elif q == limit and limit < 3:
            reason = f"{q} cop{'y' if q == 1 else 'ies'}: banlist limit."
        elif q == 3 and set(roles) & {"starter", "searcher"}:
            reason = "3 copies because it is a primary starter / searcher (opening-hand access)."
        elif q == 1 and p in targeted_by:
            reason = "1 copy because the deck can search or summon it with " + \
                ", ".join(ix.names[pool.idx[a]] for a in targeted_by[p][:2]) + "."
        elif q <= 2 and set(roles) & {"boss", "field", "tribute"}:
            reason = f"{q} cop{'y' if q == 1 else 'ies'}: situational / high-impact card; more copies risk dead draws."
        else:
            reason = f"{q} cop{'y' if q == 1 else 'ies'} chosen by the optimiser for its synergy with this deck."
        evidence = []
        r = rec.score_card(int(pool.idx[p]), prof, weights, 0.5, Options(), exclude_self=True)
        if r is not None:
            evidence = [e.as_dict() for e in r.evidence[:limit_evidence]]
        cards.append({"card_id": cid, "copies": q, "zone": "main" if x[p] else "extra", "roles": roles,
                      "centrality": round(float(Gm.get(p, 0.0)), 2), "reason": reason, "evidence": evidence,
                      "warnings": [w.as_dict() for w in (r.warnings if r else [])][:2]})
    cards.sort(key=lambda c: (c["zone"] != "main", -c["centrality"]))
    main_pos = np.flatnonzero(x > 0)
    by_role = {role: _ids(pool, [p for p in main_pos.tolist() if rel.R[p, RI[role]] > 0])
               for role in ("starter", "searcher", "extender", "boss", "interruption", "removal", "protection")}
    core = [c["card_id"] for c in cards if c["zone"] == "main"][:6]
    search_targets = sorted({pool.card_id(b) for b in targeted_by}, key=lambda c: -1)
    routes = []
    for e in np.flatnonzero(xe > 0).tolist():
        mats = [pool.card_id(m) for m in np.flatnonzero(rel.M[e] > 0.1).tolist() if x[m] > 0][:4]
        routes.append({"card_id": pool.card_id(e), "materials": mats})
    loops = []
    rec_codes = {V.A_SALVAGE, V.A_REVIVE, V.A_SHUFFLE_BACK}
    for a in main_pos.tolist():
        codes_a = {int(c) for c in ix.a_code[ix.card_actions[int(pool.idx[a])]]}
        if not codes_a & rec_codes:
            continue
        for b in main_pos.tolist():
            if a < b and rel.W[a, b] > 0.3 and rel.W[b, a] > 0.3:
                codes_b = {int(c) for c in ix.a_code[ix.card_actions[int(pool.idx[b])]]}
                if codes_b & (rec_codes | {V.A_MILL, V.A_DUMP, V.A_SEARCH}):
                    loops.append([pool.card_id(a), pool.card_id(b)])
    pairs = []
    for a in main_pos.tolist():
        for b in np.flatnonzero(rel.W[a] > 0.6).tolist():
            if (x[b] > 0 or xe[b] > 0) and a != b:
                pairs.append((float(rel.W[a, b]), a, b))
    pairs.sort(reverse=True)
    combos = [{"cards": [pool.card_id(a), pool.card_id(b)], "strength": round(w, 2),
               "status": "unverified (from card-text relationships)"} for w, a, b in pairs[:5]]
    restrictions = [w for c in cards for w in c["warnings"] if w["kind"] in ("restriction", "deck_restriction")][:5]
    flexible = [c["card_id"] for c in cards if c["zone"] == "main" and c["centrality"] < 0.3]
    situational = [c["card_id"] for c in cards if c["zone"] == "main" and set(c["roles"]) & {"field", "tribute"}]
    narrative = {
        "core": core, "starters": by_role["starter"], "search_targets": search_targets[:10],
        "extenders": by_role["extender"], "bosses": by_role["boss"][:6], "summoning_routes": routes,
        "resource_loops": loops[:5], "defensive": by_role["interruption"] + by_role["protection"],
        "removal": by_role["removal"], "restrictions": restrictions, "situational": situational,
        "flexible": flexible, "combos": combos,
    }
    return {"cards": cards, "narrative": narrative}


def strengths_weaknesses(q: Dict[str, Any]) -> Dict[str, List[str]]:
    s: List[str] = []
    w: List[str] = []
    p = q["probabilities"]
    if p["starter_5"] >= 85:
        s.append(f"High starter access ({p['starter_5']}% to open at least one starter).")
    elif p["starter_5"] < 60:
        w.append(f"Low starter access ({p['starter_5']}% to open a starter).")
    if q["synergy"] >= 70:
        s.append("Strong card relationships: most cards search, summon or enable each other.")
    if q["interaction_density"] >= 18:
        s.append(f"Good interaction density ({q['interaction_density']}% of the Main Deck).")
    elif q["interaction_density"] < 8:
        w.append("Little interaction on the opponent's turn.")
    if q["dead_cards"] >= 1:
        w.append(f"About {q['dead_cards']} card(s) have no target for their search / Summon effect.")
    if q["conflicts"] > 0.3:
        w.append("Some cards restrict each other (see warnings).")
    mc = q.get("monte_carlo") or {}
    if mc.get("brick_hand", 0) >= 10:
        w.append(f"Brick risk: {mc['brick_hand']}% of opening hands hold two high-impact cards without a starter.")
    return {"strengths": s, "weaknesses": w}
