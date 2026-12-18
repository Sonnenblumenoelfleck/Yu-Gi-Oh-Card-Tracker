"""Chronological edition index and historical card pool filters (fictional sources + real data)."""
import json
import os

import pytest

from src.services.history import editions as E
from src.services.history.filters import HistoryFilter, compile_filter, era_ranges

A, B, C, D, NEW, UNKNOWN = 100001, 100002, 100003, 100004, 100005, 100006


def _write(base, rel, data):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(data, fh)


@pytest.fixture()
def data_dir(tmp_path):
    base = str(tmp_path / "data")
    cards = [{"id": cid, "name": f"Card {cid}", "type": "Effect Monster", "card_sets": []}
             for cid in (A, B, C, D, NEW, UNKNOWN)]
    # an alphabetically-later code released earlier (ZZZ before AAA) proves chronological ordering
    cards[0]["card_sets"] = [{"set_code": "ZZZ-EN001", "set_name": "Zeta Pack"}]
    cards.append({"id": 100007, "name": "Card 100007", "type": "Effect Monster",
                  "card_sets": [{"set_code": "NAP-EN001", "set_name": "NA Only Promo"}]})
    _write(base, "db/card_db.json", cards)
    ygo = {"format": "openyugi-ygojson-slim/2", "meta": {}, "sets": [
        {"id": "s-zeta", "name": {"en": "Zeta Pack", "de": "Zeta-Paket"}, "distribution": [], "formats": ["tcg"],
         "locales": {"de": {"prefix": "ZZZ-DE", "date": "2004-05-01", "language": "de", "cards": [[A, "001"]]},
                     "en": {"prefix": "ZZZ-EN", "date": None, "language": "en", "cards": [[A, "001"], [B, "002"]]},
                     "jp": {"prefix": "ZZZ-JP", "date": "2003-01-01", "language": "ja", "cards": [[A, "001"]]}}},
        {"id": "s-alpha", "name": {"en": "Alpha Starter Deck"}, "distribution": ["preconstructed"], "formats": ["tcg"],
         "locales": {"fr": {"prefix": "AAA-FR", "date": "2010-05-27", "language": "fr", "cards": [[C, "001"]]},
                     "en": {"prefix": "AAA-EN", "date": None, "language": "en", "cards": [[C, "001"]]}}},
        {"id": "s-same", "name": {"en": "Same Day Tin"}, "distribution": [], "formats": ["tcg"],
         "locales": {"it": {"prefix": "SDT-IT", "date": "2010-05-27", "language": "it", "cards": [[D, "001"]]}}},
        {"id": "s-new", "name": {"en": "Modern Reprint Box"}, "distribution": [], "formats": ["tcg"],
         "locales": {"de": {"prefix": "MRB-DE", "date": "2023-04-20", "language": "de",
                            "cards": [[NEW, "001"], [A, "002"]]}}},
        {"id": "s-undated", "name": {"en": "Mystery Promo"}, "distribution": ["promo"], "formats": ["tcg"],
         "locales": {"de": {"prefix": "MYS-DE", "date": None, "language": "de", "cards": [[UNKNOWN, "001"]]}}},
    ]}
    _write(base, "sources/history/ygojson_sets.json", ygo)
    _write(base, "sources/history/ygoprodeck_cardsets.json", [
        {"set_name": "Zeta Pack", "set_code": "ZZZ", "tcg_date": "2004-03-01"},
        {"set_name": "Alpha Starter Deck", "set_code": "AAA", "tcg_date": "2010-05-28"},
        {"set_name": "NA Only Promo", "set_code": "NAP", "tcg_date": "2001-01-01"},
    ])
    return base


@pytest.fixture()
def ix(data_dir, tmp_path):
    out = str(tmp_path / "editions.json.gz")
    res = E.run(data_dir, out, force=True)
    assert res["ok"]
    return E.EditionIndex.load(out)


