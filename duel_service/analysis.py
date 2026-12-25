# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Engine-measured opening hands (used by the Deck Advisor's optional analysis).

For each seed a duel is started with the given deck for both players (decks are
shuffled from the seed exactly like normal duels), the engine is run until the first
player's first Main Phase decision, and the hand plus the engine's list of *legal*
actions is reported. No decision is made for the player and no AI is involved: the
result only says what the rules engine allows from that opening hand.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from . import constants as K
from .duel import DuelError, DuelRunner

MAX_SEEDS = 400
MAX_CHAIN_PASSES = 20


def opening_hands(lib, cards, scripts, strings, deck: Dict[str, List[int]], seeds: List[int],
                  flags: Optional[int] = None, hand: int = 5) -> Dict[str, Any]:
    if not isinstance(seeds, list) or not seeds:
        raise DuelError("bad_config", "seeds are required")
    seeds = [int(s) & 0xFFFFFFFF for s in seeds[:MAX_SEEDS]]
    main = [int(c) for c in deck.get("main", [])]
    extra = [int(c) for c in deck.get("extra", [])]
    if not 20 <= len(main) <= 60 or len(extra) > 15:
        raise DuelError("bad_deck", "deck size out of range for opening-hand analysis")
    out: List[Dict[str, Any]] = []
    undetermined = 0
    for s in seeds:
        config = {"decks": [{"main": main, "extra": extra}, {"main": main, "extra": extra}],
                  "seed": [s, s ^ 0x9E3779B9, (s * 2654435761) & 0xFFFFFFFF, 0x0DDBA11],
                  "flags": int(flags if flags is not None else K.DUEL_MODE_MR5), "hand": int(hand)}
        runner = DuelRunner(lib, cards, scripts, config, strings)
        try:
            runner.advance()
            passes = 0
            while runner.result is None and runner.prompt is not None:
                p = runner.prompt
                if p["type"] == "idle" and p.get("player") == 0:
                    break
                if p["type"] == "select_chain" and not p.get("forced") and passes < MAX_CHAIN_PASSES:
                    passes += 1
                    runner.respond(p["seq"], {"pass": True})
                    continue
                p = None
                break
            prompt = runner.prompt
            if prompt is None or prompt.get("type") != "idle" or prompt.get("player") != 0:
                undetermined += 1
                continue
            snap = runner.snapshot()
            hand_codes = [c["code"] for c in snap["players"][0]["hand"] if c]
            out.append({
                "seed": s,
                "hand": hand_codes,
                "summonable": sorted({c["code"] for c in prompt.get("summonable", [])}),
                "spsummonable": sorted({c["code"] for c in prompt.get("spsummonable", [])}),
                "activatable": sorted({c["code"] for c in prompt.get("activatable", [])}),
                "ssetable": sorted({c["code"] for c in prompt.get("ssetable", [])}),
            })
        finally:
            runner.close()
    return {"hands": out, "undetermined": undetermined}


# ---------------------------------------------------------------------------- multi-step lines
# Bounded exploration of the first player's turn with the real engine. Duels cannot be
# cloned, so a line is its list of raw responses and every branch is a deterministic replay
# of that prefix from the same seed. Only the player's own Main Phase decisions branch (beam
# search); targets, zones and positions follow a fixed policy; the opponent either never
# responds ("passive") or holds hand traps and uses the first available response
# ("interrupt"), at most ``interrupts`` times. Everything reported is a legal line the
# engine executed, not an estimate.

LOCATION_HAND, LOCATION_DECK = K.LOCATION_HAND, K.LOCATION_DECK
MAX_SUB_STEPS = 400
INTERRUPTERS = [14558127, 97268402, 59438930, 73642296]   # Ash Blossom, Effect Veiler, Ghost Ogre, Ghost Belle


