"""Downloads, validation, locking, scheduling, rollback and failure safety."""

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.services.ygo_api import API_URL
import requests

from src.core.models import ApiCard
from src.services.card_database_updater import CardDatabaseUpdater
from src.services.data_update_manager import DataUpdateManager, UpdateBusyError
from src.services.sources.downloader import DownloadError, SourceDownloader, load_meta
from src.services.sources.state import SOURCE_YGOPRODECK, SourceStateStore, UpdateLock
from src.services.sources.yaml_yugi import (
    canonical_rarity,
    load_cards_from_payload,
    parse_set_code,
    printing_key,
    read_compact,
    validate_cards_payload,
    write_compact,
)
from src.services.ygo_api import YugiohService
from tests.multisource_fixtures import TROOPER_ID, api_card, api_set, english_reference, trooper_yy


# ----------------------------------------------------------- fake HTTP
class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(kwargs.get("headers", {}))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def downloader(responses):
    session = FakeSession(responses)
    return SourceDownloader(session=session, sleep=lambda s: None, retries=2), session


# -------------------------------------------------------- YAML Yugi parsing
def test_set_code_parsing_and_printing_keys():
    assert parse_set_code("LD10-DE019") == ("LD10", "DE", "019")
    assert parse_set_code("LOB-G020") == ("LOB", "G", "020")
    assert parse_set_code("SDY-006") == ("SDY", "", "006")
    assert parse_set_code("MZMC-DE0??") is None
    assert printing_key("LD10-DE019") == printing_key("LD10-EN019") == "LD10|019"
    assert canonical_rarity("UR") == "Ultra Rare" and canonical_rarity("PLatinum Secret Rare") == "Platinum Secret Rare"


def test_yaml_yugi_validation_rejects_corrupt_or_changed_payloads():
    with pytest.raises(ValueError):
        validate_cards_payload({"not": "a list"})
    with pytest.raises(ValueError):
        validate_cards_payload([trooper_yy()] * 10, min_cards=100)
    broken = [{"password": i} for i in range(200)]
    with pytest.raises(ValueError):
        validate_cards_payload(broken, min_cards=10)
    validate_cards_payload([trooper_yy()] * 200, min_cards=100)


def test_compact_cache_roundtrip(tmp_path):
    raw = tmp_path / "cards.json"
    raw.write_text(json.dumps([trooper_yy()] * 10001))
    out = tmp_path / "compact.json"
    assert write_compact(str(raw), str(out), "sha") == 10001
    cards, sha = read_compact(str(out))
    assert sha == "sha" and cards[0].names["de"] == "Vulkanischer Soldat"
    assert cards[0].sets["de"][0].set_code == "LD10-DE019"
    assert cards[0] == load_cards_from_payload([trooper_yy()])[0]


# ------------------------------------------------------------ downloader
def test_download_validates_then_replaces_atomically(tmp_path):
    target = tmp_path / "f.json"
    dl, _ = downloader([FakeResponse(200, b"[1,2,3]", {"ETag": '"a"'})])
    res = dl.fetch("https://x/f.json", str(target), validator=lambda p: json.load(open(p)))
    assert res.changed and target.read_bytes() == b"[1,2,3]"
    assert load_meta(str(target)).etag == '"a"'


def test_conditional_download_uses_etag_and_handles_304(tmp_path):
    target = tmp_path / "f.json"
    dl, session = downloader([FakeResponse(200, b"[1]", {"ETag": '"a"'}), FakeResponse(304)])
    dl.fetch("https://x/f.json", str(target))
    res = dl.fetch("https://x/f.json", str(target))
    assert res.not_modified and not res.changed
    assert session.calls[1]["If-None-Match"] == '"a"'


def test_corrupt_download_keeps_last_known_good(tmp_path):
    target = tmp_path / "f.json"
    target.write_text("[1]")
    dl, _ = downloader([FakeResponse(200, b"{broken")])
    res = dl.fetch("https://x/f.json", str(target), validator=lambda p: json.load(open(p)), conditional=False)
    assert res.used_cached and "Validation failed" in res.error
    assert target.read_text() == "[1]"
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]


def test_failed_download_retries_then_falls_back_or_raises(tmp_path):
    target = tmp_path / "f.json"
    dl, session = downloader([FakeResponse(503), requests.ConnectionError("down"), FakeResponse(200, b"[1]")])
    assert dl.fetch("https://x/f.json", str(target)).changed  # succeeded on third attempt
    assert len(session.calls) == 3
    dl, _ = downloader([FakeResponse(503)] * 3)
    assert dl.fetch("https://x/f.json", str(target)).used_cached
    dl, _ = downloader([FakeResponse(404)])
    with pytest.raises(DownloadError):
        dl.fetch("https://x/g.json", str(tmp_path / "missing.json"))


