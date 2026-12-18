"""Deck Analysis: composition, heuristic roles, potential problems and replacement suggestions.

All classifications are heuristics derived from parsed card text (labelled as such in
the UI). Probabilities are exact hypergeometric values *for the heuristic
classification*: "P(at least one starter in the opening hand)" is only as good as the
starter classification itself. Nothing here modifies a deck.
"""
from __future__ import annotations

from math import comb
from typing import Any, Dict, Iterable, List, Optional, Sequence

import numpy as np

from . import vocab as V
from .index import AdvisorIndex
from .recommender import DEFAULT_WEIGHTS, MODES, DeckProfile, Options, Recommender, _card_list

ROLE_LABELS = {
    "starter": "Starters", "extender": "Extenders", "searcher": "Searchers", "deck_access": "Deck access",
    "boss": "Boss monsters", "interruption": "Interruption", "removal": "Removal", "protection": "Protection",
    "graveyard": "Graveyard support", "draw": "Draw", "hand_trap": "Hand traps", "tribute": "Tribute monsters",
    "field": "Field Spells",
}


def p_at_least(deck_size: int, hits: int, hand: int = 5, k: int = 1) -> float:
    if deck_size <= 0 or hits <= 0:
        return 0.0
    hand = min(hand, deck_size)
    total = comb(deck_size, hand)
    miss = sum(comb(hits, i) * comb(deck_size - hits, hand - i) for i in range(0, min(k, hits + 1)))
    return max(0.0, 1.0 - miss / total)


def _ids(prof: DeckProfile, idxs: Iterable[int]) -> List[int]:
    return [prof.deck_id(i) for i in dict.fromkeys(idxs)]


def contributions(rec: Recommender, prof: DeckProfile, opts: Options) -> Dict[int, float]:
    """Leave-one-out synergy of every distinct Main/Extra Deck card with the rest of the deck."""
    mode = MODES.get(opts.mode, MODES["balanced"])
    weights = {k: DEFAULT_WEIGHTS[k] * mode["mult"].get(k, 1.0) * opts.weights.get(k, 1.0) for k in DEFAULT_WEIGHTS}
    out: Dict[int, float] = {}
    for i in prof.idx.tolist():
        r = rec.score_card(i, prof, weights, mode.get("prior", 0.5), Options(), exclude_self=True)
        out[i] = r.score if r else 0.0
    return out


