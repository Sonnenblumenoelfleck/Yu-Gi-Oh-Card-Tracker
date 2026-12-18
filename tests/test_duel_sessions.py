# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Duel sessions through real, isolated worker processes (no mocked engine)."""
import asyncio
import os
import signal

import pytest

from src.services.duel import history
from src.services.duel.engine_client import DuelWorker, WorkerError
from src.services.duel.manager import DuelManager
from src.services.duel.session import Seat, SessionError
from tests.duel_scenario import BEWD, ELF, MONSTER_REBORN, POT_OF_GREED, RAIGEKI, engine_bundle, requires_engine

pytestmark = requires_engine


@pytest.fixture(autouse=True)
def _history_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENYUGI_DUEL_HISTORY_DIR", str(tmp_path / "duels"))
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", os.path.dirname(os.path.dirname(engine_bundle())))


def run(coro):
    return asyncio.run(coro)


def deck(main, extra=()):
    return {"name": "Test", "main": list(main), "extra": list(extra)}


async def _solo(mgr, opponent="passive", setup=None, main0=None, first=0, fmt="unrestricted"):
    seats = [Seat(0, "human", "Tester", "A"), Seat(1, opponent, "CPU", "B")]
    return await mgr.create_session(mode="solo", format_key=fmt, seats=seats,
                                    decks=[deck(main0 or [ELF] * 40), deck([ELF] * 40)],
                                    first_player=first, setup=setup, extra_flags=0x10)


async def _settle(s, seat=0, limit=50):
    """Answer routine prompts for the human seat until an idle prompt is reached."""
    for _ in range(limit):
        p = s.prompt
        if p is None or s.status != "active":
            return
        if s.seat_of_engine_player(p["player"]) != seat:
            await asyncio.sleep(0.05)
            continue
        if p["type"] == "idle":
            return
        if p["type"] in ("select_place", "select_disfield"):
            await s.submit(seat, p["seq"], {"places": p["places"][:max(1, p["count"])]})
        elif p["type"] == "select_chain":
            await s.submit(seat, p["seq"], {"pass": True} if not p["forced"] else {"index": 0})
        elif p["type"] == "select_position":
            await s.submit(seat, p["seq"], {"position": 1 if p["positions"] & 1 else 4})
        elif p["type"] in ("effect_yn", "yes_no"):
            await s.submit(seat, p["seq"], {"yes": True})
        elif p["type"] == "select_card":
            await s.submit(seat, p["seq"], {"indices": list(range(max(1, p["min"])))})
        else:
            raise AssertionError(p["type"])


async def _drive_until_turn(s, turn, seat=0, limit=400):
    """Answer the human seat's prompts (chain windows, discards) until its idle prompt in ``turn``."""
    for _ in range(limit):
        if s.status != "active":
            return
        p = s.prompt
        if p and s.seat_of_engine_player(p["player"]) == seat:
            if p["type"] == "idle" and s.state.get("turn", 0) >= turn:
                return
            if p["type"] == "idle":
                await s.submit(seat, p["seq"], {"action": "end"})
            else:
                await _settle(s, seat)
            continue
        await asyncio.sleep(0.05)


def test_solo_session_plays_pot_of_greed_and_passive_opponent():
    async def go():
        mgr = DuelManager()
        s = await _solo(mgr, setup=[{"player": 0, "code": POT_OF_GREED, "location": "hand"}])
        try:
            assert s.status == "active" and s.worker.alive
            await _settle(s)
            p = s.prompt
            idx = [i for i, c in enumerate(p["activatable"]) if c["code"] == POT_OF_GREED][0]
            hand_before = len(s.view(0)["state"]["players"][0]["hand"])
            await s.submit(0, p["seq"], {"action": "activate", "index": idx})
            await _settle(s)
            assert len(s.view(0)["state"]["players"][0]["hand"]) == hand_before + 1
            # end turn: the passive AI plays its turn and returns control
            await s.submit(0, s.prompt["seq"], {"action": "end"})
            for _ in range(200):
                p = s.prompt
                if p and s.seat_of_engine_player(p["player"]) == 0:
                    if p["type"] == "idle" and s.state.get("turn") == 3:
                        break
                    if p["type"] != "idle":
                        await _settle(s)   # e.g. discard down to 6 at the End Phase
                        continue
                await asyncio.sleep(0.05)
            assert s.state["turn"] == 3
            assert any(e["type"] == "new_turn" and e["player"] == 1 for e in s.log)
        finally:
            await mgr.shutdown()
    run(go())


def test_wrong_seat_stale_and_duplicate_answers_rejected():
    async def go():
        mgr = DuelManager()
        s = await _solo(mgr, opponent="human")
        try:
            await _settle(s)
            p = s.prompt
            with pytest.raises(SessionError) as e:
                await s.submit(1, p["seq"], {"action": "end"})
            assert e.value.code == "not_your_turn"
            with pytest.raises(SessionError) as e:
                await s.submit(0, p["seq"] + 5, {"action": "end"})
            assert e.value.code == "stale_prompt"
            with pytest.raises(SessionError) as e:
                await s.submit(0, p["seq"], {"action": "summon", "index": 99})
            assert e.value.code == "invalid_choice"
            await s.submit(0, p["seq"], {"action": "end"})
            with pytest.raises(SessionError) as e:   # duplicate submission of the same prompt
                await s.submit(0, p["seq"], {"action": "end"})
            assert e.value.code in ("stale_prompt", "not_your_turn")
        finally:
            await mgr.shutdown()
    run(go())


