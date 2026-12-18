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