def analyse_deck(rec: Recommender, main: Sequence[int], extra: Sequence[int], side: Sequence[int] = (),
                 opts: Optional[Options] = None, recommendations: Optional[List[Any]] = None) -> Dict[str, Any]:
    opts = opts or Options()
    ix: AdvisorIndex = rec.ix
    prof = DeckProfile(ix, main, extra, side)
    main_n = len(main)
    report: Dict[str, Any] = {"sizes": {"main": main_n, "extra": len(extra), "side": len(side)}, "notes": []}
    notes: List[Dict[str, Any]] = report["notes"]
    if main_n and main_n < 40:
        notes.append({"level": "error", "text": [f"Main Deck has {main_n} cards; at least 40 are required."]})
    if main_n > 60:
        notes.append({"level": "error", "text": [f"Main Deck has {main_n} cards; at most 60 are allowed."]})
    if len(extra) > 15 or len(side) > 15:
        notes.append({"level": "error", "text": ["Extra and Side Deck may hold at most 15 cards each."]})
    if main_n > 45:
        notes.append({"level": "info", "text": [f"{main_n} cards: each specific card is less likely to be drawn than "
                                                "in a 40-card deck (heuristic remark, not a rule)."]})
    if prof.unknown:
        notes.append({"level": "warning", "text": [f"{len(prof.unknown)} card(s) are not in the advisor index and "
                                                   "were ignored."]})
    zone = prof.zone_copies["main"]
    mon = sum(n for i, n in zone.items() if ix.kind[i] & V.MONSTER)
    spl = sum(n for i, n in zone.items() if ix.kind[i] & V.SPELL)
    trp = sum(n for i, n in zone.items() if ix.kind[i] & V.TRAP)
    report["distribution"] = {"monsters": mon, "spells": spl, "traps": trp, "extra_space": max(0, 15 - len(extra))}
    report["archetypes"] = [{"name": ix.arch_names[a], "share": round(prof.arch_share.get(a, 0) * 100),
                             "cards": prof.arch_distinct.get(a, 0)}
                            for a in prof.main_archetypes + prof.secondary_archetypes]
    # roles
    roles: Dict[str, Dict[str, Any]] = {}
    for role, label in ROLE_LABELS.items():
        cards = [i for i, r in prof.roles.items() if role in r and (zone.get(i) or prof.zone_copies["extra"].get(i))]
        copies = sum(zone.get(i, 0) or prof.zone_copies["extra"].get(i, 0) for i in cards)
        if cards:
            roles[role] = {"label": label, "copies": copies, "cards": _ids(prof, cards)}
    report["roles"] = roles
    starters_main = sum(zone.get(i, 0) for i, r in prof.roles.items() if "starter" in r)
    inter_main = sum(zone.get(i, 0) for i, r in prof.roles.items() if "interruption" in r)
    report["probabilities"] = {
        "starter_5": round(p_at_least(main_n, starters_main, 5) * 100, 1),
        "starter_6": round(p_at_least(main_n, starters_main, 6) * 100, 1),
        "interruption_5": round(p_at_least(main_n, inter_main, 5) * 100, 1),
        "two_starters_5": round(p_at_least(main_n, starters_main, 5, 2) * 100, 1),
        "starters": starters_main, "interruptions": inter_main,
        "note": "Exact hypergeometric probabilities for the heuristic role classification.",
    }
    # potential problems
    problems: List[Dict[str, Any]] = []
    deck_arr = prof.idx
    for i in prof.idx.tolist():
        if not zone.get(i):
            continue
        rows = ix.card_actions[i].tolist()
        for r in rows:
            code = int(ix.a_code[r])
            if code not in (V.A_SEARCH, V.A_RECRUIT, V.A_PLACE, V.A_FUSION, V.A_RITUAL, V.A_SYNCHRO, V.A_XYZ,
                            V.A_LINK):
                continue
            p = ix.preds[int(ix.a_pred[r])]
            if p[0] == "self" or (p[0] == "p" and not any(p[1:12])):
                continue
            others = deck_arr[deck_arr != i]
            hits = others[ix.match_idx(p, others)]
            if code in (V.A_SEARCH, V.A_RECRUIT, V.A_PLACE):
                hits = hits[~ix.is_extra[hits]]
            if hits.size == 0 and zone.get(i, 0) >= 2 and ix.match_idx(p, np.asarray([i]))[0]:
                continue   # searches / Summons another copy of itself (e.g. "add 1 'Volcanic Shell'")
            if hits.size == 0:
                what = {V.A_FUSION: "Fusion", V.A_RITUAL: "Ritual", V.A_SYNCHRO: "Synchro", V.A_XYZ: "Xyz",
                        V.A_LINK: "Link"}.get(code)
                text = (f"has no {what} Monster it can Summon in your deck." if what else
                        "has no cards in your deck its search / Summon effect can pick.")
                problems.append({"kind": "no_targets", "card": prof.deck_id(i), "text": [{"card": prof.deck_id(i)},
                                                                                       " " + text]})
                break
        r = prof.roles.get(i, set())
        if "tribute" in r and int(ix.level[i]) >= 7:
            problems.append({"kind": "brick", "card": prof.deck_id(i),
                             "text": [{"card": prof.deck_id(i)}, " needs a Tribute Summon of 2 monsters; it can be "
                                      "a dead card in the opening hand (heuristic)."]})
        if ix.kind[i] & V.RITUAL and ix.kind[i] & V.MONSTER and not any(
                V.A_RITUAL in prof.codes_by_card.get(j, set()) for j in prof.idx.tolist()):
            problems.append({"kind": "brick", "card": prof.deck_id(i),
                             "text": [{"card": prof.deck_id(i)}, " is a Ritual Monster but the deck has no Ritual "
                                      "Spell for it."]})
    fields = [i for i in zone if ix.kind[i] & V.S_FIELD]
    if sum(zone[i] for i in fields) > 3 and len(fields) > 1:
        problems.append({"kind": "redundant", "text": ["Several different Field Spells (", *_card_list(
            _ids(prof, fields), 3), "): only one can be active at a time."]})
    # restrictions inside the deck
    for i in prof.idx.tolist():
        for w in rec._conflicts(i, prof, prof.idx[prof.idx != i]):
            if w.kind == "restriction":
                problems.append({"kind": "conflict", "card": prof.deck_id(i), "text": [{"card": prof.deck_id(i)},
                                                                                     ": "] + w.text,
                                 "temporal": w.temporal})
    # banlist
    counts: Dict[int, int] = {}
    for i, n in prof.copies.items():
        counts[i] = counts.get(i, 0) + n
    for i, n in prof.zone_copies["side"].items():
        counts[i] = counts.get(i, 0) + n
    for i, n in counts.items():
        status = opts.banlist.get(str(int(ix.ids[i])), "") if not opts.genesys else ""
        limit = {"Forbidden": 0, "Banned": 0, "Limited": 1, "Semi-Limited": 2}.get(status, 3)
        if n > limit:
            problems.append({"kind": "banlist", "card": prof.deck_id(i),
                             "text": [{"card": prof.deck_id(i)}, f": {n} copies, but {status or 'the limit'} allows "
                                                                 f"{limit}."]})
    report["problems"] = problems
    report["strategies"] = None  # filled by the service from the recommendation profile
    # replacements
    contrib = contributions(rec, prof, opts)
    report["contributions"] = {prof.deck_id(i): round(v, 1) for i, v in contrib.items()}
    weak = sorted((v, i) for i, v in contrib.items() if zone.get(i) and not (
        prof.roles.get(i, set()) & {"starter", "interruption", "hand_trap", "draw", "searcher", "removal"}) and v < 30)
    swaps: List[Dict[str, Any]] = []
    adds = [r for r in (recommendations or []) if r.placement == "main" and not r.warnings and r.score >= 40]
    used = set()
    for v, i in weak[:5]:
        add = next((r for r in adds if r.card_id not in used), None)
        if add is None:
            break
        used.add(add.card_id)
        swaps.append({
            "remove": prof.deck_id(i), "remove_score": round(v, 1), "add": add.card_id, "add_score": round(add.score, 1),
            "copies": min(zone.get(i, 1), max(1, add.max_copies)),
            "text": [{"card": prof.deck_id(i)}, f" shows little synergy with the rest of the deck ({round(v)}/100). ",
                     {"card": add.card_id}, f" scores {round(add.score)}/100 for this deck."],
        })
    report["swaps"] = swaps
    return report


