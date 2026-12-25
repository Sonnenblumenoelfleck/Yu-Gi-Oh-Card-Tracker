"""Multi-step engine analysis of generated decks (optional; needs the installed duel engine).

The AGPL duel worker explores the first player's turn with a bounded beam search over its own
Main Phase decisions (see duel_service/analysis.explore_lines); this module only sends the
request to that separate process and summarises the measured results. Two opponents are used
on identical seeds: one that never responds, and one holding hand traps that answers the first
response window (recovery after an interruption). Only first turns are explored and the beam is
bounded, so "no line found" means "not found within the budget", not "impossible".
"""
from __future__ import annotations

import time
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

ENGINE_SCORE_WEIGHTS = {"boss_rate": 1.0, "extra_avg": 0.25, "monsters_avg": 0.15, "interaction_avg": 0.15,
                        "searched_avg": 0.1, "recovery_boss_rate": 0.5, "damage_k": 0.0}
# Strategy-specific objectives: what a good first turn means depends on the deck's goal.
GOAL_WEIGHTS = {
    "combo": {"boss_rate": 1.3, "extra_avg": 0.35, "interaction_avg": 0.05},
    "competitive": {"boss_rate": 1.1, "extra_avg": 0.3, "interaction_avg": 0.2, "recovery_boss_rate": 0.7},
    "control": {"boss_rate": 0.4, "extra_avg": 0.1, "interaction_avg": 0.4, "monsters_avg": 0.1},
    "defensive": {"boss_rate": 0.5, "interaction_avg": 0.35, "monsters_avg": 0.25},
    "aggressive": {"boss_rate": 1.0, "monsters_avg": 0.3, "damage_k": 0.15},
    "burn": {"boss_rate": 0.3, "extra_avg": 0.05, "damage_k": 0.5, "interaction_avg": 0.2},
    "consistency": {"boss_rate": 1.0, "recovery_boss_rate": 0.8},
}


def seeds_for(seed: int, hands: int) -> List[int]:
    return [(int(seed) * 1000003 + k * 7919 + 17) & 0xFFFFFFFF for k in range(int(hands))]


async def explore(deck: Dict[str, List[int]], *, hands: int, beam: int, depth: int, seed: int = 1,
                  interaction: Iterable[int] = (), payoff: Iterable[int] = (), time_limit: float = 60.0,
                  opponents=("passive", "interrupt")) -> Dict[str, Any]:
    from src.services.duel.engine_cards import current_bundle
    from src.services.duel.engine_client import DuelWorker, WorkerError
    bundle = current_bundle()
    if not bundle:
        return {"ok": False, "error": "The duel engine is not installed."}
    out: Dict[str, Any] = {"ok": True, "hands": hands, "beam": beam, "depth": depth, "seed": seed}
    seeds = seeds_for(seed, hands)
    per = max(5.0, float(time_limit) / max(1, len(opponents)))
    # The shared evaluation (src/services/strategy): a line is judged as the computer opponent judges a turn.
    from src.services.duel.engine_cards import card_index
    from src.services.strategy.profile import deck_profile
    from src.services.strategy.roles import role_map
    info = card_index(bundle).get
    profile = deck_profile(deck["main"], deck.get("extra") or [], info)
    out["profile"] = profile["profile"]
    for opp in opponents:
        worker = DuelWorker(bundle)
        t0 = time.perf_counter()
        try:
            await worker.start()
            res = await worker.request("explore_lines", timeout=per + 30, deck={
                "main": list(deck["main"]), "extra": list(deck.get("extra") or [])}, seeds=seeds, beam=beam,
                depth=depth, opponent=opp, interrupts=1, interaction=sorted(set(interaction)),
                payoff=sorted(set(payoff)), time_limit=per, weights=profile["weights"],
                roles=role_map(list(deck["main"]) + list(deck.get("extra") or []), info))
        except WorkerError as exc:
            return {"ok": False, "error": f"{exc.code}: {exc}"}
        finally:
            await worker.close()
        res["seconds"] = round(time.perf_counter() - t0, 2)
        out[opp] = res
    return out