def test_regional_dates_and_chronological_order(ix):
    zeta = ix.edition("s-zeta")
    assert zeta["dates"] == {"eu": "2004-05-01", "na": "2004-03-01", "ocg": "2003-01-01"}
    assert zeta["conf"]["eu"] == "verified"
    order = [ix.editions[i]["name"] for _d, i in ix.ordered("eu")]
    assert order.index("Zeta Pack") < order.index("Alpha Starter Deck")       # not alphabetical
    # a product without any European date only gets an inferred European date from the NA date
    nap = ix.edition("NAP")
    assert nap["dates"]["eu"] == "2001-01-01" and nap["conf"]["eu"] == "inferred"
    assert ix.edition("AAA")["type"] == "starter_deck"


def test_search_by_prefix_name_localized_name_and_year(ix):
    assert ix.search("ZZZ", "eu")[0]["name"] == "Zeta Pack"
    assert ix.search("zeta-paket", "eu")[0]["name"] == "Zeta Pack"
    assert any(e["name"] == "Alpha Starter Deck" for e in ix.search("2010", "eu"))
    assert ix.search("AAA", "eu")[0]["label"].startswith("AAA – Alpha Starter Deck – 2010")


def test_card_release_prefers_verified_regional_dates(ix):
    assert ix.card_release(A, "eu")[:2] == ("2004-05-01", "verified")
    assert ix.card_release(A, "ocg")[0] == "2003-01-01"
    assert ix.card_release(NEW, "ocg")[1] == "not_released"
    assert ix.card_release(UNKNOWN, "eu")[1] == "unknown"


def test_upto_filter_is_inclusive_and_includes_same_day_products(ix):
    rule = compile_filter(HistoryFilter(mode="upto", edition_a="s-alpha"), ix)
    assert not rule.errors and rule.hi == "2010-05-27"
    ok, _ = rule.eligible_cards([A, B, C, D, NEW, UNKNOWN])
    assert {A, C, D} <= ok              # the cut-off edition itself and the same-day tin are included
    assert NEW not in ok                # newer card never leaks in
    assert UNKNOWN not in ok            # unknown dates are never treated as legal
    assert rule.card_status(UNKNOWN)[1] == "unknown_date"


def test_other_modes(ix):
    def ok(spec):
        return compile_filter(spec, ix).eligible_cards([A, B, C, D, NEW])[0]
    assert ok(HistoryFilter(mode="from", edition_a="s-alpha")) == {C, D, NEW}
    assert ok(HistoryFilter(mode="between", edition_a="s-zeta", edition_b="s-alpha")) >= {A, C, D}
    assert NEW not in ok(HistoryFilter(mode="between", edition_a="s-zeta", edition_b="s-alpha"))
    assert ok(HistoryFilter(mode="before_date", date_b="2005-01-01")) == {A, B}
    assert ok(HistoryFilter(mode="date_range", date_a="2005-01-01", date_b="2011-01-01")) == {C, D}
    assert ok(HistoryFilter(mode="only", editions=["s-same"])) == {D}
    # excluding the only edition that printed a card removes it; A is still available from Zeta Pack
    assert ok(HistoryFilter(mode="exclude", exclude_editions=["s-new"])) == {A, B, C, D}
    na = compile_filter(HistoryFilter(mode="before_date", date_b="2004-03-31", region="na"), ix)
    assert na.eligible_cards([A, B])[0] == {A, B}
    strict_inferred = compile_filter(HistoryFilter(mode="before_date", date_b="2030-01-01", allow_inferred=False), ix)
    # English printings of a product with a verified European date are verified for Europe
    assert B in strict_inferred.eligible_cards([B])[0]
    # a card only printed in a product without any European date has an inferred date
    assert compile_filter(HistoryFilter(mode="before_date", date_b="2030-01-01"), ix).card_status(100007)[1] == \
        "inferred_date"
    assert 100007 not in strict_inferred.eligible_cards([100007])[0]