def compare(rec: Recommender, before: Dict[str, Sequence[int]], after: Dict[str, Sequence[int]],
            opts: Optional[Options] = None) -> Dict[str, Any]:
    """Before/after metrics for a proposed change (nothing is modified)."""
    out = {}
    for label, deck in (("before", before), ("after", after)):
        prof = DeckProfile(rec.ix, deck.get("main", []), deck.get("extra", []), deck.get("side", []))
        zone = prof.zone_copies["main"]
        main_n = len(deck.get("main", []))
        starters = sum(zone.get(i, 0) for i, r in prof.roles.items() if "starter" in r)
        inter = sum(zone.get(i, 0) for i, r in prof.roles.items() if "interruption" in r)
        contrib = contributions(rec, prof, opts or Options())
        weights = [(contrib.get(i, 0), n) for i, n in prof.copies.items()]
        tot = sum(n for _, n in weights)
        out[label] = {
            "main": main_n, "extra": len(deck.get("extra", [])),
            "starters": starters, "interruptions": inter,
            "starter_5": round(p_at_least(main_n, starters, 5) * 100, 1),
            "interruption_5": round(p_at_least(main_n, inter, 5) * 100, 1),
            "synergy": round(sum(v * n for v, n in weights) / tot, 1) if tot else 0.0,
        }
    return out


def engine_metrics(hands: List[Dict[str, Any]], starters: Iterable[int]) -> Dict[str, Any]:
    """Summarise engine-reported opening hands (measured, not heuristic)."""
    starters = set(int(s) for s in starters)
    n = len(hands)
    if not n:
        return {"hands": 0}
    any_play = starter_play = only_set = 0
    plays = []
    drawn: Dict[int, int] = {}
    usable: Dict[int, int] = {}
    for h in hands:
        legal = set(h["activatable"]) | set(h["spsummonable"]) | set(h["summonable"])
        for c in set(h["hand"]):
            drawn[c] = drawn.get(c, 0) + 1
            if c in legal or c in set(h.get("ssetable") or []):
                usable[c] = usable.get(c, 0) + 1
        if legal:
            any_play += 1
        else:
            only_set += 1
        if legal & starters:
            starter_play += 1
        plays.append(len(legal))
    never = sorted(c for c, k in drawn.items() if k >= 3 and usable.get(c, 0) == 0)
    return {"hands": n, "any_legal_play": round(any_play * 100 / n, 1),
            "starter_legal_play": round(starter_play * 100 / n, 1),
            "no_legal_play": round(only_set * 100 / n, 1), "avg_legal_cards": round(float(np.mean(plays)), 2),
            "never_playable": never}
