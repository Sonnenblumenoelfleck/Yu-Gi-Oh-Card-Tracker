# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Random-legal-move responder for engine stress tests (not an AI opponent)."""
from __future__ import annotations

import random
from typing import Any, Dict


def random_choice(p: Dict[str, Any], rng: random.Random, actions_this_turn: int) -> Dict[str, Any]:
    t = p["type"]
    if t == "idle":
        opts = []
        if actions_this_turn < 15:
            for key, action in (("summonable", "summon"), ("spsummonable", "spsummon"), ("activatable", "activate"),
                                ("ssetable", "sset"), ("msetable", "mset")):
                opts += [(action, i) for i in range(len(p[key]))]
        if opts and rng.random() < 0.85:
            a, i = rng.choice(opts)
            return {"action": a, "index": i}
        if p["can_battle"] and rng.random() < 0.7:
            return {"action": "battle"}
        from src.services.duel.ai import leave_idle
        return leave_idle(p)
    if t == "battle":
        if p["attackable"] and actions_this_turn < 12 and rng.random() < 0.85:
            return {"action": "attack", "index": rng.randrange(len(p["attackable"]))}
        if p["activatable"] and rng.random() < 0.3:
            return {"action": "activate", "index": rng.randrange(len(p["activatable"]))}
        if p["can_main2"] and rng.random() < 0.5:
            return {"action": "main2"}
        from src.services.duel.ai import leave_battle
        return leave_battle(p)
    if t in ("effect_yn", "yes_no"):
        return {"yes": rng.random() < 0.8}
    if t == "option":
        return {"index": rng.randrange(len(p["options"]))}
    if t == "select_card":
        n = len(p["cards"])
        lo = max(p["min"], 1 if not p["cancelable"] else p["min"])
        k = rng.randint(min(lo, n), min(max(lo, p["max"]), n))
        return {"indices": rng.sample(range(n), k)}
    if t == "select_tribute":
        order = list(range(len(p["cards"])))
        rng.shuffle(order)
        tot, out = 0, []
        for i in order:
            if tot >= p["min"]:
                break
            out.append(i)
            tot += max(1, p["cards"][i]["release_param"])
        return {"indices": out}
    if t == "select_chain":
        if not p["chains"]:
            return {"pass": True}
        if p["forced"]:
            return {"index": rng.randrange(len(p["chains"]))}
        return {"index": rng.randrange(len(p["chains"]))} if rng.random() < 0.5 else {"pass": True}
    if t in ("select_place", "select_disfield"):
        return {"places": rng.sample(p["places"], max(1, p["count"]))}
    if t == "select_position":
        return {"position": rng.choice([b for b in (1, 2, 4, 8) if p["positions"] & b])}
    if t in ("sort_chain", "sort_card"):
        return {"default": True}
    if t == "select_counter":
        left, out = p["count"], []
        for c in p["cards"]:
            take = min(left, c["counters"])
            out.append(take)
            left -= take
        return {"counts": out}
    if t == "select_sum":
        from src.services.duel.ai import solve_sum
        picked = solve_sum([m["param"] for m in p["must"]], [c["param"] for c in p["cards"]], p["acc"], p["exact"],
                           p["min"], p["max"])
        return {"indices": picked or []}
    if t == "select_unselect":
        if p["finishable"] and (rng.random() < 0.5 or not p["cards"]):
            return {"finish": True}
        if p["cards"]:
            return {"index": rng.randrange(len(p["cards"]))}
        return {"cancel": True} if p["cancelable"] else {"index": 0}
    if t in ("announce_race", "announce_attrib"):
        bits = [1 << b for b in range(64) if p["available"] & (1 << b)]
        return {"value": sum(rng.sample(bits, p["count"]))}
    if t == "announce_card":
        return {"code": 89631139}
    if t == "announce_number":
        return {"index": rng.randrange(len(p["numbers"]))}
    if t == "rps":
        return {"value": rng.choice((1, 2, 3))}
    raise AssertionError(f"unhandled prompt {t}")
