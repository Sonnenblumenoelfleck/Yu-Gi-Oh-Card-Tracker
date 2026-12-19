# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Hidden information in multiplayer: deterministic sentinel scenarios.

The host plays only Level 7+ Normal Monsters and owns no Tribute material, so the host can
never summon, Set or activate any of them: their identities are hidden for the whole test,
except a card the engine itself makes public (an end-of-turn discard moves it to the GY).
The guest plays a deck with searches, chains and attacks, so many events, chain windows and
prompts occur. After every engine step the test checks, structurally, everything the guest
(seat 1) and an observer receive:

* the redacted view (state, prompt, log),
* the exact board payload and log lines the browser gets (``BoardBuilder`` + ``log_lines``,
  the same calls as ``DuelView.render_board``), including card names and image URLs,

for sentinel card codes (numbers anywhere in the structure), engine names and image URLs.
A sentinel may appear only after the raw engine state has shown it in a public location.
"""
import asyncio
import json
import os
import random

import pytest

from src.services.duel import visibility as V
from src.services.duel.board_view import BoardBuilder, CardText, log_lines
from src.services.duel.manager import DuelManager, Room, image_codes_for
from src.services.duel.session import Seat
from tests.duel_scenario import (
    ASH, BEWD, DARK_HOLE, ELF, GIANT_SOLDIER, IMPERMANENCE, MIRROR_FORCE, MONSTER_REBORN, MST, POT_OF_GREED, RAIGEKI,
    SALAMANGREAT_FIRE, SALAMANGREAT_GAZELLE, VOLCANIC_SHELL, VOLCANIC_TROOPER, engine_bundle, requires_engine,
)

SUMMONED_SKULL = 70781052

# Level 7+ Normal Monsters (no Tribute material in the host's deck: never playable).
SENTINELS = [2964201, 3797883, 6368038, 6740720, 24311372, 31447217, 32626733, 38277918, 38999506, 39111158,
             39674352, 42129512, 46986414, 13140300]
HOST_DECK = (SENTINELS[:13] * 3 + SENTINELS[13:14])[:40]
# A second, disjoint set of Level 7+ Normal Monsters (concurrent-session test).
OTHER_SENTINELS = [28103028, 11212437, 38955728, 10949074]
GUEST_DECK = [VOLCANIC_TROOPER, VOLCANIC_SHELL, SALAMANGREAT_FIRE, SALAMANGREAT_GAZELLE, ELF, GIANT_SOLDIER, ASH, MST,
              IMPERMANENCE] * 3 + [BEWD, BEWD, BEWD, POT_OF_GREED, RAIGEKI, MONSTER_REBORN, MIRROR_FORCE, MIRROR_FORCE,
                                   MIRROR_FORCE, DARK_HOLE, SUMMONED_SKULL, SUMMONED_SKULL, SUMMONED_SKULL]
HELD_OUT_SEEDS = [101, 202, 303, 404, 505, 606, 707, 808]


# --------------------------------------------------------------------------- unit: event rules
def test_deck_confirmation_is_private_and_unknown_events_are_withheld():
    deck_peek = {"type": "confirm_cards", "player": 0, "cards": [{"code": 46986414, "con": 0, "loc": V.LOCATION_DECK,
                                                                  "seq": 39}]}
    assert V.redact_event(deck_peek, 0)["cards"][0]["code"] == 46986414
    assert V.redact_event(deck_peek, 1) is None and V.redact_event(deck_peek, None) is None
    reveal = {"type": "confirm_cards", "player": 1, "cards": [{"code": 46986414, "con": 0, "loc": V.LOCATION_HAND,
                                                               "seq": 2}]}
    assert V.redact_event(reveal, 1) and V.redact_event(reveal, 0)        # revealed hand card: public
    assert V.redact_event({"type": "future_engine_message", "code": 46986414}, 1) is None
    for hint in (1, 2, 3, 5, 99):                                         # private to the hinted player
        ev = {"type": "hint", "hint": hint, "player": 0, "data": 46986414 << 4}
        assert V.redact_event(ev, 0) is not None
        assert V.redact_event(ev, 1) is None and V.redact_event(ev, None) is None
    for hint in (4, 6, 7, 8, 9, 10, 11):
        assert V.redact_event({"type": "hint", "hint": hint, "player": 0, "data": 1}, 1) is not None
    facedown_ss = {"type": "spsummoning", "code": 46986414, "con": 0, "loc": V.LOCATION_MZONE, "seq": 0, "pos": 0x8}
    assert V.redact_event(facedown_ss, 1)["code"] == 0 and V.redact_event(facedown_ss, 0)["code"] == 46986414


# --------------------------------------------------------------------------- engine scenarios
@pytest.fixture(autouse=True)
def _history_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENYUGI_DUEL_HISTORY_DIR", str(tmp_path / "duels"))
    try:
        monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(engine_bundle())))
    except Exception:
        pass


def _ints(obj, out):
    if isinstance(obj, bool):
        return
    if isinstance(obj, int):
        out.add(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _ints(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _ints(v, out)


# Independent oracle (deliberately not using the code under test): by the rules a card is
# public in the GY, face-up on the field or banished, as Xyz material, or face-up in the
# Extra Deck. Hand and Deck cards are never public in these scenarios (no reveal effects).
_FACEUP = 0x1 | 0x4


def _public_codes(state, host_player):
    """Host cards that the raw engine state shows in a public place right now."""
    out = set()
    pdata = (state.get("players") or [{}, {}])[host_player]
    for c in pdata.get("grave") or []:
        if c:
            out.add(c.get("code"))
    for key in ("mzone", "szone", "removed"):
        for c in pdata.get(key) or []:
            if c and c.get("pos", 0) & _FACEUP:
                out.add(c.get("code"))
                out.update(c.get("overlay") or [])
    for c in pdata.get("extra") or []:
        if c and c.get("pos", 0) & _FACEUP:
            out.add(c.get("code"))
    return out


def _guest_outputs(s, text, seat=1):
    view = s.view(seat)
    me = view["engine_player"]
    names = {s.engine_player(x.index): ("You" if x.index == seat else x.name) for x in s.seats}
    lines = log_lines(view["log"], me, text, names)
    payload = BoardBuilder(text, {"p1": "me", "p2": "opponent"}).build(view, None, lines)
    return view, payload, lines, s.view(None)


async def _answer(s, seat, p, rng):
    t = p["type"]
    if t == "idle":
        opts = [("activate", i) for i in range(len(p.get("activatable") or []))] + \
               [("summon", i) for i in range(len(p.get("summonable") or []))] + \
               [("mset", i) for i in range(len(p.get("msetable") or []))] + \
               [("sset", i) for i in range(len(p.get("ssetable") or []))]
        if opts and rng.random() < 0.75:
            a, i = rng.choice(opts)
            ch = {"action": a, "index": i}
        else:
            ch = {"action": "battle" if p.get("can_battle") and rng.random() < 0.6 else "end"}
    elif t == "battle":
        ch = {"action": "attack", "index": 0} if p.get("attackable") and rng.random() < 0.7 else {"action": "end"}
    elif t in ("select_place", "select_disfield"):
        ch = {"places": p["places"][:max(1, p["count"])]}
    elif t == "select_chain":
        ch = {"index": 0} if p.get("chains") and (p["forced"] or rng.random() < 0.5) else {"pass": True}
    elif t == "select_position":
        ch = {"position": 1 if p["positions"] & 1 else (4 if p["positions"] & 4 else 8)}
    elif t in ("effect_yn", "yes_no"):
        ch = {"yes": rng.random() < 0.7}
    elif t in ("select_card", "select_tribute", "select_sum"):
        ch = {"indices": list(range(max(1, p.get("min", 1))))}
    elif t == "select_unselect":
        ch = {"index": 0}
    else:
        ch = {"index": 0}
    for attempt in (ch, {"action": "end"}, {"pass": True}, {"index": 0}, {"indices": [0]}):
        try:
            await s.submit(seat, p["seq"], attempt)
            return True
        except Exception:
            continue
    return False


async def _play_and_check(mgr, seed, first, steps, host_cards=HOST_DECK, guest_cards=GUEST_DECK, reconnect_at=None,
                          other_secrets=()):
    seats = [Seat(0, "human", "Host", "Sentinels"), Seat(1, "human", "Guest", "Guest deck")]
    s = await mgr.create_session(mode="multiplayer", format_key="unrestricted", seats=seats,
                                 decks=[{"name": "Sentinels", "main": list(host_cards), "extra": []},
                                        {"name": "Guest", "main": list(guest_cards), "extra": []}],
                                 first_player=first, seed=[seed, seed + 1, seed + 2, seed + 3])
    text = CardText(lambda c: None, s.card_info, images_dir="/nonexistent")
    host_p = s.engine_player(0)
    secret = set(host_cards) - set(guest_cards)
    names = {c: s.card_info(c).name for c in secret if s.card_info(c)}
    became_public = set()
    rng = random.Random(seed)
    checks = 0
    try:
        for step in range(steps):
            if s.status != "active":
                break
            became_public |= _public_codes(s.state, host_p)
            hidden_now = (secret - became_public) | set(other_secrets)
            view, payload, lines, observer = _guest_outputs(s, text)
            for label, obj in (("guest view", view), ("board payload", payload), ("observer view", observer)):
                found = set()
                _ints(obj, found)
                leaked = found & hidden_now
                assert not leaked, f"seed {seed} step {step}: {label} contains hidden host card(s) {sorted(leaked)}"
                blob = json.dumps(obj, ensure_ascii=False)
                for code in hidden_now & set(names):
                    assert f"/{code}.jpg" not in blob, f"seed {seed} step {step}: {label} has an image URL of {code}"
                    if label == "board payload":
                        assert names[code] not in blob, f"seed {seed} step {step}: {label} names {names[code]}"
            assert all(names[c] not in json.dumps(lines) for c in hidden_now & set(names))
            # the guest's image route may only serve own-deck and visible cards
            room = Room(code="TEST0000", host_token="h", guest_token="g", format_key="unrestricted",
                        time_bank=0, first_player="host")
            room.decks = {"host": {"main": list(host_cards)}, "guest": {"main": list(guest_cards)}}
            img = image_codes_for(room, "guest", s)
            assert not img & hidden_now, f"seed {seed} step {step}: image route would serve {sorted(img & hidden_now)}"
            assert set(guest_cards) <= img
            # the guest never receives the host's decision
            if s.prompt and s.seat_of_engine_player(s.prompt["player"]) == 0:
                assert view["prompt"] is None
            checks += 1
            if reconnect_at is not None and step == reconnect_at:
                s.disconnect(1)
                s.connect(1)
            if not s.prompt:
                await asyncio.sleep(0.02)
                continue
            seat = s.seat_of_engine_player(s.prompt["player"])
            if not await _answer(s, seat, s.prompt, rng):
                break
        return s, checks, became_public
    finally:
        pass


@requires_engine
@pytest.mark.parametrize("seed", HELD_OUT_SEEDS)
def test_sentinel_hand_and_deck_never_reach_the_guest(seed):
    async def go():
        mgr = DuelManager()
        try:
            s, checks, public = await _play_and_check(mgr, seed, first=seed % 2, steps=260,
                                                      reconnect_at=40 if seed % 3 == 0 else None)
            assert checks >= 30
            # the engine really reached later turns (enough events, chain windows and prompts)
            assert s.state.get("turn", 0) >= 3 or s.status != "active"
        finally:
            await mgr.shutdown()
    asyncio.run(go())


@requires_engine
def test_rematch_and_concurrent_sessions_do_not_share_hidden_cards():
    async def go():
        mgr = DuelManager()
        try:
            # two concurrent rooms with disjoint hidden host decks: neither guest may ever see
            # the other room's cards (no shared caches between sessions)
            other = OTHER_SENTINELS[:3] * 13 + OTHER_SENTINELS[3:4]
            a_task = _play_and_check(mgr, 11, 0, 120, other_secrets=set(other))
            b_task = _play_and_check(mgr, 12, 1, 120, host_cards=other, other_secrets=set(HOST_DECK))
            (sa, ca, _), (sb, cb, _) = await asyncio.gather(a_task, b_task)
            assert ca > 20 and cb > 20
            # rematch in the same manager after room A ended: the new duel starts clean
            await sa.surrender(0)
            s2, c2, public2 = await _play_and_check(mgr, 13, 1, 80)
            assert c2 > 20 and s2.id != sa.id
            v = s2.view(1)
            found = set()
            _ints(v["log"], found)
            assert not found & (set(HOST_DECK) - set(GUEST_DECK) - public2)
        finally:
            await mgr.shutdown()
    asyncio.run(go())
