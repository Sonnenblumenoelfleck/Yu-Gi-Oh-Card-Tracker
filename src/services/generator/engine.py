"""Deck generation pipeline (runs inside the generator worker process).

Request (JSON-compatible dict)::

    {"index_path": ..., "owned": {card_id: eligible copies}, "eligible": [card ids] | null,
     "excluded": {reason: count}, "banlist": {...}, "genesys": false,
     "ownership": "owned" | "suggest_missing", "prices": {card_id: price}, "budget": null,
     "mechanics": {...MechanicRules}, "main_size": 40, "auto_size": false, "side_size": 0,
     "goal": "balanced", "weights": {...}, "archetype": null, "mechanic": null,
     "count": 5, "diversity": "balanced", "effort": "balanced", "time_budget": 20, "seed": 1,
     "simultaneous": false, "release_year": {card_id: year}}

Result: pool analysis, discovered strategies, decks (lists, quality, explanation, allocation)
and timings. Everything is deterministic for a given request and seed.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from src.services.advisor.index import AdvisorIndex
from src.services.advisor import vocab as V
from src.services.advisor.mechanics import CLASS_BITS, CLASS_LABELS, MechanicRules, classes_of, requirement_report
from src.services.advisor.recommender import Options, Recommender

from .optimizer import EFFORT, GOALS, RELEVANCE_LABELS, Builder, Cancelled, Deck, Params, select_diverse
from .quality import deck_quality, explain, strengths_weaknesses
from .relations import POOL_CAP, build_pool, build_relations, reduce_pool
from .strategies import Strategy, discover

Progress = Callable[[str, float, str], None]

STAGES = ["Preparing card pool", "Discovering strategies", "Constructing candidate decks",
          "Optimizing card selections", "Validating decks", "Ranking proposals"]


def _name(ix: AdvisorIndex, cid: int) -> str:
    r = ix.idx(cid)
    return ix.names[r] if r is not None else str(cid)


def _required_bits(rules: MechanicRules) -> int:
    bits = 0
    for mech, state in rules.states.items():
        if state == "required":
            bits |= CLASS_BITS.get(mech, 0)
            if mech == "synchro":
                bits |= V.TUNER
    return bits


def analyze(ix: AdvisorIndex, req: Dict[str, Any], progress: Progress = lambda *a: None,
            cancel: Callable[[], bool] = lambda: False) -> Dict[str, Any]:
    """Step 2: collection analysis (pool, strategies, impossible requirements)."""
    t0 = time.perf_counter()
    rules = MechanicRules.from_dict(req.get("mechanics"))
    progress(STAGES[0], 0.05, "")
    pool = build_pool(ix, {int(k): int(v) for k, v in (req.get("owned") or {}).items()},
                      set(int(c) for c in req["eligible"]) if req.get("eligible") is not None else None,
                      req.get("banlist") or {}, rules.allowed_mask, req.get("ownership") == "any",
                      {int(k): float(v) for k, v in (req.get("prices") or {}).items()}, bool(req.get("genesys")))
    if cancel():
        raise Cancelled()
    full_n = pool.n
    pool, dropped = reduce_pool(pool, int(req.get("pool_cap") or POOL_CAP), req.get("archetype") or None,
                                _required_bits(rules))
    rel = build_relations(pool)
    progress(STAGES[1], 0.2, f"{pool.n} eligible cards")
    strategies = discover(pool, rel, rules, req.get("goal", "balanced"), req.get("archetype"), req.get("mechanic"))
    req_report = requirement_report(rules, ix, pool.idx, pool.avail.astype(np.int32))
    # classification breakdown of excluded owned cards
    owned = {int(k): int(v) for k, v in (req.get("owned") or {}).items()}
    excluded_mech = 0
    forbidden = rules.forbidden_bits()
    for cid in owned:
        r = ix.idx(cid)
        if r is not None and ix.kind[r] & forbidden and ix.kind[r] & 1:
            excluded_mech += 1
    main_copies = int(pool.avail[~pool.is_extra].sum())
    out = {
        "pool": {"cards": pool.n, "eligible_cards": full_n, "reduced_by": dropped,
                 "copies": int(pool.avail.sum()), "main_copies": main_copies,
                 "extra_cards": int(pool.is_extra.sum()), "excluded_by_mechanics": excluded_mech,
                 "excluded_other": req.get("excluded") or {}},
        "strategies": [s.as_dict(pool) for s in strategies],
        "requirements": req_report,
        "rule_errors": rules.validate(),
        "feasible": sum(1 for s in strategies if s.buildable),
        "enough_for_deck": main_copies >= int(req.get("main_size") or 40),
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }
    return {"analysis": out, "_pool": pool, "_rel": rel, "_strategies": strategies, "_rules": rules}


def generate(ix: AdvisorIndex, req: Dict[str, Any], progress: Progress = lambda *a: None,
             cancel: Callable[[], bool] = lambda: False) -> Dict[str, Any]:
    t0 = time.perf_counter()
    timings: Dict[str, float] = {}
    a = analyze(ix, req, progress, cancel)
    pool, rel, strategies, rules = a["_pool"], a["_rel"], a["_strategies"], a["_rules"]
    analysis = a["analysis"]
    timings["analysis_s"] = round(time.perf_counter() - t0, 3)
    count = max(1, min(int(req.get("count") or 5), 30))
    effort = req.get("effort") or "balanced"
    deadline = time.time() + max(2.0, float(req.get("time_budget") or 30))
    years = req.get("release_year") or {}
    release_year = np.asarray([int(years.get(str(pool.card_id(p)), years.get(pool.card_id(p), 0)) or 0)
                               for p in range(pool.n)], dtype=np.int32) if years else None
    params = Params(main_size=int(req.get("main_size") or 40), auto_size=bool(req.get("auto_size")),
                    rules=rules, goal=req.get("goal") or "balanced", weights=req.get("weights") or {},
                    side_size=int(req.get("side_size") or 0), effort=effort,
                    time_budget=float(req.get("time_budget") or 30), seed=int(req.get("seed") or 1),
                    release_year=release_year,
                    avoid=np.asarray([pool.pos[ix.idx(int(c))] for c in req.get("avoid") or []
                                      if ix.idx(int(c)) in pool.pos], dtype=np.int64))
    notes: List[str] = list(analysis["rule_errors"])
    if analysis["pool"].get("reduced_by"):
        notes.append(f"Large pool: optimised over the {pool.n:,} most connected of "
                     f"{analysis['pool']['eligible_cards']:,} eligible cards (archetype size, card references, "
                     "owned copies; the selected archetype and required mechanics are always kept).")
    for mech, info in analysis["requirements"].items():
        if not info.get("ok"):
            notes.append(f"Required {CLASS_LABELS[mech]}: {info.get('reason')}")
    usable = [s for s in strategies if s.buildable]
    arch = (req.get("archetype") or "").strip()
    if arch:
        ai = ix.arch_index.get(arch)
        arch_rows = set(ix.arch_members[ai].tolist()) if ai is not None else set()

        def share(st: Strategy) -> float:
            mem = st.members or st.core
            return sum(1 for p in mem if int(pool.idx[p]) in arch_rows) / max(1, len(mem))
        usable = [st for st in usable if arch in st.archetypes or share(st) >= 0.6]
        usable.sort(key=lambda st: (arch not in st.archetypes, len(st.archetypes), -st.score))
        if not usable:
            notes.append(f'The selected archetype "{arch}" has too few eligible cards for a deck.')
    if req.get("only_strategy"):
        # variants of one proposal (iterative optimisation): keep the strategy, change the build
        usable = [st for st in usable if st.key == req["only_strategy"]] or usable[:0]
        if not usable:
            notes.append("The strategy of this proposal is no longer available in the pool.")
    if req.get("mechanic"):
        mech_first = [st for st in usable if st.mechanic == req["mechanic"]]
        usable = mech_first + [st for st in usable if st not in mech_first]
    if not usable and pool.n:
        # no named strategy: still try a generic "best of the collection" deck
        usable = [Strategy("generic", "Best of the collection", "theme",
                           np.argsort(-rel.degree).tolist()[:12], 0.1, True, ["no stronger strategy found"])]
    n_cand = max(count, int(round(count * EFFORT.get(effort, EFFORT["balanced"])["seeds"])))
    builder = Builder(pool, rel, params, cancel)
    # A strategy must be able to meet the required mechanics with its own eligible cards
    # (core, support, generic, filler) - never by borrowing another engine.
    if rules.required() and usable:
        feasible, dropped = [], []
        for st in usable:
            builder.obj.set_strategy(st.members or st.core, st.archetypes if st.kind == "mixed" else None, st.kind)
            ok_rows = pool.idx[builder.obj.allowed]
            rep = requirement_report(rules, ix, ok_rows, pool.avail[builder.obj.allowed].astype(np.int32))
            bad = [m for m, info in rep.items() if not info.get("ok")]
            if bad:
                dropped.append(f'{st.name}: cannot meet required {", ".join(CLASS_LABELS[m] for m in bad)} '
                               "with its own cards")
            else:
                feasible.append(st)
        if feasible:
            usable = feasible
        if dropped:
            notes.append("Strategies skipped because of required mechanics: " + "; ".join(dropped[:4]) +
                         ("…" if len(dropped) > 4 else ""))
    cap = pool.avail.astype(np.int16).copy()
    decks: List[Deck] = []
    progress(STAGES[2], 0.3, f"{len(usable)} buildable strategies")
    simultaneous = bool(req.get("simultaneous"))
    chosen: List[Deck] = []
    diversity_notes: List[str] = []
    try:
        if not simultaneous:
            plan = list(usable[:n_cand])
            if req.get("diversity") == "variants" or (arch and len(plan) < count):
                # optimised variants: same strategy, different seeded core subsets
                rng = np.random.default_rng(params.seed)
                base = list(plan[:2])
                for v in range(count * 2):
                    if not base:
                        break
                    st = base[v % len(base)]
                    core = list(st.core)
                    keep = [p for p in core if rng.random() > 0.35] or core[:4]
                    plan.append(Strategy(st.key + f"#v{v + 1}", st.name + f" (variant {v + 1})", st.kind, keep,
                                         st.score * 0.99, True, st.reasons, st.metrics, st.missing, st.mechanic,
                                         st.archetypes, st.members))
            for i, s in enumerate(plan):
                if time.time() > deadline:
                    notes.append("Time budget reached; fewer candidate strategies were explored.")
                    break
                progress(STAGES[3], 0.3 + 0.5 * i / max(1, len(plan)), s.name)
                decks.append(builder.build(s, cap, deadline))
            chosen, diversity_notes = select_diverse(decks, count, req.get("diversity") or "balanced")
        else:
            remaining = list(usable[:n_cand])
            for round_no in range(count):
                if not remaining or time.time() > deadline:
                    break
                progress(STAGES[3], 0.3 + 0.5 * round_no / count, f"allocating deck {round_no + 1}")
                built = [builder.build(s, cap, deadline) for s in remaining[: max(3, count)]]
                built = [d for d in built if int(d.x.sum()) >= params.main_size or not chosen]
                pick, _ = select_diverse(built + chosen, len(chosen) + 1, req.get("diversity") or "balanced")
                new = [d for d in pick if all(d is not c for c in chosen)]
                if not new:
                    diversity_notes.append(f"Only {len(chosen)} deck(s) can be built at the same time from this "
                                           "inventory without exceeding owned copies.")
                    break
                d = new[0]
                chosen.append(d)
                cap = cap - d.x - d.xe - d.xs
                remaining = [s for s in remaining if s is not d.strategy]
                if int(cap[~pool.is_extra].sum()) < params.main_size:
                    diversity_notes.append("The remaining inventory is not enough for another complete deck.")
                    break
    except Cancelled:
        return {"cancelled": True, "analysis": analysis, "timings": timings}
    timings["construction_s"] = round(time.perf_counter() - t0 - timings["analysis_s"], 3)
    progress(STAGES[4], 0.85, "")
    rec = Recommender(ix)
    obj = builder.obj
    results = []
    used_total = np.zeros(pool.n, dtype=np.int32)
    for k, d in enumerate(chosen):
        if cancel():
            return {"cancelled": True, "analysis": analysis, "timings": timings}
        q = deck_quality(pool, rel, obj, d)
        ex = explain(pool, rel, d, rec)
        used_total += d.x + d.xe + d.xs
        results.append(_deck_result(ix, pool, d, q, ex, k, rules, params.goal))
    progress(STAGES[5], 0.95, "")
    if req.get("ownership") == "suggest_missing" and req.get("upgrade_pool") is not None:
        pass  # handled by the service with a separate request (see upgrade())
    alloc = None
    if simultaneous:
        alloc = {"decks": len(results), "over_allocated": [pool.card_id(p) for p in
                                                            np.flatnonzero(used_total > pool.avail).tolist()],
                 "usage": [{"card_id": pool.card_id(p), "used": int(used_total[p]), "owned": int(pool.avail[p])}
                           for p in np.flatnonzero(used_total > 0).tolist()]}
    results.sort(key=lambda r: -r["quality"]["quality"])
    timings["total_s"] = round(time.perf_counter() - t0, 3)
    return {"analysis": analysis, "decks": results, "notes": notes + diversity_notes, "allocation": alloc,
            "timings": timings, "candidates_built": len(decks) if not simultaneous else len(chosen)}


def _deck_result(ix: AdvisorIndex, pool, d: Deck, q, ex, k: int, rules: MechanicRules,
                 goal: str = "balanced") -> Dict[str, Any]:
    main = d.card_list(pool, "main")
    extra = d.card_list(pool, "extra")
    side = d.card_list(pool, "side")
    s = d.strategy
    archs: Dict[str, int] = {}
    for cid in main + extra:
        r = ix.idx(cid)
        for a in ix.archetypes_of(r):
            archs[a] = archs.get(a, 0) + 1
    top_arch = sorted(archs.items(), key=lambda kv: -kv[1])
    primary = top_arch[0][0] if top_arch and top_arch[0][1] >= 6 else None
    secondary = [a for a, n in top_arch[1:4] if n >= 4 and a != primary]
    boss = (ex["narrative"]["bosses"] or [None])[0]
    if primary:
        name = f"{primary}" + (f" / {secondary[0]}" if secondary else "")
    else:
        name = s.name if s else "Generated deck"
    if boss:
        name += f" – {_name(ix, boss)}"
    mechanics = sorted({c for cid in main + extra for c in classes_of(int(ix.kind[ix.idx(cid)]))})
    owned_missing = []
    for p in np.flatnonzero((d.x + d.xe + d.xs) > 0).tolist():
        need = int(d.x[p] + d.xe[p] + d.xs[p])
        if need > int(pool.owned[p]):
            owned_missing.append({"card_id": pool.card_id(p), "missing": need - int(pool.owned[p]),
                                  "price": None if np.isnan(pool.price[p]) else float(pool.price[p])})
    sw = strengths_weaknesses(q)
    return {
        "id": f"gen-{k + 1}", "name": name, "strategy": s.name if s else None, "strategy_key": s.key if s else None,
        "strategy_kind": s.kind if s else None, "primary_archetype": primary, "secondary": secondary,
        "main": main, "extra": extra, "side": side, "sizes": {"main": len(main), "extra": len(extra),
                                                              "side": len(side)},
        "mechanics": mechanics, "quality": q, "explanation": ex, "strengths": sw["strengths"],
        "weaknesses": sw["weaknesses"] + [f"Required {m} not meaningfully supported." for m in d.unmet] + d.notes,
        "composition": _composition(d),
        "card_relevance": ({str(pool.card_id(p)): RELEVANCE_LABELS.get(int(d.relevance[p]), "other")
                            for p in np.flatnonzero((d.x + d.xe) > 0).tolist()} if d.relevance is not None else {}),
        "engine_graph": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in (d.engine or {}).items()
                         if k != "route_paths"},
        "static_routes": [{"cards": [pool.card_id(p) for p in path],
                           "text": " → ".join(_name(ix, pool.card_id(p)) for p in path),
                           "verified": False} for path in (d.engine or {}).get("route_paths", [])],
        "incomplete": d.incomplete, "unmet_requirements": d.unmet, "missing": owned_missing,
        "score": round(d.score, 4), "goal": GOALS.get(goal, {}).get("label"), "goal_key": goal,
    }


def _composition(d: Deck) -> Dict[str, int]:
    """Main + Extra copies by relevance to the strategy (core, support, generic interaction, filler)."""
    if d.relevance is None:
        return {}
    out: Dict[str, int] = {}
    for p in np.flatnonzero((d.x + d.xe) > 0).tolist():
        label = RELEVANCE_LABELS.get(int(d.relevance[p]), "other")
        out[label] = out.get(label, 0) + int(d.x[p] + d.xe[p])
    return out


def upgrade(ix: AdvisorIndex, req: Dict[str, Any], deck: Dict[str, Any], cancel=lambda: False) -> Dict[str, Any]:
    """Suggest additional (unowned) cards that improve an owned deck, within the budget.

    The candidate set is the owned pool plus the Deck Advisor's top recommendations for the
    deck (already filtered by the history rule), so the matrices stay small."""
    rules = MechanicRules.from_dict(req.get("mechanics"))
    rec = Recommender(ix)
    eligible = set(int(c) for c in req["eligible"]) if req.get("eligible") is not None else None
    res = rec.recommend(deck["main"], deck["extra"], [], Options(banlist=req.get("banlist") or {}, limit=150,
                                                                 allowed=eligible))
    owned = {int(k): int(v) for k, v in (req.get("owned") or {}).items()}
    extra_ids = [r.card_id for r in res["recommendations"]]
    pool_owned = dict(owned)
    for cid in extra_ids:
        pool_owned.setdefault(cid, 0)
    keep = set(owned) | set(extra_ids) | set(deck["main"]) | set(deck["extra"])
    pool = build_pool(ix, {c: max(1, pool_owned.get(c, 0)) for c in keep}, eligible, req.get("banlist") or {},
                      rules.allowed_mask, True, {int(k): float(v) for k, v in (req.get("prices") or {}).items()})
    pool, _dropped = reduce_pool(pool, int(req.get("pool_cap") or POOL_CAP),
                                 keep_ids=set(extra_ids) | set(deck["main"]) | set(deck["extra"]))
    for p in range(pool.n):
        pool.owned[p] = min(int(pool.limit[p]), owned.get(pool.card_id(p), 0))
    rel = build_relations(pool)
    params = Params(main_size=len(deck["main"]), rules=rules, goal=req.get("goal") or "balanced",
                    weights={**(req.get("weights") or {}), "cost": 1.0}, effort="balanced", seed=int(req.get("seed") or 1))
    b = Builder(pool, rel, params, cancel)
    x = np.zeros(pool.n, dtype=np.int16)
    xe = np.zeros(pool.n, dtype=np.int16)
    for cid in deck["main"]:
        r = ix.idx(cid)
        if r in pool.pos:
            x[pool.pos[r]] += 1
    for cid in deck["extra"]:
        r = ix.idx(cid)
        if r in pool.pos:
            xe[pool.pos[r]] += 1
    f0, _ = b.obj.evaluate(x, xe)
    cap = pool.limit.astype(np.int16)
    budget = req.get("budget")
    x2 = b._local_search(x.copy(), xe, np.zeros(pool.n, dtype=np.int16), cap, time.time() + 3.0)
    xe2 = b.choose_extra(x2, cap, np.zeros(pool.n, dtype=np.int16))
    f1, _ = b.obj.evaluate(x2, xe2)
    adds, removes = [], []
    spent, unknown, held_back = 0.0, 0, 0
    include_unknown = bool(req.get("include_unknown_price"))
    for p in range(pool.n):
        diff = int(x2[p] + xe2[p]) - int(x[p] + xe[p])
        cid = pool.card_id(p)
        if diff > 0:
            buy = max(0, int(x2[p] + xe2[p]) - int(pool.owned[p]))
            price = None if np.isnan(pool.price[p]) else float(pool.price[p])
            if buy and budget is not None and price is not None and spent + buy * price > float(budget):
                continue
            if buy and budget is not None and price is None and not include_unknown:
                held_back += buy  # an unknown price is not 0: within a budget such a card is not suggested
                continue
            if buy and price is None:
                unknown += buy
            elif buy:
                spent += buy * price
            adds.append({"card_id": cid, "copies": diff, "buy": buy, "price": price})
        elif diff < 0:
            removes.append({"card_id": cid, "copies": -diff})
    return {"improvement": round(f1 - f0, 4), "add": adds, "remove": removes,
            "known_cost": round(spent, 2), "unknown_price_copies": unknown, "unknown_price_held_back": held_back}
