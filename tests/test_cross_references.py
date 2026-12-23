"""TCGTracking's open API as a source of CardTrader's Cardmarket numbers. Invented sets and products."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from src.services import cross_references as xr
from src.services.sources import SOURCES, Response, SourceClient, SourceError, SourceStore
from tests.test_sources import settings


def page(set_id, n=3, cardmarket=True):
    return {"set_id": set_id, "products": [
        {"id": set_id * 100 + i, "name": f"Card {i}", "number": f"INV{set_id}-EN{i:03}", "rarity": "Rare",
         "cardmarket_id": set_id * 1000 + i if cardmarket else None} for i in range(n)]
        + [{"id": set_id * 100 + 99, "name": "Booster Box", "number": None, "rarity": None}]}


@pytest.fixture
def make(tmp_path):
    clock, calls, fail = SimpleNamespace(now=datetime(2026, 12, 22, tzinfo=timezone.utc)), [], {}
    listing = {"sets": [{"id": s, "name": f"Set {s}", "product_count": 4, "products_modified": "2026-12-01"} for s in (7, 8)]}
    pages = {f"{xr.TCGTRACKING}v1/2/sets": listing,
             **{f"{xr.TCGTRACKING}v1/2/sets/{s}/cards": page(s) for s in (7, 8)}}

    async def site(url, params, headers):
        calls.append(url)
        return Response(fail.get(url, 200), {}, json.dumps(pages[url]).encode())

    async def sleep(_):
        return None

    client = SourceClient(SourceStore(str(tmp_path)), settings({"updates": {"sources": {"tcgtracking": True}}}), site, sleep,
                          lambda: clock.now)
    return SimpleNamespace(job=xr.CrossReferences(client), store=client.store, pages=pages, listing=listing,
                           calls=calls, fail=fail, clock=clock)


def test_the_source_is_known_and_has_its_own_pause():
    source = SOURCES["tcgtracking"]
    assert source.hosts == ("openapi.tcgtracking.com",) and source.pause >= 1.0
    assert SourceClient.source_for(f"{xr.TCGTRACKING}v1/2/sets").key == "tcgtracking"


def test_rows_keep_numbered_products_only():
    rows = xr.card_rows(page(7, 2))
    assert rows == [[700, 7000, "INV7-EN000", "Rare"], [701, 7001, "INV7-EN001", "Rare"]]
    assert xr.card_rows(page(7, 1, cardmarket=False)) == [[700, None, "INV7-EN000", "Rare"]]


def test_a_cardmarket_number_named_for_two_different_numbers_is_left_out():
    document = {"sets": {"7": {"rows": [[1, 50, "A-EN001", "Rare"], [2, 50, "A-EN002", "Rare"], [3, 51, "A-EN003", "Rare"],
                                        [4, 51, "A-EN003", "Rare"]]}}}
    assert xr.links_of(document) == {3: 51, 4: 51}


def test_only_changed_sets_are_asked_again(make):
    result = asyncio.run(make.job.refresh())
    assert result["sets"] == 2 and result["products"] == 6 and result["with_cardmarket"] == 6
    make.calls.clear()
    make.listing["sets"][1]["products_modified"] = "2026-12-20"
    make.clock.now += timedelta(days=7)
    asyncio.run(make.job.refresh())
    assert [u for u in make.calls if u.endswith("/cards")] == [f"{xr.TCGTRACKING}v1/2/sets/8/cards"]


def test_a_failing_source_keeps_the_last_good_answer(make):
    asyncio.run(make.job.refresh())
    make.listing["sets"][0]["products_modified"] = "2026-12-21"
    make.fail[f"{xr.TCGTRACKING}v1/2/sets/7/cards"] = 503
    make.clock.now += timedelta(days=7)
    with pytest.raises(SourceError):
        asyncio.run(make.job.refresh())
    rows = make.store.read(xr.DOCUMENT)["sets"]["7"]["rows"]
    assert len(rows) == 3  # the old answer is still there


def test_a_list_that_shrinks_replaces_nothing(make):
    asyncio.run(make.job.refresh())
    make.listing["sets"][1]["products_modified"] = "2026-12-20"
    make.pages[f"{xr.TCGTRACKING}v1/2/sets/8/cards"] = page(8, 0)
    make.clock.now += timedelta(days=7)
    with pytest.raises(SourceError, match="only 3 products"):
        asyncio.run(make.job.refresh())
    assert xr.summary(make.store.read(xr.DOCUMENT)) == (6, 6)


def test_off_by_default_means_no_request(make):
    make.job.client.settings = settings()  # never chosen: opt-in source stays off
    with pytest.raises(SourceError, match="switched off"):
        asyncio.run(make.job.refresh())
    assert make.calls == []


def test_switched_off_means_no_request(make, monkeypatch):
    off = settings()
    off.update(sources={"tcgtracking": False})
    make.job.client.settings = off
    with pytest.raises(SourceError, match="switched off"):
        asyncio.run(make.job.refresh())
    assert make.calls == []