def test_size_limit_is_enforced(tmp_path):
    session = FakeSession([FakeResponse(200, b"x" * 100)])
    dl = SourceDownloader(session=session, max_bytes=10, sleep=lambda s: None)
    with pytest.raises(DownloadError):
        dl.fetch("https://x/big", str(tmp_path / "big"))


# ---------------------------------------------------------- locking/state
def test_update_lock_prevents_concurrent_jobs(tmp_path):
    lock = UpdateLock(str(tmp_path / ".lock"))
    with lock.acquire("a") as first:
        assert first
        with lock.acquire("b") as second:
            assert not second
    with lock.acquire("c") as again:
        assert again


def test_concurrent_update_jobs_raise_busy(tmp_path):
    state = SourceStateStore(str(tmp_path / "state.json"))
    ygo = MagicMock()
    ygo.generation = {}
    gate = asyncio.Event()

    class SlowUpdater:
        last_reports = {}

        async def update_language(self, language):
            await gate.wait()
            return {"cards": 1}

    cm = MagicMock()
    cm.catalog_path = str(tmp_path / "missing")
    manager = DataUpdateManager(ygo, SlowUpdater(), cm, MagicMock(), state, lock=UpdateLock(str(tmp_path / "l")))

    async def scenario():
        first = asyncio.create_task(manager.update_card_database("de"))
        await asyncio.sleep(0.01)
        with pytest.raises(UpdateBusyError):
            await manager.update_prices()
        gate.set()
        return await first

    assert asyncio.run(scenario())["cards"] == 1
    assert manager.current_job is None


def test_scheduler_runs_only_due_sources(tmp_path):
    state = SourceStateStore(str(tmp_path / "state.json"))
    config = {"auto_update_enabled": True, "language": "de"}
    manager = DataUpdateManager(MagicMock(), MagicMock(), MagicMock(), MagicMock(), state,
                                lock=UpdateLock(str(tmp_path / "l")), config_getter=lambda k, d=None: config.get(k, d))
    calls = []

    async def fake_all(*a, **k):
        calls.append("db")
        return {"ok": True}

    async def fake_prices(*a, **k):
        calls.append("prices")
        return {"ok": True}

    manager.update_all_languages = fake_all
    manager.update_prices = fake_prices
    manager.known_languages = lambda: ["en", "de"]
    asyncio.run(manager.run_due_updates())
    assert calls == ["db", "prices"]  # never run -> due

    recent = datetime.now(timezone.utc).isoformat()
    for source in ("ygoprodeck", "yaml_yugi", "cardmarket_catalog", "cardmarket_price_guide"):
        state.mark_attempt(source)
    calls.clear()
    asyncio.run(manager.run_due_updates())
    assert calls == []
    config["auto_update_enabled"] = False
    assert asyncio.run(manager.run_due_updates()) == {"skipped": "disabled"}
    assert recent


# ------------------------------------------- database update safety / rollback
def _api_payload(cards):
    return [c.model_dump(by_alias=True) for c in cards]


def _service(tmp_path):
    service = YugiohService.__new__(YugiohService)
    YugiohService.__init__(service)
    return service


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.ygo_api.DB_DIR", str(tmp_path / "db"))
    monkeypatch.setattr("src.services.ygo_api.DATA_DIR", str(tmp_path))
    monkeypatch.setattr("src.services.ygo_api.run.io_bound", MagicMock(side_effect=RuntimeError("no loop")))
    return tmp_path


def _fake_get(cards):
    response = MagicMock(status_code=200)
    response.json.return_value = {"data": _api_payload(cards)}
    return MagicMock(return_value=response)


def test_database_update_preserves_supplemented_entries_when_yaml_yugi_is_unavailable(isolated_db):
    service = _service(isolated_db)
    supplemented = api_card(TROOPER_ID, "Vulkanischer Soldat", [
        api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare"),
        api_set(TROOPER_ID, "LD10-DE019", "Ultra Rare", source="yaml_yugi", print_language="DE"),
    ])
    yy_only = api_card(1_000_021_000, "Ganz Neu", [api_set(1_000_021_000, "ABCD-DE001", "Common", source="yaml_yugi")], source="yaml_yugi")
    asyncio.run(service.save_card_database([supplemented, yy_only], "de"))
    # YAML Yugi unreachable: hook returns input unchanged (download error is handled inside).
    service.set_post_merge_hook(lambda lang, cards: cards)
    api_version = api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")])
    with patch("src.services.ygo_api.requests.get", _fake_get([api_version])):
        asyncio.run(service.fetch_card_database("de"))
    cards = {c.id: c for c in service._cards_cache["de"]}
    assert {s.set_code for s in cards[TROOPER_ID].card_sets} == {"LD10-EN019", "LD10-DE019"}
    assert 1_000_021_000 in cards
    assert service.list_database_backups("de")  # previous file backed up


