"""Collection availability index and automatic synchronisation (real persistence paths)."""
import asyncio
import json
import os
import threading
import time

import pytest

from src.core import change_feed
from src.core.models import Collection, CollectionCard, CollectionEntry, CollectionVariant
from src.core.persistence import PersistenceManager
from src.services.advisor.inventory import InventoryIndex, reserved_cards, subtract
from src.services.advisor.sync import IndexSync


class _FakeAdvisor:
    def __init__(self):
        self.rebuilds = 0
        self.stale = False

    def status(self):
        return {"present": True, "stale": self.stale, "building": False, "built": "x", "version": 5,
                "last_build": {}}

    def _facts_outdated(self):
        return False

    async def ensure_index(self, force=False):
        self.rebuilds += 1
        self.stale = False
        return {"ok": True, "built": True}


class _FakeEditions:
    def __init__(self):
        self.builds = 0
        self.is_stale = False
        self.building = False

    def stale(self):
        return self.is_stale

    async def ensure(self, force=False):
        self.builds += 1
        self.is_stale = False
        return {"build": {"ok": True}}

    def status(self):
        return {"present": True, "building": False}


def card(cid, qty, set_code="LOB-EN001", lang="EN", storage=None):
    return CollectionCard(card_id=cid, name=f"c{cid}", variants=[CollectionVariant(
        variant_id=f"v{cid}{set_code}", set_code=set_code, rarity="Common",
        entries=[CollectionEntry(quantity=qty, language=lang, storage_location=storage)])])


@pytest.fixture()
def env(tmp_path):
    data = tmp_path / "data"
    (data / "collections").mkdir(parents=True)
    (data / "decks").mkdir()
    pm = PersistenceManager(data_dir=str(data / "collections"), decks_dir=str(data / "decks"))
    adv = _FakeAdvisor()
    eds = _FakeEditions()
    sync = IndexSync(str(data), str(tmp_path / "advisor"), adv, eds, lambda k, d=None: d)
    yield pm, sync, adv, eds, data
    sync.close()


def save(pm, cards, name="main.json"):
    pm.save_collection(Collection(name=name.split(".")[0], cards=cards), name)


def test_add_increase_remove_and_move_cards(env):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 1)])
    sync.refresh_collections()
    rev1 = sync.inventory.revision
    assert sync.inventory.owned() == {1: 1}
    save(pm, [card(1, 3)])                              # quantity 1 -> 3
    res = sync.ensure_collections_current()
    assert sync.inventory.owned() == {1: 3} and sync.inventory.revision == rev1 + 1
    assert res["updated"] and not adv.rebuilds          # ownership only: no synergy index rebuild
    save(pm, [card(2, 1)], "other.json")               # new collection
    sync.ensure_collections_current()
    assert sync.inventory.owned() == {1: 3, 2: 1}
    assert sync.inventory.owned(["other.json"]) == {2: 1}
    save(pm, [], "main.json")                          # remove all cards
    sync.ensure_collections_current()
    assert sync.inventory.owned() == {2: 1}
    save(pm, [card(2, 1)], "main.json")                # "move" = removed from one, added to another
    save(pm, [], "other.json")
    sync.ensure_collections_current()
    assert sync.inventory.owned(["main.json"]) == {2: 1} and sync.inventory.owned(["other.json"]) == {}
    pm.delete_collection("other.json")
    sync.ensure_collections_current()
    assert "other.json" not in sync.inventory.collections


def test_unchanged_check_does_not_rebuild_and_is_cheap(env):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 1)])
    sync.refresh_collections()
    rev = sync.inventory.revision
    t0 = time.perf_counter()
    for _ in range(200):
        assert sync.ensure_collections_current().get("unchanged")
    assert (time.perf_counter() - t0) / 200 < 0.005
    asyncio.run(sync.check_all("test"))
    assert sync.inventory.revision == rev and adv.rebuilds == 0 and eds.builds == 0
    # same content rewritten (new mtime) is not a change either
    os.utime(data / "collections" / "main.json", None)
    sync.ensure_collections_current()
    assert sync.inventory.revision == rev


def test_global_and_edition_indexes_rebuild_only_when_stale(env):
    pm, sync, adv, eds, data = env
    adv.stale = True
    eds.is_stale = True
    out = asyncio.run(sync.check_all("periodic"))
    assert adv.rebuilds == 1 and eds.builds == 1 and out["ms"] >= 0
    asyncio.run(sync.check_all("periodic"))
    assert adv.rebuilds == 1 and eds.builds == 1


