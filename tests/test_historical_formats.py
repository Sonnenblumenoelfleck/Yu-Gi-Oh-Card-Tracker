"""Historical engine formats (roadmap phase D): a region and a day, and never more claimed than the data holds."""

import json
from types import SimpleNamespace

import pytest

from src.services.duel import decks, historical
from src.services.duel.formats import MR1, MR2, MR3, MR4, MR5, TYPE_LINK, TYPE_PENDULUM, TYPE_XYZ

FIRSTS = {"synchro": "2008-09-01", "xyz": "2011-07-01", "pendulum": "2014-08-01", "link": "2017-03-01"}


def test_bad_keys_and_days_are_refused():
    for wrong in ("historical:eu", "historical:xx:2010-01-01", "historical:eu:2010-13-01", "historical:eu:1990-01-01",
                  "historical:eu:2999-01-01", "historical:eu:2010-1-1"):
        with pytest.raises(ValueError):
            historical.parse(wrong)
    assert historical.parse("historical:ocg:2010-04-01") == ("ocg", "2010-04-01")


@pytest.mark.parametrize("day, flags, forbidden", [
    ("2005-04-01", MR1, TYPE_XYZ | TYPE_PENDULUM | TYPE_LINK),
    ("2010-04-01", MR1, TYPE_XYZ | TYPE_PENDULUM | TYPE_LINK),
    ("2012-01-01", MR2, TYPE_PENDULUM | TYPE_LINK),
    ("2015-01-01", MR3, TYPE_LINK),
    ("2018-01-01", MR4, 0),
])
def test_the_rule_of_a_day_follows_the_first_releases(day, flags, forbidden):
    got_flags, got_forbidden, name = historical.rules(day, FIRSTS)
    assert got_flags == flags and got_forbidden == forbidden
    assert ("Synchro" in name) == (day >= FIRSTS["synchro"] and day < FIRSTS["xyz"])


def test_from_april_2020_the_rule_is_mr5():
    assert historical.rules("2020-04-01", FIRSTS)[0] & MR5 == MR5


def test_the_ban_list_in_force_is_the_newest_on_or_before_the_day(tmp_path):
    for day, limit in (("2010-03-01", "forbidden"), ("2010-09-01", "limited"), ("2011-03-01", "semi-limited")):
        (tmp_path / f"TCG_{day}.json").write_text(json.dumps({"cards": {"55144522": limit}}))
    (tmp_path / "TCG.json").write_text(json.dumps({"cards": {"55144522": "unlimited"}}))
    assert decks.load_banlist("TCG", str(tmp_path), day="2010-08-31") == {55144522: 0}
    assert decks.load_banlist("TCG", str(tmp_path), day="2010-09-01") == {55144522: 1}
    assert decks.load_banlist("TCG", str(tmp_path), day="2009-01-01") == {}  # nothing in force yet: nothing assumed
    assert decks.load_banlist("TCG", str(tmp_path)) == {55144522: 2}  # without a day: the newest, as before
    # The owner's own historical list (an own list may not take the official name) counts for its day too.
    (tmp_path / "TCG-historical_2010-06-01.json").write_text(json.dumps({"cards": {"55144522": "unlimited"}}))
    assert decks.load_banlist("TCG", str(tmp_path), day="2010-07-01") == {55144522: 3}
    assert decks.load_banlist("TCG", str(tmp_path), day="2010-09-01") == {55144522: 1}
    assert decks.load_banlist("TCG", str(tmp_path)) == {55144522: 2}  # it is never the current one


def test_without_a_ban_list_of_its_time_the_format_is_incomplete_and_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(historical, "_edition_index", lambda: None)
    fmt = historical.build("historical:eu:2010-04-01")
    assert fmt.status == "incomplete" and "ban list in force on 2010-04-01" in fmt.note
    assert "behave as they do today" in fmt.note and fmt.banlist_prefix == "TCG" and fmt.banlist_day == "2010-04-01"
    (tmp_path / "data" / "banlists").mkdir(parents=True)
    (tmp_path / "data" / "banlists" / "TCG_2010-03-01.json").write_text(json.dumps({"cards": {}}))
    monkeypatch.setattr(historical, "_edition_index", lambda: SimpleNamespace(editions=[1], cards={}, card_release=lambda c, r: (None, "unknown", None)))
    monkeypatch.setattr(historical, "_firsts", lambda *a: FIRSTS)
    fmt = historical.build("historical:eu:2010-04-01")
    assert fmt.status == "experimental" and "ban list of 2010-03-01" in fmt.note  # never "supported": rulings differ
    assert fmt.pool_region == "eu" and fmt.pool_day == "2010-04-01"


def test_cards_released_later_are_refused_with_their_day():
    from src.services.duel.formats import DuelFormat
    fmt = DuelFormat("historical:eu:2010-04-01", "h", MR1, "TCG", pool_region="eu", pool_day="2010-04-01", main_min=1)

    class Resolver:
        def resolve(self, cid):
            return SimpleNamespace(name={1: "Old", 2: "New"}[cid], engine_code=cid, playable=True, method="id",
                                   to_dict=lambda: {"card_id": cid, "name": "x"})

    class Index:
        def get(self, code):
            return SimpleNamespace(type=0x21, is_extra=False, base_code=code, name=str(code))

    deck = decks.DeckList("D", [1, 2], [], [])
    pool = lambda cid: (True, "first released 2005-01-01") if cid == 1 else (False, "first released 2012-02-01")  # noqa: E731
    report = decks.validate_deck(deck, fmt, Index(), Resolver(), pool=pool)
    assert not report.ok and any("New (first released 2012-02-01)" in e for e in report.errors)
    assert not any("Old" in e for e in report.errors)


def test_the_setup_offers_the_historical_formats(client_setup):
    offer = client_setup["historical"]
    assert offer["pattern"] == "historical:<region>:<YYYY-MM-DD>" and {r["key"] for r in offer["regions"]} == {"eu", "na", "ocg"}


@pytest.fixture
def client_setup(client):  # noqa: F811
    return client.get("/api/v1/engine-duels/setup").json()


from tests.api_coverage_helpers import build_env, client, env  # noqa: E402,F401