def test_truncated_api_response_does_not_replace_database(isolated_db):
    service = _service(isolated_db)
    many = [api_card(i, f"Card {i}", [api_set(i, f"SET-EN{i:03d}", "Common", "S")]) for i in range(1, 51)]
    asyncio.run(service.save_card_database(many, "en"))
    with patch("src.services.ygo_api.requests.get", _fake_get(many[:5])):
        with pytest.raises(Exception, match="keeping the existing database"):
            asyncio.run(service.fetch_card_database("en"))
    assert len(json.load(open(service._get_db_file("en")))) == 50


def test_failing_supplement_hook_does_not_block_primary_update(isolated_db):
    service = _service(isolated_db)

    def broken(lang, cards):
        raise RuntimeError("boom")

    service.set_post_merge_hook(broken)
    with patch("src.services.ygo_api.requests.get", _fake_get([api_card(1, "A", [api_set(1, "S-EN001", "Common", "S")])])):
        assert asyncio.run(service.fetch_card_database("en")) == 1


def test_backup_restore_rolls_back_database(isolated_db):
    service = _service(isolated_db)
    asyncio.run(service.save_card_database([api_card(1, "Original", [api_set(1, "S-EN001", "Common", "S")])], "en"))
    service.backup_database_file("en")
    asyncio.run(service.save_card_database([api_card(2, "Broken", [api_set(2, "S-EN002", "Common", "S")])], "en"))
    assert asyncio.run(service.restore_database_backup("en")) == 1
    assert service._cards_cache["en"][0].name == "Original"