def _replay(lib, cards, scripts, strings, config, responses):
    runner = DuelRunner(lib, cards, scripts, config, strings)
    events = list(runner.advance())
    for hexdata in responses:
        if runner.prompt is None:
            break
        events += runner.respond_raw(bytes.fromhex(hexdata))
    return runner, events


def _sub_choice(p: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic answer for every non-branching decision of the exploring player."""
    t = p["type"]
    if t in ("select_place", "select_disfield"):
        return {"places": p["places"][:max(1, p["count"])]}
    if t == "select_position":
        return {"position": next(b for b in (1, 4, 2, 8) if p["positions"] & b)}
    if t in ("effect_yn", "yes_no"):
        return {"yes": True}
    if t == "select_chain":
        return {"index": 0} if p.get("forced") else {"pass": True}
    if t in ("select_card", "select_tribute"):
        return {"indices": list(range(max(1, p.get("min", 1))))}
    if t == "select_sum":
        from .responses import sum_ok
        vals_must = [m["param"] for m in p.get("must", [])]
        cards_ = p["cards"]
        for k in range(1, len(cards_) + 1):           # smallest prefix that reaches the total
            if sum_ok(vals_must + [c["param"] for c in cards_[:k]], p["acc"], p["exact"]):
                return {"indices": list(range(k))}
        return {"indices": list(range(len(cards_)))}
    if t == "select_unselect":
        return {"finish": True} if p.get("finishable") else {"index": 0}
    if t in ("sort_chain", "sort_card"):
        return {"default": True}
    if t == "select_counter":
        counts, need = [], p["count"]
        for c in p["cards"]:
            take = min(c["counters"], need)
            counts.append(take)
            need -= take
        return {"counts": counts}
    if t == "option":
        return {"index": 0}
    if t == "announce_number":
        return {"index": 0}
    if t in ("announce_race", "announce_attrib", "announce_card", "rps"):
        return {"index": 0}
    if t == "battle":
        return {"action": "end"}
    return {"index": 0}


def _opponent_choice(p: Dict[str, Any], mode: str, state: Dict[str, Any]) -> Dict[str, Any]:
    t = p["type"]
    if t == "select_chain":
        if p.get("chains") and (p.get("forced") or (mode == "interrupt" and state["left"] > 0)):
            if not p.get("forced"):
                state["left"] -= 1
                state["used"] += 1
            return {"index": 0}
        return {"pass": True}
    if t == "idle":
        return {"action": "end"}
    return _sub_choice(p)


def _settle(runner, events, mode: str, opp: Dict[str, Any], deadline: float) -> str:
    """Answer everything until the exploring player (0) must make a Main Phase decision.
    Returns "idle", "ended" (turn over / duel over) or "stuck"."""
    for _ in range(MAX_SUB_STEPS):
        if time.perf_counter() > deadline:
            return "stuck"
        p = runner.prompt
        if runner.result is not None or p is None:
            return "ended"
        if runner.turn > 1 or runner.turn_player != 0:
            return "ended"
        if p.get("player") == 0:
            if p["type"] == "idle":
                return "idle"
            choice = _sub_choice(p)
        else:
            choice = _opponent_choice(p, mode, opp)
        try:
            events += runner.respond(p["seq"], choice)
        except DuelError:
            fallback = {"pass": True} if p["type"] == "select_chain" and not p.get("forced") else \
                {"action": "end"} if p["type"] in ("idle", "battle") else {"cancel": True}
            try:
                events += runner.respond(p["seq"], fallback)
            except DuelError:
                return "stuck"
    return "stuck"


def _evaluate(runner, events, interaction: set, payoff: set, weights=None, roles=None) -> Dict[str, Any]:
    snap = runner.snapshot()
    me = snap["players"][0]
    opp_lp = (snap["players"][1] or {}).get("lp", 8000)
    mons = [c for c in me.get("mzone") or [] if c]
    faceup = [c for c in mons if not c.get("pos", 0) & K.POS_FACEDOWN]
    extra = [c for c in faceup if c.get("type", 0) & K.TYPES_EXTRA_DECK]
    boss = [c for c in faceup if c["code"] in payoff or c.get("atk", 0) >= 2500 or c.get("type", 0) & K.TYPES_EXTRA_DECK]
    st = [c for c in (me.get("szone") or [])[:5] if c]
    st_set = [c for c in st if c.get("pos", 0) & K.POS_FACEDOWN]
    hand = [c["code"] for c in me.get("hand") or [] if c]
    searched = sum(1 for e in events if e.get("type") == "move" and e.get("to", {}).get("con") == 0
                   and e["to"].get("loc") == LOCATION_HAND and e.get("from", {}).get("loc") == LOCATION_DECK
                   and not e.get("reason", 0) & K.REASON_DRAW)
    activations = [e["code"] for e in events if e.get("type") == "chaining" and e.get("con") == 0]
    summons = [e["code"] for e in events if e.get("type") in ("summoning", "spsummoning", "flipsummoning")
               and e.get("con") == 0]
    hand_inter = sum(1 for c in hand if c in interaction)
    score = (4.0 * min(2, len(boss)) + 1.5 * len(extra) + 1.0 * len(faceup) + 0.6 * len(st_set) + 0.6 * hand_inter
             + 0.3 * min(len(hand), 5) + 0.5 * min(searched, 4) + 0.2 * min(len(summons), 6)
             + min(max(0, 8000 - opp_lp), 4000) / 1000.0)
    if weights:  # the shared evaluation of duel_service/strategy (the same as the computer opponent's)
        from .strategy.evaluate import evaluate
        score = evaluate(snap, 0, weights, roles or {})
    return {"score": round(score, 2), "boss": [c["code"] for c in boss], "extra_summons": len(extra),
            "monsters": len(faceup), "set_backrow": len(st_set), "hand": len(hand), "hand_interaction": hand_inter,
            "searched": searched, "activations": activations, "summons": summons,
            "field": [c["code"] for c in faceup], "set": [c["code"] for c in st_set],
            "damage": max(0, 8000 - opp_lp)}


def _idle_actions(p: Dict[str, Any], max_branch: int) -> List[Dict[str, Any]]:
    acts: List[Dict[str, Any]] = []
    for key, action in (("activatable", "activate"), ("spsummonable", "spsummon"), ("summonable", "summon"),
                        ("ssetable", "sset"), ("msetable", "mset")):
        seen = set()
        for i, c in enumerate(p.get(key) or []):
            sig = (c.get("code"), c.get("desc"))
            if sig in seen:                        # identical copies: one branch
                continue
            seen.add(sig)
            acts.append({"action": action, "index": i})
    return acts[:max_branch]


def explore_lines(lib, cards, scripts, strings, deck: Dict[str, List[int]], seeds: List[int], *,
                  beam: int = 3, depth: int = 6, max_branch: int = 10, opponent: str = "passive",
                  interrupts: int = 1, interaction=(), payoff=(), flags: Optional[int] = None, hand: int = 5,
                  time_limit: float = 60.0, weights: Optional[Dict[str, float]] = None,
                  roles: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    main = [int(c) for c in deck.get("main", [])]
    extra = [int(c) for c in deck.get("extra", [])]
    if not 20 <= len(main) <= 60 or len(extra) > 15:
        raise DuelError("bad_deck", "deck size out of range for line exploration")
    interaction, payoff = set(int(c) for c in interaction), set(int(c) for c in payoff)
    opp_deck = {"main": (INTERRUPTERS * 10)[:40], "extra": []} if opponent == "interrupt" else \
        {"main": main, "extra": extra}
    t_end = time.perf_counter() + max(1.0, float(time_limit))
    out, undetermined, nodes = [], 0, 0
    for s in [int(x) & 0xFFFFFFFF for x in seeds[:MAX_SEEDS]]:
        if time.perf_counter() > t_end:
            break
        config = {"decks": [{"main": main, "extra": extra}, opp_deck],
                  "seed": [s, s ^ 0x9E3779B9, (s * 2654435761) & 0xFFFFFFFF, 0x0DDBA11],
                  "flags": int(flags if flags is not None else K.DUEL_MODE_MR5), "hand": int(hand)}
        runner, events = _replay(lib, cards, scripts, strings, config, [])
        opp = {"left": int(interrupts), "used": 0}
        status = _settle(runner, events, opponent, opp, t_end)
        if status != "idle":
            runner.close()
            undetermined += 1
            continue
        hand_codes = [c["code"] for c in runner.snapshot()["players"][0]["hand"] if c]
        root = (list(runner.responses), dict(opp))
        start_eval = _evaluate(runner, events, interaction, payoff, weights, roles)
        runner.close()
        beam_lines = [(start_eval["score"], root[0], root[1], start_eval, [])]
        finished = [(start_eval["score"], start_eval, [])]
        for _d in range(depth):
            cand = []
            for score, resp, opp_state, ev, path in beam_lines:
                if time.perf_counter() > t_end:
                    break
                r0, _e = _replay(lib, cards, scripts, strings, config, resp)
                p = r0.prompt
                acts = _idle_actions(p, max_branch) if p and p.get("type") == "idle" and p.get("player") == 0 else []
                names = {("activate", i): c.get("code") for i, c in enumerate(p.get("activatable") or [])} if p else {}
                for key in ("spsummonable", "summonable", "ssetable", "msetable"):
                    for i, c in enumerate((p or {}).get(key) or []):
                        names[(key, i)] = c.get("code")
                r0.close()
                for a in acts:
                    if time.perf_counter() > t_end:
                        break
                    runner, events = _replay(lib, cards, scripts, strings, config, resp)
                    nodes += 1
                    op = dict(opp_state)
                    try:
                        events = list(runner.respond(runner.prompt["seq"], a))
                    except DuelError:
                        runner.close()
                        continue
                    st = _settle(runner, events, opponent, op, t_end)
                    if st == "stuck":
                        runner.close()
                        continue
                    ev2 = _evaluate(runner, events, interaction, payoff, weights, roles)
                    # cumulative counters along the line
                    for k in ("searched",):
                        ev2[k] += ev.get(k, 0)
                    ev2["activations"] = ev.get("activations", []) + ev2["activations"]
                    ev2["summons"] = ev.get("summons", []) + ev2["summons"]
                    key = {"activate": "activate", "spsummon": "spsummonable", "summon": "summonable",
                           "sset": "ssetable", "mset": "msetable"}[a["action"]]
                    code = names.get((key if key != "activate" else "activate", a["index"]))
                    step = {"action": a["action"], "code": code}
                    item = (ev2["score"], list(runner.responses), op, ev2, path + [step])
                    if st == "idle":
                        cand.append(item)
                    finished.append((ev2["score"], ev2, path + [step]))
                    runner.close()
            if not cand:
                break
            cand.sort(key=lambda it: -it[0])
            uniq, seen = [], set()
            for it in cand:
                sig = (tuple(sorted(it[3]["field"])), it[3]["hand"], it[3]["set_backrow"])
                if sig in seen:
                    continue
                seen.add(sig)
                uniq.append(it)
            beam_lines = uniq[:beam]
        finished.sort(key=lambda it: -it[0])
        best_score, best, best_path = finished[0]
        boss_lines = {tuple(sorted(f[1]["boss"])) for f in finished if f[1]["boss"]}
        out.append({"seed": s, "hand": hand_codes, "best": best, "path": best_path,
                    "distinct_boss_endings": len(boss_lines),
                    "interrupted": opponent == "interrupt" and best.get("activations") is not None})
    return {"lines": out, "undetermined": undetermined, "nodes": nodes,
            "opponent": opponent, "beam": beam, "depth": depth}