def summarize(res: Dict[str, Any], starters: Iterable[int], names=None, goal: str = "balanced") -> Dict[str, Any]:
    """Measured metrics per opponent plus card usage along the best lines."""
    starters = set(int(c) for c in starters)
    names = names or (lambda c: str(c))
    out: Dict[str, Any] = {"measured": True, "hands": res.get("hands"), "beam": res.get("beam"),
                           "depth": res.get("depth"), "scope": "first turn, going first, bounded beam search"}
    usage_drawn: Counter = Counter()
    usage_used: Counter = Counter()
    routes: Counter = Counter()
    for opp in ("passive", "interrupt"):
        r = res.get(opp)
        if not r:
            continue
        lines = r.get("lines") or []
        n = max(1, len(lines))
        m = {
            "hands": len(lines), "undetermined": r.get("undetermined", 0), "seconds": r.get("seconds"),
            "boss_rate": round(sum(1 for line in lines if line["best"]["boss"]) / n, 3),
            "extra_avg": round(sum(line["best"]["extra_summons"] for line in lines) / n, 2),
            "monsters_avg": round(sum(line["best"]["monsters"] for line in lines) / n, 2),
            "interaction_avg": round(sum(line["best"]["set_backrow"] + line["best"]["hand_interaction"]
                                         for line in lines) / n, 2),
            "resources_avg": round(sum(line["best"]["hand"] for line in lines) / n, 2),
            "searched_avg": round(sum(line["best"]["searched"] for line in lines) / n, 2),
            "search_rate": round(sum(1 for line in lines if line["best"]["searched"]) / n, 3),
            "starter_executed_rate": round(sum(
                1 for line in lines if starters & set(line["best"]["activations"] + line["best"]["summons"])) / n, 3),
            "alt_endings_avg": round(sum(line["distinct_boss_endings"] for line in lines) / n, 2),
            "damage_avg": round(sum(line["best"].get("damage", 0) for line in lines) / n, 1),
            "nodes": r.get("nodes"),
        }
        out[opp] = m
        if opp == "passive":
            for line in lines:
                used = set(line["best"]["activations"] + line["best"]["summons"] + line["best"]["field"]
                           + line["best"].get("set", []))
                for c in set(line["hand"]):
                    usage_drawn[c] += 1
                    if c in used:
                        usage_used[c] += 1
                if line["best"]["boss"] and line["path"]:
                    routes[" → ".join(names(s["code"]) for s in line["path"] if s.get("code"))] += 1
    if "passive" in out and "interrupt" in out:
        out["recovery_boss_rate"] = out["interrupt"]["boss_rate"]
        pb = out["passive"]["boss_rate"]
        out["recovery_ratio"] = round(out["interrupt"]["boss_rate"] / pb, 2) if pb else None
    out["card_usage"] = {str(c): {"drawn": usage_drawn[c], "used": usage_used[c]} for c in usage_drawn}
    # per-hand best-line scores on the shared seeds (paired comparisons of two decks)
    out["hand_scores"] = {str(line["seed"]): line["best"]["score"]
                          for line in (res.get("passive") or {}).get("lines") or []}
    out["routes_seen"] = [r for r, _ in routes.most_common(5)]
    out["goal"] = goal
    out["engine_score"] = engine_score(out, goal)
    return out


def engine_score(m: Dict[str, Any], goal: str = "balanced") -> Optional[float]:
    p = m.get("passive")
    if not p:
        return None
    w = dict(ENGINE_SCORE_WEIGHTS)
    w.update(GOAL_WEIGHTS.get(goal, {}))
    s = (w["boss_rate"] * p["boss_rate"] + w["extra_avg"] * p["extra_avg"] + w["monsters_avg"] * p["monsters_avg"]
         + w["interaction_avg"] * p["interaction_avg"] + w["searched_avg"] * p["searched_avg"]
         + w["recovery_boss_rate"] * (m.get("recovery_boss_rate") or 0.0)
         + w["damage_k"] * p.get("damage_avg", 0) / 1000.0)
    return round(s, 3)


def mark_verified_routes(deck: Dict[str, Any], res: Dict[str, Any]) -> int:
    """A static route counts as reproduced when one explored line used all of its cards."""
    lines = (res.get("passive") or {}).get("lines") or []
    used_sets = [set(line["best"]["activations"] + line["best"]["summons"] + line["best"]["field"])
                 for line in lines]
    n = 0
    for r in deck.get("static_routes") or []:
        cards = set(int(c) for c in r["cards"])
        if any(cards <= u for u in used_sets):
            r["verified"] = True
            n += 1
    return n


def dead_in_lines(summary: Dict[str, Any], interaction: Iterable[int], min_drawn: int = 3) -> List[int]:
    """Cards drawn repeatedly but never used by any best line (and not held interaction)."""
    inter = set(int(c) for c in interaction)
    out = []
    for c, u in (summary.get("card_usage") or {}).items():
        if u["drawn"] >= min_drawn and u["used"] == 0 and int(c) not in inter:
            out.append(int(c))
    return sorted(out)


def paired(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, float]:
    """Paired per-hand comparison of deck b against deck a on the same seeds."""
    sa, sb = a.get("hand_scores") or {}, b.get("hand_scores") or {}
    common = [k for k in sa if k in sb]
    if len(common) < 4:
        return {"n": len(common), "mean": 0.0, "se": float("inf"), "t": 0.0}
    d = [sb[k] - sa[k] for k in common]
    mean = sum(d) / len(d)
    var = sum((x - mean) ** 2 for x in d) / (len(d) - 1)
    se = (var / len(d)) ** 0.5 or 1e-9
    return {"n": len(d), "mean": round(mean, 3), "se": round(se, 3), "t": round(mean / se, 2)}