def test_reprints_logical_vs_strict_printing(ix):
    rule = compile_filter(HistoryFilter(mode="before_date", date_b="2010-12-31"), ix)
    assert rule.card_status(A)[0]                                   # logical: the card existed in 2004
    assert rule.printing_ok(A, "ZZZ-DE001", "DE")[0]                # the 2004 German printing
    assert not rule.printing_ok(A, "MRB-DE002", "DE")[0]            # the 2023 reprint is outside the period
    strict = compile_filter(HistoryFilter(mode="before_date", date_b="2010-12-31", eligibility="strict"), ix)
    assert strict.spec.eligibility == "strict"


def test_era_ranges_and_errors(ix):
    rng = era_ranges(ix, "eu")
    assert rng["5ds"][0] < rng["zexal"][0] < rng["arcv"][0] < rng["vrains"][0]
    assert compile_filter(HistoryFilter(mode="upto", edition_a="nope"), ix).errors
    assert compile_filter(HistoryFilter(mode="upto", edition_a="s-undated"), ix).errors
    assert compile_filter(HistoryFilter(mode="upto", edition_a="s-zeta"), None).errors


def test_index_is_rebuilt_only_when_sources_change(data_dir, tmp_path):
    out = str(tmp_path / "e.json.gz")
    assert E.run(data_dir, out)["built"]
    assert E.run(data_dir, out).get("unchanged")
    _write(data_dir, "sources/history/ygoprodeck_cardsets.json",
           [{"set_name": "Zeta Pack", "set_code": "ZZZ", "tcg_date": "2004-02-01"}])
    assert E.run(data_dir, out).get("built")


# ------------------------------------------------------------------ real release data
DATA = os.environ.get("OPENYUGI_ADVISOR_TEST_DATA") or os.path.join(os.getcwd(), "data")
HIST = os.path.join(DATA, "sources", "history", "ygojson_sets.json")


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    if not os.path.isfile(HIST):
        pytest.skip("no downloaded release sources (python -m src.services.history.sources)")
    out = str(tmp_path_factory.mktemp("ed") / "editions.json.gz")
    E.run(DATA, out, force=True)
    return E.EditionIndex.load(out)


def _first(real, kind_bit):
    import numpy as np

    from src.services.advisor.index import AdvisorIndex
    path = os.path.join(DATA, "advisor", "index.json.gz")
    if not os.path.isfile(path):
        pytest.skip("no advisor index")
    ix = AdvisorIndex.load(path)
    dates = [real.card_release(int(ix.ids[i]), "eu")[0] for i in np.flatnonzero(ix.kind & kind_bit)]
    return min(d for d in dates if d)


def test_real_cutoffs_are_chronological(real):
    dates = {}
    for code in ("LOB", "5DS1", "5DS3", "GENF", "DUEA", "COTD", "LD10"):
        e = real.edition(code)
        assert e is not None, code
        dates[code] = e["dates"]["eu"]
    assert dates["5DS3"] == "2010-05-27"
    assert list(dates.values()) == sorted(dates.values())
    gx = [e for e in real.search("Elemental Energy", "eu") if e["code"] == "EEN"]
    assert gx and "2005" <= gx[0]["date"] < "2006"


def test_real_5ds3_pool_has_no_later_mechanics(real):
    from src.services.advisor import vocab as V
    cutoff = real.edition("5DS3")["dates"]["eu"]
    assert _first(real, V.SYNCHRO) <= cutoff
    for bit in (V.XYZ, V.PENDULUM, V.LINK):
        assert _first(real, bit) > cutoff


def test_real_reprint_dates(real):
    rule = compile_filter(HistoryFilter(mode="upto", edition_a="5DS3"), real)
    dm = 46986414                                   # Dark Magician: 2002 card, reprinted in 2023
    assert rule.card_status(dm)[0]
    assert rule.printing_ok(dm, "LOB-G003", "DE")[0]
    assert not rule.printing_ok(dm, "LOB-DE005", "DE")[0]
    trooper = 22411609                              # first European print 2023
    assert not rule.card_status(trooper)[0]
