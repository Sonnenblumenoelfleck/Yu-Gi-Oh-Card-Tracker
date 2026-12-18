# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Protocol validation against the real engine: strict decoding of every message,
response encoding, and the worker's JSON-lines interface."""
import json
import os
import random
import subprocess
import sys

import pytest

from duel_service import constants as K
from duel_service.duel import DuelError, DuelRunner, replay
from duel_service.messages import ProtocolError, Reader, decode
from duel_service.responses import InvalidChoice, available_places, encode, sum_ok
from tests.duel_random import random_choice
from tests.duel_scenario import BEWD, ELF, engine_bundle, requires_engine, shared_engine

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- pure unit tests
def test_decoder_rejects_truncated_and_trailing_bytes():
    with pytest.raises(ProtocolError):
        decode(bytes([K.MSG_DAMAGE, 0, 1, 0]))          # truncated u32
    with pytest.raises(ProtocolError):
        decode(bytes([K.MSG_DAMAGE, 0, 1, 0, 0, 0, 9]))  # trailing byte
    ok = decode(bytes([K.MSG_DAMAGE, 1, 0xE8, 0x03, 0, 0]))
    assert ok == {"player": 1, "amount": 1000, "type": "damage", "msg": K.MSG_DAMAGE}


def test_decoder_rejects_implausible_counts():
    r = Reader(b"\xff\xff\xff\x7f")
    with pytest.raises(ProtocolError):
        r.count()


def test_unknown_messages_are_framed_not_interpreted():
    assert decode(bytes([250, 1, 2, 3])) == {"type": "raw", "msg": 250, "size": 3}


def test_encode_validates_against_prompt():
    idle = {"type": "idle", "player": 0, "summonable": [{"code": 1}], "spsummonable": [], "repositionable": [],
            "msetable": [], "ssetable": [], "activatable": [], "can_battle": False, "can_end": True,
            "can_shuffle": False}
    assert encode(idle, {"action": "summon", "index": 0}) == (0).to_bytes(4, "little")
    assert encode(idle, {"action": "end"}) == (7).to_bytes(4, "little")
    for bad in ({"action": "summon", "index": 1}, {"action": "battle"}, {"action": "nope"},
                {"action": "summon", "index": "0"}, {"action": "summon", "index": True}, []):
        with pytest.raises(InvalidChoice):
            encode(idle, bad)
    sel = {"type": "select_card", "player": 0, "cancelable": False, "min": 1, "max": 2, "cards": [{}, {}, {}]}
    assert encode(sel, {"indices": [2, 0]}) == b"".join(v.to_bytes(4, "little", signed=True) for v in (0, 2, 2, 0))
    for bad in ({"indices": []}, {"indices": [0, 1, 2]}, {"indices": [0, 0]}, {"indices": [3]}, {"cancel": True}):
        with pytest.raises(InvalidChoice):
            encode(sel, bad)


def test_select_place_flags():
    # player 0: own MZONE 0-4 free (bits 0-4 clear), everything else blocked
    flag = 0xFFFFFFFF & ~0x1F
    prompt = {"type": "select_place", "player": 0, "count": 1, "flag": flag}
    assert available_places(prompt) == [[0, K.LOCATION_MZONE, i] for i in range(5)]
    assert encode(prompt, {"places": [[0, 4, 3]]}) == bytes([0, 4, 3])
    with pytest.raises(InvalidChoice):
        encode(prompt, {"places": [[0, 8, 0]]})


def test_sum_rules_match_core():
    assert sum_ok([4, 4], 8, True)
    assert not sum_ok([4, 3], 8, True)
    assert sum_ok([(6 << 16) | 4, 2], 8, True)       # double-value parameter
    assert sum_ok([8], 6, False) and not sum_ok([4, 4], 4, False)


# ---------------------------------------------------------------- real engine
def _random_pool(cards, rng, n_main=40, n_extra=15):
    main_pool, extra_pool = [], []
    from duel_service.resources import needs_script, script_code
    store = shared_engine()["scripts"]
    for rec in cards.iter_all():
        if rec.type & (K.TYPE_TOKEN | K.TYPE_SKILL) or rec.ot & 0x200 or rec.ot & 0x100:
            continue
        if needs_script(rec) and not store.find(f"c{script_code(rec)}.lua"):
            continue
        (extra_pool if rec.is_extra_deck else main_pool).append(rec.code)
    main_pool.sort()
    extra_pool.sort()
    return rng.sample(main_pool, n_main), rng.sample(extra_pool, n_extra)


@requires_engine
@pytest.mark.parametrize("seed", list(range(12)))
def test_random_duels_decode_strictly(seed):
    eng = shared_engine()
    rng = random.Random(seed)
    decks = []
    for _ in range(2):
        main, extra = _random_pool(eng["cards"], rng)
        decks.append({"main": main, "extra": extra})
    cfg = {"seed": [seed + 1, 7, 11, 13], "flags": K.DUEL_MODE_MR5, "decks": decks}
    r = DuelRunner(eng["lib"], eng["cards"], eng["scripts"], cfg, eng["strings"])
    rejects = steps = 0
    try:
        r.advance()       # strict decoding raises ProtocolError on any size mismatch
        acts = 0
        turn = r.turn
        while r.prompt and r.turn <= 12 and steps < 3000:
            steps += 1
            if r.turn != turn:
                turn, acts = r.turn, 0
            acts += 1
            ev = r.respond(r.prompt["seq"], random_choice(r.prompt, rng, acts))
            rejects += sum(1 for e in ev if e["type"] == "rejected")
        snap = r.snapshot()
        assert all(len(p["mzone"]) == 7 and len(p["szone"]) == 8 for p in snap["players"])
    finally:
        r.close()
    assert steps > 20
    assert rejects <= steps * 0.05, f"too many engine rejections: {rejects}/{steps}"