def test_revision_persists_across_restarts(env, tmp_path):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 2)])
    sync.refresh_collections()
    rev = sync.inventory.revision
    again = IndexSync(str(data), str(tmp_path / "advisor"), adv, eds, lambda k, d=None: d)
    again.refresh_collections()
    assert again.inventory.revision == rev and again.inventory.owned() == {1: 2}
    save(pm, [card(1, 3)])
    third = IndexSync(str(data), str(tmp_path / "advisor"), adv, eds, lambda k, d=None: d)
    third.refresh_collections()
    assert third.inventory.revision == rev + 1      # change while "offline" detected via content hash
    again.close()
    third.close()


def test_change_feed_debounces_bulk_imports_and_never_loses_updates(env):
    pm, sync, adv, eds, data = env
    calls = []
    orig = sync.refresh_collections

    def counting(force=False):
        calls.append(time.time())
        time.sleep(0.05)
        return orig(force)
    sync.refresh_collections = counting

    async def scenario():
        sync.attach(asyncio.get_running_loop())
        import src.services.advisor.sync as S
        S.DEBOUNCE_SECONDS = 0.3
        for i in range(120):                          # bulk import of 120 cards, one save each
            await asyncio.to_thread(save, pm, [card(c, 1) for c in range(1, i + 2)])
        await asyncio.sleep(0.8)
        first = len(calls)
        # modification while a refresh runs -> processed afterwards
        sync._refreshing = True
        sync._rerun = False
        await sync._debounced()
        assert sync._rerun
        sync._refreshing = False
        await asyncio.to_thread(save, pm, [card(c, 1) for c in range(1, 200)])
        await asyncio.sleep(0.8)
        return first
    first = asyncio.run(scenario())
    assert 1 <= first <= 3                            # debounced, not 120 refreshes
    assert len(sync.inventory.owned()) == 199
    import src.services.advisor.sync as S
    S.DEBOUNCE_SECONDS = 2.0


def test_change_from_another_session_and_concurrent_modification(env):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 1)])
    sync.refresh_collections()
    other = PersistenceManager(data_dir=str(data / "collections"), decks_dir=str(data / "decks"))
    t = threading.Thread(target=lambda: save(other, [card(1, 1), card(5, 3)]))
    t.start()
    sync.ensure_collections_current()
    t.join()
    sync.ensure_collections_current()
    assert sync.inventory.owned()[5] == 3


def test_failed_update_keeps_last_valid_state(env):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 2)])
    sync.refresh_collections()
    with open(data / "collections" / "main.json", "w") as fh:
        fh.write("{ broken")
    res = sync.refresh_collections()
    assert any("error" in u for u in res["updated"])
    assert sync.inventory.owned() == {1: 2}           # last valid inventory stays in use


def test_strict_printings_storage_and_reservations(env):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 1, "OLD-DE001", "DE", "Box A"), CollectionCard(card_id=1, name="c1", variants=[
        CollectionVariant(variant_id="new", set_code="NEW-DE001", rarity="Common",
                          entries=[CollectionEntry(quantity=2, language="DE", storage_location="Box B")])])])
    sync.refresh_collections()
    assert sync.inventory.owned() == {1: 3}
    assert sync.inventory.owned(printing_ok=lambda p: p.set_code.startswith("OLD")) == {1: 1}
    assert sync.inventory.owned(storage="Box B") == {1: 2}
    deck = data / "decks" / "d.ydk"
    deck.write_text("#main\n1\n1\n#extra\n!side\n")
    from src.services.deck_export import parse_ydk
    used = reserved_cards([str(deck)], parse_ydk)
    assert subtract(sync.inventory.owned(), used) == {1: 1}
    # the same collection selected twice is counted once
    assert sync.inventory.owned(["main.json", "main.json"]) == {1: 3}


def test_status_reports_everything(env):
    pm, sync, adv, eds, data = env
    save(pm, [card(1, 1)])
    asyncio.run(sync.check_all("manual"))
    st = sync.status()
    for key in ("collection_revision", "last_check", "last_update", "pending", "global_index", "editions"):
        assert key in st
    assert json.dumps(st)
    assert change_feed.counter("collection") >= 1
    assert isinstance(InventoryIndex(str(data)).files(), list)


def test_child_processes_keep_an_existing_python_path(monkeypatch):
    import os

    from src.services.child_env import child_env

    monkeypatch.setenv("PYTHONPATH", "/site")
    env = child_env(PYTHONPATH="/repo", OPENYUGI_X="1")
    assert env["PYTHONPATH"] == os.pathsep.join(["/repo", "/site"]) and env["OPENYUGI_X"] == "1"
    assert env["OPENBLAS_NUM_THREADS"] == "1"
