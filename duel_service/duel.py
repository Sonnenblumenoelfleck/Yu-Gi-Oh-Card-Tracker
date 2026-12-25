# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Engine-authoritative duel runner around one native ocgcore duel."""
from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, List, Optional, Sequence

from . import constants as K
from .messages import decode
from .native import DUEL_STATUS_AWAITING, DUEL_STATUS_END, CardDatabase, EngineError, NativeDuel, ScriptStore
from .responses import InvalidChoice, available_places, encode
from .state import build_snapshot

MAX_STEPS_PER_ADVANCE = 20000
MAX_EVENTS_PER_ADVANCE = 20000
MAIN_DECK_LIMITS = (0, 200)   # engine-level sanity limits; format rules are validated by the app
EXTRA_DECK_LIMIT = 100


def _splitmix64(state: int):
    while True:
        state = (state + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
        yield z ^ (z >> 31)


def shuffle_deck(cards: Sequence[int], seed: Sequence[int], team: int) -> List[int]:
    """Deterministic Fisher-Yates shuffle (independent of Python's random module).

    The engine does not shuffle the initial decks itself; hosts must do it. Deriving the
    order from the duel seed keeps replays reproducible.
    """
    mixed = 0
    for i, v in enumerate(list(seed) + [team + 1]):
        mixed ^= (int(v) * (0x100000001B3 + 2 * i)) & 0xFFFFFFFFFFFFFFFF
        mixed = (mixed * 0x9E3779B97F4A7C15 + i) & 0xFFFFFFFFFFFFFFFF
    gen = _splitmix64(mixed)
    out = list(cards)
    for i in range(len(out) - 1, 0, -1):
        j = next(gen) % (i + 1)
        out[i], out[j] = out[j], out[i]
    return out


class DuelError(RuntimeError):
    def __init__(self, code: str, message: str, **extra: Any):
        super().__init__(message)
        self.code, self.extra = code, extra


def _is_private_location(ref: Dict[str, Any]) -> bool:
    loc, pos = ref.get("loc", 0), ref.get("pos", 0)
    if loc & (K.LOCATION_DECK | K.LOCATION_HAND | K.LOCATION_EXTRA):
        return not (pos & K.POS_FACEUP)
    if loc & (K.LOCATION_ONFIELD | K.LOCATION_REMOVED):
        return bool(pos & K.POS_FACEDOWN)
    return False


class DuelRunner:
    def __init__(self, lib, cards: CardDatabase, scripts: ScriptStore, config: Dict[str, Any],
                 system_strings: Optional[Dict[int, str]] = None):
        self.cards, self.config = cards, config
        self.system_strings = system_strings or {}
        self.turn = 0
        self.turn_player = 0
        self.phase = 0
        self.result: Optional[Dict[str, Any]] = None
        self.prompt: Optional[Dict[str, Any]] = None
        self.prompt_seq = 0
        self.responses: List[str] = []
        self.hints: Dict[int, int] = {}
        self.diagnostics: List[str] = []
        self.started_at = time.time()
        self.engine_ms = 0.0
        decks = config.get("decks")
        if not isinstance(decks, list) or len(decks) != 2:
            raise DuelError("bad_config", "two decks are required")
        missing = []
        for team, deck in enumerate(decks):
            main, extra = list(deck.get("main", [])), list(deck.get("extra", []))
            if not MAIN_DECK_LIMITS[0] <= len(main) <= MAIN_DECK_LIMITS[1] or len(extra) > EXTRA_DECK_LIMIT:
                raise DuelError("bad_deck", f"deck {team + 1} size out of engine limits")
            for code in main + extra:
                if not isinstance(code, int) or cards.get(code) is None:
                    missing.append(code)
        if missing:
            raise DuelError("unknown_cards", "cards unknown to the duel database", cards=sorted(set(map(str, missing))))
        seed = config.get("seed")
        if not (isinstance(seed, list) and len(seed) == 4):
            raise DuelError("bad_config", "seed must be a list of four integers")
        lp = int(config.get("lp", 8000))
        lps = config.get("lps")  # per player (planning from a position, duel_service.strategy); else ``lp`` for both
        if lps is not None and not (isinstance(lps, list) and len(lps) == 2 and all(isinstance(v, int) and 0 < v <= 10 ** 6 for v in lps)):
            raise DuelError("bad_config", "lps must be two positive integers")
        hand = int(config.get("hand", 5))
        draw = int(config.get("draw", 1))
        try:
            self.native = NativeDuel(lib, cards, scripts, seed=seed, flags=int(config.get("flags", K.DUEL_MODE_MR5)),
                                     lp=tuple(lps) if lps else (lp, lp), hand=(hand, hand), draw=(draw, draw))
        except EngineError as exc:
            raise DuelError("engine_init", str(exc)) from exc
        pseudo = bool(int(config.get("flags", K.DUEL_MODE_MR5)) & K.DUEL_PSEUDO_SHUFFLE)
        for team, deck in enumerate(decks):
            main = list(deck.get("main", []))
            if not pseudo:
                main = shuffle_deck(main, seed, team)
            for code in main:
                self.native.new_card(team, code, K.LOCATION_DECK)
            for code in deck.get("extra", []):
                self.native.new_card(team, code, K.LOCATION_EXTRA)
        for placement in self._validated_setup(config.get("setup") or []):
            self.native.new_card(*placement)
        self.native.start()

    SETUP_LOCATIONS = {"hand": K.LOCATION_HAND, "mzone": K.LOCATION_MZONE, "szone": K.LOCATION_SZONE,
                       "grave": K.LOCATION_GRAVE, "removed": K.LOCATION_REMOVED, "deck": K.LOCATION_DECK,
                       "extra": K.LOCATION_EXTRA}

    def _validated_setup(self, setup) -> List[tuple]:
        """Puzzle-style placements (solo practice / tests only; the app never allows them in PvP)."""
        out = []
        if not isinstance(setup, list) or len(setup) > 120:
            raise DuelError("bad_setup", "setup must be a list of at most 120 placements")
        for item in setup:
            try:
                team, code = int(item["player"]), int(item["code"])
                loc = self.SETUP_LOCATIONS[item["location"]]
                seq = int(item.get("seq", 0))
                pos = int(item.get("pos", K.POS_FACEUP_ATTACK if loc & K.LOCATION_ONFIELD else K.POS_FACEDOWN_DEFENSE))
            except (KeyError, TypeError, ValueError) as exc:
                raise DuelError("bad_setup", f"invalid placement {item!r}") from exc
            if team not in (0, 1) or self.cards.get(code) is None:
                raise DuelError("bad_setup", f"invalid placement {item!r}")
            if loc == K.LOCATION_MZONE and not 0 <= seq <= 6 or loc == K.LOCATION_SZONE and not 0 <= seq <= 7:
                raise DuelError("bad_setup", f"invalid zone in {item!r}")
            if pos not in (1, 2, 4, 8):
                raise DuelError("bad_setup", f"invalid position in {item!r}")
            out.append((team, code, loc, seq, pos))
        return out

    # ------------------------------------------------------------------
    def describe(self, desc: int) -> str:
        if not desc:
            return ""
        if desc >> 20:
            return self.cards.describe(desc)
        return self.system_strings.get(desc, "")

    def card_name(self, code: int) -> str:
        rec = self.cards.get(code) if code else None
        return rec.name if rec else ""

    def _decorate_prompt(self, prompt: Dict[str, Any]) -> Dict[str, Any]:
        player = prompt.get("player", 0)
        # Never reveal hidden opponent cards through selection lists.
        for key in ("cards", "must", "unselect", "summonable", "spsummonable", "repositionable", "msetable",
                    "ssetable", "activatable", "attackable", "chains"):
            for ref in prompt.get(key, []) or []:
                if ref.get("con") != player and _is_private_location(ref):
                    ref["code"] = 0
                    ref["hidden"] = True
                if "desc" in ref:
                    ref["desc_text"] = self.describe(ref["desc"])
        if "card" in prompt and prompt["card"].get("con") != player and _is_private_location(prompt["card"]):
            prompt["card"]["code"] = 0
        if prompt.get("desc"):
            prompt["desc_text"] = self.describe(prompt["desc"])
        if prompt["type"] == "option":
            prompt["option_texts"] = [self.describe(o) for o in prompt["options"]]
        if prompt["type"] in ("select_place", "select_disfield"):
            prompt["places"] = available_places(prompt)
        hint = self.hints.get(player)
        if hint:
            prompt["hint"] = hint
            prompt["hint_text"] = self.describe(hint)
        self.prompt_seq += 1
        prompt["seq"] = self.prompt_seq
        return prompt

    def advance(self) -> List[Dict[str, Any]]:
        """Run the engine until it needs a decision or the duel ends."""
        events: List[Dict[str, Any]] = []
        t0 = time.perf_counter()
        steps = 0
        pending_prompt = None
        retried = False
        while self.result is None:
            steps += 1
            if steps > MAX_STEPS_PER_ADVANCE or len(events) > MAX_EVENTS_PER_ADVANCE:
                raise DuelError("engine_loop", "engine did not reach a decision point")
            status = self.native.process()
            for raw in self.native.get_messages():
                msg = decode(raw)
                t = msg["type"]
                if t == "retry":
                    retried = True
                    continue
                if msg["msg"] in K.SELECT_MESSAGES:
                    pending_prompt = msg
                    continue
                if t == "new_turn":
                    self.turn += 1
                    self.turn_player = msg["player"]
                    msg["turn"] = self.turn
                elif t == "new_phase":
                    self.phase = msg["phase"]
                elif t == "hint" and msg["hint"] == K.HINT_SELECTMSG:
                    self.hints[msg["player"]] = msg["data"]
                elif t == "win":
                    self.result = {"winner": msg["player"] if msg["player"] < 2 else None, "reason": msg["reason"],
                                   "reason_text": K.WIN_REASON_NAMES.get(msg["reason"], f"reason {msg['reason']}"),
                                   "turns": self.turn}
                if t == "chaining":
                    msg["desc_text"] = self.describe(msg["desc"])
                elif t == "hint" and msg["hint"] in (K.HINT_EFFECT, K.HINT_OPSELECTED, K.HINT_MESSAGE):
                    msg["text"] = self.describe(msg["data"])
                events.append(msg)
            if self.native.script_errors:
                self.diagnostics.extend(self.native.script_errors)
                self.native.script_errors.clear()
            if self.result is not None or status == DUEL_STATUS_END:
                break
            if status == DUEL_STATUS_AWAITING:
                if pending_prompt is None:
                    if retried and self.prompt is not None:
                        break  # engine rejected the last response; prompt stays the same
                    raise DuelError("protocol", "engine awaits a response without a selection message")
                self.prompt = self._decorate_prompt(pending_prompt)
                break
        self.engine_ms += (time.perf_counter() - t0) * 1000
        if self.result is not None or status == DUEL_STATUS_END:
            self.prompt = None
            if self.result is None:
                self.result = {"winner": None, "reason": -1, "reason_text": "engine ended the duel", "turns": self.turn}
        if retried:
            events.append({"type": "rejected", "msg": K.MSG_RETRY})
        return events

    def respond(self, seq: int, choice: Dict[str, Any]) -> List[Dict[str, Any]]:
        if self.result is not None:
            raise DuelError("finished", "the duel is over")
        if self.prompt is None:
            raise DuelError("no_prompt", "no decision is pending")
        if seq != self.prompt["seq"]:
            raise DuelError("stale_prompt", "this decision was already answered")
        try:
            data = encode(self.prompt, choice)
        except InvalidChoice as exc:
            raise DuelError("invalid_choice", str(exc)) from exc
        return self.respond_raw(data)

    def respond_raw(self, data: bytes) -> List[Dict[str, Any]]:
        self.native.set_response(data)
        self.responses.append(data.hex())
        events = self.advance()
        if any(e["type"] == "rejected" for e in events):
            self.responses.pop()
        return events

    def snapshot(self) -> Dict[str, Any]:
        snap = build_snapshot(self.native, self.turn, self.turn_player, self.phase)
        for ch in snap["chain"]:
            ch["desc_text"] = self.describe(ch["desc"])
        return snap

    def state_digest(self) -> str:
        """Digest of the public+private board state (used to verify deterministic replays)."""
        snap = self.snapshot()
        parts = [snap["turn"], snap["turn_player"], snap["phase"]]
        for p in snap["players"]:
            parts.append(p["lp"])
            parts.append(p["deck_count"])
            for key in ("hand", "mzone", "szone", "grave", "removed", "extra"):
                parts.append([(c["code"], c.get("pos"), c.get("atk")) if c else None for c in p[key]])
        return hashlib.sha256(repr(parts).encode()).hexdigest()

    def replay_record(self) -> Dict[str, Any]:
        cfg = {k: v for k, v in self.config.items() if k != "meta"}
        record = {"config": cfg, "responses": list(self.responses), "result": self.result,
                  "final_state": self.state_digest(), "turns": self.turn}
        digest = hashlib.sha256(repr(sorted(cfg.items())).encode() + "".join(self.responses).encode())
        record["digest"] = digest.hexdigest()
        return record

    def close(self) -> None:
        self.native.destroy()


def replay(lib, cards: CardDatabase, scripts: ScriptStore, record: Dict[str, Any],
           system_strings: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """Re-run a recorded duel; returns the final result and whether it matches the record."""
    runner = DuelRunner(lib, cards, scripts, record["config"], system_strings)
    try:
        runner.advance()
        applied = 0
        for hexdata in record.get("responses", []):
            if runner.result is not None:
                break
            if runner.prompt is None:
                raise DuelError("replay_diverged", "engine did not ask for a recorded response")
            events = runner.respond_raw(bytes.fromhex(hexdata))
            if any(e["type"] == "rejected" for e in events):
                raise DuelError("replay_diverged", f"engine rejected recorded response {applied}")
            applied += 1
        final = runner.state_digest()
        matches = (runner.result or {}).get("winner") == (record.get("result") or {}).get("winner") and \
            (final == record["final_state"] if record.get("final_state") else True)
        return {"result": runner.result, "applied": applied, "matches": matches, "final_state": final,
                "turns": runner.turn,
                "pending": runner.prompt is not None, "snapshot": runner.snapshot()}
    finally:
        runner.close()


def make_seed(source: Optional[Sequence[int]] = None) -> List[int]:
    import secrets
    if source:
        return [int(x) & 0xFFFFFFFFFFFFFFFF for x in source]
    return [secrets.randbits(64) | 1 for _ in range(4)]
