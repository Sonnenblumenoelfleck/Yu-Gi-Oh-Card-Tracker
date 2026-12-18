# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Duel resource bundles: activation, rollback, pruning, in-use protection and pinned duels."""
import asyncio
import json
import os

import pytest

from duel_service.resources import ResourceManager, load_system_strings
from src.services.duel import resources_client
from src.services.duel.engine_cards import current_bundle
from src.services.duel.manager import DuelManager
from src.services.duel.session import Seat
from tests.duel_scenario import ELF, engine_bundle, requires_engine


def fake_bundle(rm, bid):
    d = rm.bundle_dir(bid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.json"), "w") as fh:
        json.dump({"id": bid, "components": {}}, fh)


def test_activate_rollback_and_prune(tmp_path):
    rm = ResourceManager(str(tmp_path))
    for b in ("b1", "b2", "b3", "b4"):
        fake_bundle(rm, b)
        rm.activate(b)
    assert rm.state()["current"] == "b4" and rm.state()["previous"][:3] == ["b3", "b2", "b1"]
    assert rm.rollback() == "b3"
    assert rm.state()["current"] == "b3" and rm.state()["previous"][0] == "b4"
    # an in-use bundle survives pruning even if it is old
    os.makedirs(os.path.join(rm.bundle_dir("b1"), ".inuse"))
    open(os.path.join(rm.bundle_dir("b1"), ".inuse", str(os.getpid())), "w").close()
    removed = rm.prune(keep=2)
    assert "b1" not in removed and "b3" in rm.list_bundles() and "b4" in rm.list_bundles()
    assert removed == ["b2"]
    # stale in-use markers of dead processes are ignored
    open(os.path.join(rm.bundle_dir("b1"), ".inuse", "999999999"), "w").close()
    os.unlink(os.path.join(rm.bundle_dir("b1"), ".inuse", str(os.getpid())))
    assert rm.prune(keep=2) == ["b1"]


def test_bundle_ids_are_validated(tmp_path):
    rm = ResourceManager(str(tmp_path))
    for bad in ("../x", "a/b", "", ".hidden/.."):
        with pytest.raises(ValueError):
            rm.bundle_dir(bad)
    with pytest.raises(RuntimeError):
        rm.activate("missing")
    with pytest.raises(RuntimeError):
        rm.rollback()


def test_failed_install_keeps_last_known_good(tmp_path, monkeypatch):
    rm = ResourceManager(str(tmp_path))
    fake_bundle(rm, "good")
    rm.activate("good")
    import duel_service.resources as R

    def boom(*a, **k):
        raise RuntimeError("network down")
    monkeypatch.setattr(R, "_git_fetch", boom)
    with pytest.raises(RuntimeError):
        rm.install()
    st = rm.state()
    assert st["current"] == "good" and "network down" in st["last_error"]["message"]
    assert rm.list_bundles() == ["good"]                       # staging directory removed
    assert not [d for d in os.listdir(rm.bundles_dir) if d.startswith(".staging")]


def test_system_strings_parser(tmp_path):
    p = tmp_path / "strings.conf"
    p.write_text("#comment\n!system 500 Select a card\n!system 501 Destroy %ls\n!counter 0x1 Spell Counter\n")
    assert load_system_strings(str(p)) == {500: "Select a card", 501: "Destroy %ls"}


@requires_engine
def test_running_duel_keeps_its_bundle_after_update(tmp_path, monkeypatch):
    """Switching the active bundle (update/rollback) never touches a running duel."""
    root = os.path.dirname(os.path.dirname(engine_bundle()))
    rm = ResourceManager(root)
    if len(rm.list_bundles()) < 2:
        pytest.skip("needs two installed bundles")
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", root)
    monkeypatch.setenv("OPENYUGI_DUEL_HISTORY_DIR", str(tmp_path / "duels"))
    saved = open(rm.state_path).read()
    try:
        a, b = rm.list_bundles()[-2:]
        rm.activate(a)

        async def go():
            mgr = DuelManager()
            s = await mgr.create_session(mode="solo", format_key="unrestricted",
                                         seats=[Seat(0, "human", "A"), Seat(1, "passive", "B")],
                                         decks=[{"name": "x", "main": [ELF] * 40, "extra": []}] * 2)
            assert s.bundle_dir == rm.bundle_dir(a) and rm.in_use(a)
            rm.activate(b)                                 # "update" while the duel runs
            assert current_bundle(root) == rm.bundle_dir(b)
            assert a not in rm.prune(keep=1)               # protected while in use
            await s.submit(0, s.prompt["seq"], {"action": "end"})
            assert s.status == "active" and s.worker.hello["bundle"] == a
            s2 = await mgr.create_session(mode="solo", format_key="unrestricted",
                                          seats=[Seat(0, "human", "A"), Seat(1, "passive", "B")],
                                          decks=[{"name": "x", "main": [ELF] * 40, "extra": []}] * 2)
            assert s2.worker.hello["bundle"] == b
            await mgr.shutdown()
        asyncio.run(go())
    finally:
        with open(rm.state_path, "w") as fh:
            fh.write(saved)


def test_resource_client_status_reads_files_only(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENYUGI_DUEL_DIR", str(tmp_path))
    st = resources_client.status()
    assert st["installed"] is False and st["bundle_id"] is None
    rm = ResourceManager(str(tmp_path))
    fake_bundle(rm, "x1")
    rm.activate("x1")
    assert resources_client.status()["bundle_id"] == "x1"