def test_hidden_information_not_in_opponent_view():
    async def go():
        mgr = DuelManager()
        s = await _solo(mgr, opponent="human", setup=[{"player": 1, "code": RAIGEKI, "location": "hand"}])
        try:
            v0, v1 = s.view(0), s.view(1)
            opp_hand_for_0 = v0["state"]["players"][1]["hand"]
            assert opp_hand_for_0 and all(c["code"] == 0 and c["hidden"] for c in opp_hand_for_0)
            assert any(c["code"] == RAIGEKI for c in v1["state"]["players"][1]["hand"])
            # no deck contents for anyone, only counts
            for v in (v0, v1):
                for pl in v["state"]["players"]:
                    assert "deck" not in pl and isinstance(pl["deck_count"], int)
            # the prompt goes only to the deciding player
            assert v0["prompt"] is not None and v1["prompt"] is None
            assert "Raigeki" not in repr(v0)
            assert str(RAIGEKI) not in repr(v0)
        finally:
            await mgr.shutdown()
    run(go())


def test_surrender_records_history_with_versions():
    async def go():
        mgr = DuelManager()
        s = await _solo(mgr)
        await s.surrender(0)
        assert s.status == "finished" and s.result["winner_seat"] == 1 and s.result["reason_text"] == "surrender"
        assert not s.worker.alive
        rows = history.list_duels()
        assert rows and rows[0]["id"] == s.id and rows[0]["winner"] == "CPU"
        assert rows[0]["engine_version"] and rows[0]["scripts_version"] and rows[0]["database_version"]
        rep = history.load_replay(s.id)
        assert rep and rep["record"]["config"]["seed"] == s.seed
        await mgr.shutdown()
    run(go())


def test_worker_crash_ends_session_cleanly_and_server_survives():
    async def go():
        mgr = DuelManager()
        s = await _solo(mgr, opponent="human")
        await _settle(s)
        pid = s.worker.pid
        os.kill(pid, signal.SIGKILL)
        await asyncio.sleep(0.2)
        with pytest.raises(SessionError) as e:
            await s.submit(0, s.prompt["seq"], {"action": "end"})
        assert e.value.code == "engine_failure"
        assert s.status == "error"
        assert not os.path.exists(f"/proc/{pid}") or open(f"/proc/{pid}/stat").read().split()[2] == "Z"
        # a new duel can be started afterwards
        s2 = await _solo(mgr)
        assert s2.status == "active"
        await mgr.shutdown()
        assert not DuelWorker.live_workers()
    run(go())


def test_worker_timeout_kills_hung_engine():
    async def go():
        w = DuelWorker(engine_bundle(), limits={"request_timeout": 1.0})
        await w.start()
        os.kill(w.pid, signal.SIGSTOP)  # simulate a hung native engine
        with pytest.raises(WorkerError) as e:
            await w.request("ping")
        assert e.value.code == "timeout"
        assert not w.alive and w.proc.returncode is not None
    run(go())


def test_concurrent_sessions_are_isolated():
    async def go():
        mgr = DuelManager()
        sessions = await asyncio.gather(*[_solo(mgr, opponent="basic") for _ in range(5)])
        try:
            pids = {s.worker.pid for s in sessions}
            assert len(pids) == 5
            await asyncio.gather(*[_settle(s) for s in sessions])
            await asyncio.gather(*[_drive_until_turn(s, 3) for s in sessions])
            assert all(s.status == "active" and s.state["turn"] >= 3 for s in sessions)
        finally:
            await mgr.shutdown()
        assert not DuelWorker.live_workers()
        for pid in pids:
            assert not os.path.exists(f"/proc/{pid}") or open(f"/proc/{pid}/stat").read().split()[2] == "Z"
    run(go())


def test_session_limit_enforced(monkeypatch):
    async def go():
        from src.services.duel import manager as m
        monkeypatch.setattr(m, "MAX_SESSIONS", 1)
        mgr = DuelManager()
        await _solo(mgr)
        with pytest.raises(SessionError) as e:
            await _solo(mgr)
        assert e.value.code == "busy"
        await mgr.shutdown()
    run(go())


def test_setup_not_allowed_in_multiplayer():
    async def go():
        mgr = DuelManager()
        seats = [Seat(0, "human", "A"), Seat(1, "human", "B")]
        with pytest.raises(SessionError) as e:
            await mgr.create_session(mode="multiplayer", format_key="casual", seats=seats,
                                     decks=[deck([ELF] * 40), deck([ELF] * 40)],
                                     setup=[{"player": 0, "code": BEWD, "location": "mzone"}])
        assert e.value.code == "not_allowed"
    run(go())


def test_basic_ai_completes_a_duel_against_basic_ai():
    async def go():
        mgr = DuelManager()
        seats = [Seat(0, "basic", "CPU A"), Seat(1, "basic", "CPU B")]
        main = [BEWD] * 10 + [ELF] * 20 + [MONSTER_REBORN] * 3 + [RAIGEKI] * 3 + [POT_OF_GREED] * 4
        s = await mgr.create_session(mode="ai", format_key="unrestricted", seats=seats,
                                     decks=[deck(main), deck(main)], seed=[5, 6, 7, 8])
        for _ in range(600):
            if s.status != "active":
                break
            await asyncio.sleep(0.05)
        assert s.status == "finished", (s.status, s.state.get("turn"), s.error)
        assert s.result["winner_seat"] in (0, 1)
        await mgr.shutdown()
    run(go())