def test_konami_ids_from_misc_info_are_kept(isolated_db):
    service = _service(isolated_db)
    payload = _api_payload([api_card(TROOPER_ID, "Volcanic Trooper", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")])])
    payload[0].pop("konami_id")
    payload[0]["misc_info"] = [{"konami_id": 18916, "beta_id": 100432019, "views": 5}]
    response = MagicMock(status_code=200)
    response.json.return_value = {"data": payload}
    with patch("src.services.ygo_api.requests.get", MagicMock(return_value=response)) as get:
        asyncio.run(service.fetch_card_database("en"))
    # the card download (the refresh may also fetch the set list for the catalog overlay migration)
    card_calls = [c for c in get.call_args_list if c.args and c.args[0] == API_URL]
    assert card_calls and card_calls[0].kwargs["params"] == {"misc": "yes", "urls": "yes"}
    card = service._cards_cache["en"][0]
    assert card.konami_id == 18916 and card.alt_ids == [100432019]


def test_updater_supplement_with_cached_yaml_yugi(isolated_db):
    service = _service(isolated_db)
    state = SourceStateStore(str(isolated_db / "state.json"))
    updater = CardDatabaseUpdater(service, state, data_dir=str(isolated_db))
    updater.refresh_yaml_yugi = lambda *a, **k: load_cards_from_payload([trooper_yy()])
    asyncio.run(service.save_card_database(english_reference(), "en"))
    merged = updater.supplement("de", [])
    assert merged[0].name == "Vulkanischer Soldat"
    assert updater.last_reports["de"]["printings_added"] == 1
    assert state.get("yaml_yugi")["stats"]["added_printings_de"] == 1
    # disabled source -> untouched
    updater._config_getter = lambda k, d=None: False if k == "source_yaml_yugi_enabled" else d
    assert updater.supplement("de", []) == []


def test_state_store_records_results(tmp_path):
    state = SourceStateStore(str(tmp_path / "s.json"))
    state.mark_attempt(SOURCE_YGOPRODECK)
    state.mark_result(SOURCE_YGOPRODECK, False, errors=["HTTP 500"])
    reloaded = SourceStateStore(str(tmp_path / "s.json")).get(SOURCE_YGOPRODECK)
    assert reloaded["status"] == "error" and reloaded["errors"] == ["HTTP 500"] and reloaded["last_success"] is None
    assert isinstance(ApiCard, type) and timedelta


def test_scheduler_lifecycle_runs_without_clients_and_stops(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENYUGI_DISABLE_SCHEDULER", raising=False)
    state = SourceStateStore(str(tmp_path / "state.json"))
    manager = DataUpdateManager(MagicMock(), MagicMock(), MagicMock(), MagicMock(), state, lock=UpdateLock(str(tmp_path / "l")))
    ticks = []

    async def fake_tick():
        ticks.append(1)
        return {}

    manager.run_due_updates = fake_tick

    async def scenario():
        manager.start_scheduler(initial_delay=0.0, tick_seconds=0.01)
        manager.start_scheduler(initial_delay=0.0, tick_seconds=0.01)  # idempotent
        await asyncio.sleep(0.05)
        await manager.stop_scheduler()
        count = len(ticks)
        await asyncio.sleep(0.03)
        return count

    count = asyncio.run(scenario())
    assert count >= 2 and len(ticks) == count and manager._scheduler_task is None

    monkeypatch.setenv("OPENYUGI_DISABLE_SCHEDULER", "1")

    async def disabled():
        manager.start_scheduler(initial_delay=0.0, tick_seconds=0.01)
        return manager._scheduler_task

    assert asyncio.run(disabled()) is None


def test_locally_modified_cache_is_not_accepted_on_304(tmp_path):
    target = tmp_path / "f.json"
    dl, session = downloader([FakeResponse(200, b"[1]", {"ETag": '"a"'}), FakeResponse(200, b"[1]", {"ETag": '"a"'})])
    dl.fetch("https://x/f.json", str(target))
    target.write_text("[999]")  # tampered / corrupted cache
    res = dl.fetch("https://x/f.json", str(target))
    assert "If-None-Match" not in session.calls[1] and target.read_text() == "[1]" and res.changed


def test_update_job_runs_in_worker_process_and_server_reloads(tmp_path, monkeypatch):
    import sys as _sys

    state = SourceStateStore(str(tmp_path / "state.json"))
    ygo = MagicMock()
    ygo.generation = {}
    ygo._cards_cache = {"de": []}

    async def fake_load(lang):
        return []

    ygo.load_card_database = fake_load
    cm = MagicMock()
    manager = DataUpdateManager(ygo, MagicMock(), cm, MagicMock(), state, lock=UpdateLock(str(tmp_path / "l")),
                                config_getter=lambda k, d=None: "de" if k == "language" else d, use_worker=True)
    script = (
        "import json,sys; print('PROGRESS 0.5 halfway', flush=True);"
        "json.dump({'ygoprodeck': {'status': 'ok'}}, open(sys.argv[1], 'w'));"
        "print('RESULT ' + json.dumps({'ok': True, 'cards': 7}))"
    )
    real_exec = asyncio.create_subprocess_exec

    async def fake_exec(*args, **kwargs):
        return await real_exec(_sys.executable, "-c", script, str(tmp_path / "state.json"), **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    progress = []
    result = asyncio.run(manager.update_card_database("de", lambda v, m: progress.append((v, m))))
    assert result["cards"] == 7 and (0.5, "halfway") in progress
    assert state.get("ygoprodeck")["status"] == "ok"  # state written by the worker is picked up
    ygo.unload_language.assert_any_call("de")
    cm.ensure_loaded.assert_called()

    failing = "print('RESULT {\"ok\": false, \"worker_failed\": true, \"error\": \"boom\"}')"

    async def failing_exec(*args, **kwargs):
        return await real_exec(_sys.executable, "-c", failing, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)
    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(manager.update_prices())


def test_crashed_worker_is_reported_and_leaves_no_running_state(tmp_path, monkeypatch):
    import sys as _sys

    state = SourceStateStore(str(tmp_path / "state.json"))
    ygo = MagicMock()
    ygo.generation = {}
    ygo._cards_cache = {}

    async def fake_load(lang):
        return []

    ygo.load_card_database = fake_load
    manager = DataUpdateManager(ygo, MagicMock(), MagicMock(), MagicMock(), state,
                                lock=UpdateLock(str(tmp_path / "l")), use_worker=True)
    script = ("import json,sys,os; json.dump({'ygoprodeck': {'status': 'running'}}, open(sys.argv[1], 'w'));"
              "os._exit(9)")  # dies mid-update without a RESULT line
    real_exec = asyncio.create_subprocess_exec

    async def fake_exec(*args, **kwargs):
        return await real_exec(_sys.executable, "-c", script, str(tmp_path / "state.json"), **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    with pytest.raises(RuntimeError, match="terminated unexpectedly"):
        asyncio.run(manager.update_all_languages(languages=["de"]))
    entry = state.get("ygoprodeck")
    assert entry["status"] == "error" and "exit code 9" in entry["errors"][0]
    assert not manager.lock.locked and manager.current_job is None


def test_cancelled_job_kills_worker(tmp_path, monkeypatch):
    import sys as _sys

    manager = DataUpdateManager(MagicMock(generation={}, _cards_cache={}), MagicMock(), MagicMock(), MagicMock(),
                                SourceStateStore(str(tmp_path / "s.json")), lock=UpdateLock(str(tmp_path / "l")),
                                use_worker=True)
    real_exec = asyncio.create_subprocess_exec
    procs = []

    async def fake_exec(*args, **kwargs):
        proc = await real_exec(_sys.executable, "-c", "import time; time.sleep(60)", **kwargs)
        procs.append(proc)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def scenario():
        task = asyncio.create_task(manager.update_prices())
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert procs and procs[0].returncode is not None  # worker was killed, no orphan