@requires_engine
def test_replay_reproduces_the_duel():
    eng = shared_engine()
    rng = random.Random(99)
    main = [BEWD] * 10 + [ELF] * 30
    cfg = {"seed": [3, 1, 4, 1], "flags": K.DUEL_MODE_MR5, "decks": [{"main": main, "extra": []}] * 2}
    r = DuelRunner(eng["lib"], eng["cards"], eng["scripts"], cfg, eng["strings"])
    r.advance()
    acts = 0
    while r.prompt and r.turn <= 30:
        acts += 1
        r.respond(r.prompt["seq"], random_choice(r.prompt, rng, acts % 15))
    rec = r.replay_record()
    final = r.snapshot()
    r.close()
    out = replay(eng["lib"], eng["cards"], eng["scripts"], rec, eng["strings"])
    assert out["applied"] == len(rec["responses"])
    assert [p["lp"] for p in out["snapshot"]["players"]] == [p["lp"] for p in final["players"]]
    assert out["snapshot"]["players"][0]["grave"] == final["players"][0]["grave"]


@requires_engine
def test_unknown_cards_rejected_not_substituted():
    eng = shared_engine()
    cfg = {"seed": [1, 2, 3, 4], "decks": [{"main": [ELF] * 39 + [999999999], "extra": []},
                                             {"main": [ELF] * 40, "extra": []}]}
    with pytest.raises(DuelError) as e:
        DuelRunner(eng["lib"], eng["cards"], eng["scripts"], cfg)
    assert e.value.code == "unknown_cards" and "999999999" in e.value.extra["cards"]


@requires_engine
def test_script_store_refuses_paths_and_foreign_files(tmp_path):
    store = shared_engine()["scripts"]
    assert store.find("../../../etc/passwd.lua") is None
    assert store.find("/etc/passwd") is None
    found = store.find("c89631139.lua")
    assert found is None or found.startswith(os.path.realpath(engine_bundle()))
    assert store.find("utility.lua")


@requires_engine
def test_worker_jsonl_protocol_and_bad_requests():
    env = dict(os.environ, PYTHONPATH=REPO)
    proc = subprocess.Popen([sys.executable, "-m", "duel_service.worker", "--bundle", engine_bundle()],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=REPO,
                            env=env, text=True)
    try:
        ready = json.loads(proc.stdout.readline())
        assert ready["ok"] and ready["protocol"] == "openyugi-duel/1"

        def ask(obj):
            proc.stdin.write((obj if isinstance(obj, str) else json.dumps(obj)) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        hello = ask({"id": 1, "op": "hello"})
        assert hello["engine_api"].startswith("11.") and hello["bundle"]
        assert ask("not json")["error"]["code"] == "bad_request"
        assert ask({"id": 2, "op": "respond", "seq": 1, "choice": {}})["error"]["code"] == "not_started"
        assert ask({"id": 3, "op": "launch_missiles"})["error"]["code"] == "unknown_op"
        bad = ask({"id": 4, "op": "start", "config": {"seed": [0, 0, 0, 0], "decks": [{"main": [ELF] * 40}] * 2}})
        assert bad["ok"] is False
        start = ask({"id": 5, "op": "start", "config": {"seed": [1, 2, 3, 4], "decks": [{"main": [ELF] * 40}] * 2}})
        assert start["ok"] and start["prompt"]["type"] == "idle" and start["state"]["turn"] == 1
        dup = ask({"id": 6, "op": "start", "config": {"seed": [1, 2, 3, 4], "decks": [{"main": [ELF] * 40}] * 2}})
        assert dup["error"]["code"] == "already_started"
        stale = ask({"id": 7, "op": "respond", "seq": 999, "choice": {"action": "end"}})
        assert stale["error"]["code"] == "stale_prompt"
        assert ask({"id": 8, "op": "shutdown"})["ok"]
        assert proc.wait(5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


@requires_engine
def test_decks_are_shuffled_deterministically_from_the_seed():
    eng = shared_engine()
    deck = list(range(0, 40))
    from duel_service.duel import shuffle_deck
    assert shuffle_deck(deck, [1, 2, 3, 4], 0) == shuffle_deck(deck, [1, 2, 3, 4], 0)
    assert shuffle_deck(deck, [1, 2, 3, 4], 0) != shuffle_deck(deck, [1, 2, 3, 5], 0)
    assert sorted(shuffle_deck(deck, [9, 9, 9, 9], 1)) == deck
    main = [BEWD] * 20 + [ELF] * 20   # sorted input: unshuffled hands would always be 5x Mystical Elf

    def hand(seed):
        r = DuelRunner(eng["lib"], eng["cards"], eng["scripts"],
                       {"seed": seed, "flags": K.DUEL_MODE_MR5, "decks": [{"main": main, "extra": []}] * 2})
        try:
            r.advance()
            return [c["code"] for c in r.snapshot()["players"][0]["hand"]]
        finally:
            r.close()
    hands = [tuple(hand([s, 2, 3, 4])) for s in range(1, 9)]
    assert len(set(hands)) > 1
    assert hand([5, 2, 3, 4]) == list(hands[4])
