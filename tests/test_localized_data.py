"""YAML Yugi through the update scheduler: conditional download, a check before the swap, supplements per language,
and a hook that never asks the network. The file content is invented."""

import asyncio
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from src.services.localized_data import LocalCopy, LocalizedData
from src.services.multisource.downloader import DownloadError
from src.services.multisource.yaml_yugi import YAML_YUGI_CARDS_URL
from src.services.sources import SOURCES, Response, SourceClient, SourceError, SourceStore
from tests.test_sources import settings


class Catalog:
    def __init__(self):
        self.applied, self.hook = [], None

    def database_languages(self):
        return ["en", "de"]

    async def apply_supplements(self, language):
        self.applied.append(language)
        return 3

    def set_post_merge_hook(self, hook):
        self.hook = hook


def refuse_empty(path):
    with open(path) as handle:
        if not json.load(handle):
            raise ValueError("no cards")


@pytest.fixture
def make(tmp_path):
    calls, answers = [], []

    async def site(url, params, headers):
        calls.append((url, dict(headers)))
        return answers.pop(0)

    async def sleep(_):
        return None

    client = SourceClient(SourceStore(str(tmp_path / "sources")), settings(), site, sleep,
                          lambda: datetime(2026, 12, 22, tzinfo=timezone.utc))
    catalog = Catalog()
    data = LocalizedData(lambda: catalog, client, data_dir=str(tmp_path), validator=refuse_empty)
    return SimpleNamespace(data=data, catalog=catalog, calls=calls, answers=answers, tmp=tmp_path, client=client)


def body(cards):
    return json.dumps(cards).encode()


def test_the_source_is_known_and_polite():
    source = SOURCES["yaml_yugi"]
    assert source.hosts == ("dawnbrandbots.github.io",) and source.pause >= 1.0
    assert SourceClient.source_for(YAML_YUGI_CARDS_URL).key == "yaml_yugi"


def test_a_new_file_is_checked_stored_and_applied_to_every_language(make):
    make.answers.append(Response(200, {"ETag": '"v1"'}, body([{"konami_id": 1}])))
    result = asyncio.run(make.data.refresh())
    assert result == {"changed": True, "languages": {"en": 3, "de": 3}} and make.catalog.applied == ["en", "de"]
    stored = make.data.updater.yy_path
    assert json.load(open(stored)) == [{"konami_id": 1}]
    assert json.load(open(stored + ".meta.json"))["etag"] == '"v1"'


def test_an_unchanged_file_is_not_downloaded_again(make):
    make.answers += [Response(200, {"ETag": '"v1"'}, body([{"konami_id": 1}])), Response(304, {}, b"")]
    asyncio.run(make.data.refresh())
    make.catalog.applied.clear()
    result = asyncio.run(make.data.refresh())
    assert make.calls[1][1].get("If-None-Match") == '"v1"'
    assert result == {"changed": False, "languages": {}} and make.catalog.applied == []


def test_a_refused_file_leaves_the_last_good_one(make):
    make.answers += [Response(200, {"ETag": '"v1"'}, body([{"konami_id": 1}])), Response(200, {"ETag": '"v2"'}, body([]))]
    asyncio.run(make.data.refresh())
    with pytest.raises(SourceError, match="download refused"):
        asyncio.run(make.data.refresh())
    assert json.load(open(make.data.updater.yy_path)) == [{"konami_id": 1}]
    assert not os.path.exists(make.data.updater.yy_path + ".download")


def test_the_hook_reads_the_local_copy_and_never_the_network(make):
    make.data.install()
    assert make.catalog.hook == make.data.updater.supplement
    assert isinstance(make.data.updater.downloader, LocalCopy)
    with pytest.raises(DownloadError, match="not been downloaded yet"):
        LocalCopy().fetch(YAML_YUGI_CARDS_URL, str(make.tmp / "missing.json"))
    assert make.calls == []


def test_switched_off_means_no_request(make):
    off = settings()
    off.update(sources={"yaml_yugi": False})
    make.client.settings = off
    with pytest.raises(SourceError, match="switched off"):
        asyncio.run(make.data.refresh())
    assert make.calls == []


def test_the_job_follows_the_catalog_switch(make):
    (job,) = make.data.jobs()
    assert (job.key, job.source, job.setting) == ("yaml_yugi", "yaml_yugi", "catalog")


def test_the_check_gets_an_absolute_path(make, monkeypatch):
    seen = []
    monkeypatch.chdir(make.tmp)
    data = LocalizedData(lambda: make.catalog, make.client, data_dir="relative", validator=lambda p: seen.append(p))
    make.answers.append(Response(200, {}, body([{"konami_id": 1}])))
    asyncio.run(data.refresh())
    assert seen and os.path.isabs(seen[0])
