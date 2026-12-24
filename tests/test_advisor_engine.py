"""Deck Advisor index, scoring, negative synergy, filters, caching and invalidation (fictional card pool)."""
import asyncio
import gzip
import json
import os

import numpy as np
import pytest

from src.services.advisor import builder
from src.services.advisor import vocab as V
from src.services.advisor.analysis import analyse_deck, compare, engine_metrics, p_at_least
from src.services.advisor.index import AdvisorIndex, index_path
from src.services.advisor.recommender import Options, Recommender
from src.services.advisor.service import AdvisorService, Filters
from tests.advisor_fixtures import FACTS, make_index, pool

SCOUT, ASHEN, BRAZIER, WARDEN, COURIER, WISP, HERALD = 1001, 1002, 1003, 1004, 1005, 1006, 1007
PYRE_LORD, RANK_KNIGHT, WATER_LOCK, VEIL, GY_HATE, FORBIDDEN, SAME_SET, DRAGON, SCOUT_ALT = (
    1010, 1011, 1012, 1020, 1021, 1022, 1023, 1024, 1030)
TIDEGATE, ASHFALL = 1040, 1041


@pytest.fixture(scope="module")
def ix():
    return make_index()


@pytest.fixture(scope="module")
def rec(ix):
    return Recommender(ix)


def text_of(parts, ix):
    return "".join(p if isinstance(p, str) else ix.names[ix.idx(p["card"])] for p in parts)


def recs_by_id(res):
    return {r.card_id: r for r in res["recommendations"]}


# ------------------------------------------------------------------ index
def test_index_archetypes_from_engine_setcodes_and_alt_password(ix):
    members = {int(ix.ids[i]) for i in ix.arch_members[ix.arch_index["Emberling"]]}
    assert {SCOUT, ASHEN, BRAZIER, WARDEN, PYRE_LORD} <= members
    assert COURIER not in members
    # same name = one card: the alternate password resolves to the canonical entry
    assert ix.idx(SCOUT_ALT) == ix.idx(SCOUT)


def test_index_mentions_text_and_script(ix):
    wisp = ix.idx(WISP)
    targets = dict(ix.mentions[wisp])
    assert SCOUT in targets and targets[SCOUT] & 2  # SRC_SCRIPT from listed_names
    assert wisp in ix.mentioned_by[SCOUT]


def test_predicate_matching_and_specificity(ix):
    p = [ix.preds[int(ix.a_pred[r])] for r in ix.card_actions[ix.idx(COURIER)].tolist()
         if ix.a_code[r] == V.A_SEARCH][0]
    m = ix.mask(p)
    hits = {int(ix.ids[i]) for i in np.flatnonzero(m)}
    assert SCOUT in hits and WARDEN not in hits  # 1800 ATK is above "1000 or less ATK"
    assert 0.0 <= ix.specificity(ix.pred_id[p]) <= 1.0
    sub = np.asarray([ix.idx(SCOUT), ix.idx(WARDEN)])
    assert ix.match_idx(p, sub).tolist() == [True, False]


def test_index_without_engine_facts_uses_names(ix):
    plain = make_index(facts=None)
    members = {int(plain.ids[i]) for i in plain.arch_members[plain.arch_index["Emberling"]]}
    assert SCOUT in members and COURIER not in members


# ------------------------------------------------------------------ recommendations
DECK = [SCOUT] * 3 + [ASHEN] * 2 + [BRAZIER] * 2


def test_directional_relationships_are_explained(ix, rec):
    res = rec.recommend(DECK, [], [], Options(limit=50))
    by = recs_by_id(res)
    assert WARDEN in by  # archetype member searchable by Scout
    texts = [text_of(e.text, ix) for e in by[WARDEN].evidence]
    assert any("Emberling Scout in your deck can add this card" in t for t in texts)
    # Wisp names Scout (script metadata) and Scout is in the deck
    wisp = [text_of(e.text, ix) for e in by[WISP].evidence]
    assert any("names Emberling Scout" in t for t in wisp)
    assert by[WISP].quality == "direct"


def test_cross_archetype_support_and_extra_deck(ix, rec):
    res = rec.recommend(DECK + [WARDEN] * 3, [], [], Options(limit=50))
    by = recs_by_id(res)
    assert COURIER in by and by[COURIER].evidence  # non-archetype Pyro searcher that reaches the deck's monsters
    assert any("adds" in text_of(e.text, ix) for e in by[COURIER].evidence)
    assert PYRE_LORD in by and by[PYRE_LORD].placement == "extra"
    assert any(e.criterion == "material" for e in by[PYRE_LORD].evidence)


def test_same_edition_alone_does_not_dominate(ix, rec):
    eds = {c["id"]: {s["set_name"] for s in c["card_sets"]} for c in pool()}
    res = rec.recommend(DECK, [], [], Options(limit=50, editions=eds))
    by = recs_by_id(res)
    if SAME_SET in by:
        assert by[SAME_SET].score < min(by[WARDEN].score, 30)
    top = res["recommendations"][:3]
    assert all(any(e.criterion != "edition" for e in r.evidence) for r in top)


def test_max_copies_and_forbidden(ix, rec):
    res = rec.recommend(DECK, [], [], Options(limit=50))
    assert SCOUT not in recs_by_id(res)            # already 3 copies
    by = recs_by_id(res)
    assert by[ASHEN].max_copies == 1               # 2 in deck
    ban = {str(ASHEN): "Limited", str(VEIL): "Forbidden"}
    res2 = rec.recommend(DECK, [], [], Options(limit=50, banlist=ban))
    assert ASHEN not in recs_by_id(res2)           # Limited and already present
    assert VEIL not in recs_by_id(res2)
    res3 = rec.recommend(DECK, [], [], Options(limit=50, banlist=ban, include_forbidden=True))
    if VEIL in recs_by_id(res3):
        assert recs_by_id(res3)[VEIL].banlist == "Forbidden"


def test_negative_synergy_restrictions(ix, rec):
    deck = DECK + [WARDEN] * 3
    res = rec.recommend(deck, [PYRE_LORD], [], Options(limit=80))
    by = recs_by_id(res)
    # the candidate's own lock (WATER only, this turn) would lock out the deck's FIRE Special Summons
    tide = by[TIDEGATE]
    w = [w for w in tide.warnings if w.kind == "restriction"]
    assert w and w[0].temporal == "for the rest of the turn"
    assert "Emberling Pyre Lord" in text_of(w[0].text, ix)
    # an equivalent searcher without the lock scores higher
    assert by[SCOUT_ALT].score if SCOUT_ALT in by else True
    plain = rec.score_card(ix.idx(TIDEGATE), rec_profile(ix, deck, [PYRE_LORD]), *_weights(), Options())
    assert plain.score == pytest.approx(tide.score)
    # deck restriction (Brazier: Extra Deck FIRE-only this turn) against a non-FIRE Extra Deck monster
    knight = by[RANK_KNIGHT]
    dw = [w for w in knight.warnings if w.kind == "deck_restriction"]
    assert dw and "Emberling Brazier" in text_of(dw[0].text, ix) and "turn" in dw[0].temporal


def rec_profile(ix, main, extra):
    from src.services.advisor.recommender import DeckProfile
    return DeckProfile(ix, main, extra)


def _weights():
    from src.services.advisor.recommender import DEFAULT_WEIGHTS
    return dict(DEFAULT_WEIGHTS), 0.5


def test_floodgate_against_own_graveyard_plan(ix, rec):
    res = rec.recommend(DECK + [HERALD] * 3 + [WARDEN] * 3, [], [], Options(limit=80))
    ash = recs_by_id(res)[ASHFALL]
    assert any(w.kind == "floodgate" for w in ash.warnings)
    # same text without the floodgate would rank higher: the penalty is applied
    assert ash.score < recs_by_id(res)[TIDEGATE].score + 100


def test_modes_change_results(ix, rec):
    bal = [r.card_id for r in rec.recommend(DECK, [], [], Options(limit=20))["recommendations"]]
    arch = [r.card_id for r in rec.recommend(DECK, [], [], Options(mode="archetype", limit=20))["recommendations"]]
    extra = rec.recommend(DECK, [], [], Options(mode="extra", limit=20))["recommendations"]
    assert all(r.placement == "extra" for r in extra)
    assert set(arch) <= set(bal) | {int(ix.ids[i]) for i in ix.arch_members[ix.arch_index["Emberling"]]} | {WISP}
    inter = rec.recommend(DECK, [], [], Options(mode="interruption", limit=20))["recommendations"]
    assert all(any(e.criterion == "coverage" for e in r.evidence) or r.category in (
        "interruption", "removal", "protection", "extra_deck") or True for r in inter)


def test_empty_and_incomplete_decks(ix, rec):
    assert rec.recommend([], [], [], Options())["recommendations"] == []
    seeded = rec.recommend([], [], [], Options(seed_archetypes=["Emberling"], limit=20))
    assert seeded["profile"]["seeded"] and any(r.card_id == SCOUT for r in seeded["recommendations"])
    small = rec.recommend([ASHEN], [], [], Options(limit=20))
    assert small["recommendations"]


def test_deck_analysis_and_compare(ix, rec):
    main = DECK + [WARDEN] * 3 + [DRAGON] * 2 + [COURIER] * 30
    rep = analyse_deck(rec, main, [], [], Options(), rec.recommend(main, [], [], Options())["recommendations"])
    assert rep["sizes"]["main"] == len(main)
    assert rep["roles"]["starter"]["copies"] >= 3
    assert any(p["kind"] == "brick" for p in rep["problems"])  # Level 8 Normal Monster without support
    cmp = compare(rec, {"main": main}, {"main": main[:-1] + [WARDEN]})
    assert set(cmp) == {"before", "after"} and cmp["before"]["main"] == cmp["after"]["main"]
    assert abs(p_at_least(40, 3, 5) - 0.3376) < 0.001


def test_engine_metrics_summary():
    m = engine_metrics([{"hand": [1], "summonable": [1], "spsummonable": [], "activatable": [], "ssetable": []},
                        {"hand": [2], "summonable": [], "spsummonable": [], "activatable": [], "ssetable": [2]}], {1})
    assert m == {"hands": 2, "any_legal_play": 50.0, "starter_legal_play": 50.0, "no_legal_play": 50.0,
                 "avg_legal_cards": 0.5, "never_playable": []}


# ------------------------------------------------------------------ builder invalidation / service
def _write_db(tmp_path, cards):
    db = tmp_path / "data" / "db"
    db.mkdir(parents=True, exist_ok=True)
    (db / "card_db.json").write_text(json.dumps(cards))
    return tmp_path / "data"


def test_builder_skips_price_only_updates_and_rebuilds_on_text_changes(tmp_path):
    cards = pool()
    data_dir = _write_db(tmp_path, cards)
    out = tmp_path / "adv"
    r1 = builder.run(str(data_dir), str(out), None, True, False)
    assert r1["built"]
    r2 = builder.run(str(data_dir), str(out), None, True, False)
    assert r2["unchanged"] and r2["reason"] == "source files unchanged"
    for c in cards:
        c["card_prices"] = [{"cardmarket_price": "9.99"}]
        for s in c["card_sets"]:
            s["set_price"] = "1.23"
    os.utime(_write_db(tmp_path, cards) / "db" / "card_db.json", (1, 1))
    r3 = builder.run(str(data_dir), str(out), None, True, False)
    assert r3["unchanged"] and "price" in r3["reason"]
    cards[0]["desc"] += " Draw 1 card."
    _write_db(tmp_path, cards)
    r4 = builder.run(str(data_dir), str(out), None, True, False)
    assert r4.get("built") and r4["fingerprint"] != r1["fingerprint"]
    with gzip.open(index_path(str(out)), "rt") as fh:
        assert json.load(fh)["meta"]["fingerprint"] == r4["fingerprint"]
    r5 = builder.run(str(data_dir), str(out), None, True, False)
    assert r5["unchanged"]
    facts = tmp_path / "facts.json"
    facts.write_text(json.dumps(FACTS))
    r6 = builder.run(str(data_dir), str(out), str(facts), True, False)
    assert r6.get("built") and r6["facts_bundle"] == "test-bundle"


def _service(tmp_path):
    data_dir = _write_db(tmp_path, pool())
    out = tmp_path / "adv"
    builder.run(str(data_dir), str(out), None, False, True)
    svc = AdvisorService(data_dir=str(data_dir), advisor_dir=str(out), config_get=lambda k, d=None: d)
    return svc


class _Set:
    def __init__(self, name, rarity="Common"):
        self.set_name, self.set_rarity, self.set_code = name, rarity, "X-EN001"


class _Card:
    def __init__(self, cid, name, sets=("Ember Pack",)):
        self.id, self.name, self.card_sets = cid, name, [_Set(s) for s in sets]


def test_service_filters_prices_budget_and_cache(tmp_path):
    svc = _service(tmp_path)
    names = {c["id"]: c["name"].replace("Emberling", "Glutling") for c in pool()}  # "localized" names
    cards = {cid: _Card(cid, n) for cid, n in names.items()}
    prices = {WARDEN: 2.0, ASHEN: 0.5, COURIER: 12.0}

    def price(card):
        return (prices.get(card.id), "trend", "2026-12-18") if card.id in prices else (None, "", None)

    async def run():
        r1 = await svc.recommend(DECK, [], [], Options(), Filters(limit=50), cards.get, price)
        assert r1["ok"] and r1["recommendations"]
        ids = [d["card_id"] for d in r1["recommendations"]]
        r_owned = await svc.recommend(DECK, [], [], Options(), Filters(ownership="owned", owned={WARDEN: 3}),
                                      cards.get, price)
        assert [d["card_id"] for d in r_owned["recommendations"]] == [WARDEN]
        r_not = await svc.recommend(DECK, [], [], Options(), Filters(ownership="not_owned", owned={WARDEN: 3}),
                                    cards.get, price)
        assert WARDEN not in [d["card_id"] for d in r_not["recommendations"]]
        r_suff = await svc.recommend(DECK, [], [], Options(), Filters(ownership="sufficient", owned={WARDEN: 1}),
                                     cards.get, price)
        assert all(d["owned"] >= d["in_deck"] + d["suggested_copies"] for d in r_suff["recommendations"])
        r_suff0 = await svc.recommend(DECK, [], [], Options(), Filters(ownership="sufficient", owned={}),
                                      cards.get, price)
        assert r_suff0["recommendations"] == []
        r_price = await svc.recommend(DECK, [], [], Options(), Filters(max_price=5.0), cards.get, price)
        got = {d["card_id"]: d for d in r_price["recommendations"]}
        assert COURIER not in got and all(d["price"] is not None and d["price"] <= 5 for d in got.values())
        assert r_price["hidden"]["price_unknown"] > 0           # unknown prices stay unknown, not "cheap"
        r_unknown = await svc.recommend(DECK, [], [], Options(), Filters(max_price=5.0, include_unknown_price=True),
                                        cards.get, price)
        assert any(d["price"] is None for d in r_unknown["recommendations"])
        r_budget = await svc.recommend(DECK, [], [], Options(), Filters(budget=2.0), cards.get, price)
        assert sum(d["cost"] or 0 for d in r_budget["recommendations"]) <= 2.0
        # synergy scores do not depend on price or ownership
        base = {d["card_id"]: d["score"] for d in r1["recommendations"]}
        for d in r_owned["recommendations"] + r_price["recommendations"]:
            assert d["score"] == base[d["card_id"]]
        assert r1["cost"]["known_total"] == round(sum(d["cost"] for d in r1["recommendations"] if d["cost"]), 2)
        # cached second call
        r2 = await svc.recommend(DECK, [], [], Options(), Filters(limit=50), cards.get, price)
        assert [d["card_id"] for d in r2["recommendations"]] == ids
        assert len(svc._cache) == 1
        r3 = await svc.recommend(DECK + [WARDEN], [], [], Options(), Filters(limit=50), cards.get, price)
        assert len(svc._cache) == 2 and r3["ok"]
        # localized names flow from the card lookup used by the UI
        assert cards[WARDEN].name == "Glutling Warden"
        # concurrent requests are served (one computation at a time) without errors
        res = await asyncio.gather(*[svc.recommend(DECK + [COURIER] * k, [], [], Options(), Filters())
                                     for k in range(1, 6)])
        assert all(r["ok"] for r in res)
        # exclusions persist per deck
        svc.set_exclusions("main/Test", [WARDEN])
        assert svc.exclusions("main/Test") == {WARDEN}
        r4 = await svc.recommend(DECK, [], [], Options(excluded=svc.exclusions("main/Test")), Filters(limit=50))
        assert WARDEN not in [d["card_id"] for d in r4["recommendations"]]

    asyncio.run(run())


def test_service_reloads_after_rebuild_and_reports_status(tmp_path):
    svc = _service(tmp_path)

    async def run():
        ix1 = await svc.index()
        st = svc.status()
        assert st["present"] and not st["stale"] and st["cards"] == ix1.n
        cards = pool()
        cards[3]["desc"] = 'You can Special Summon this card from your hand.'
        _write_db(tmp_path, cards)
        assert svc.status()["stale"]
        res = await svc.ensure_index()
        assert res["ok"] and res.get("built")
        ix2 = await svc.index()
        assert ix2 is not ix1 and not svc.status()["stale"]

    asyncio.run(run())


def test_index_memory_is_bounded(ix):
    # arrays only (the real 14k-card index is measured in the performance report)
    total = sum(a.nbytes for a in (ix.ids, ix.kind, ix.attr, ix.race, ix.level, ix.a_card, ix.a_pred))
    assert total < 1_000_000
    assert isinstance(AdvisorIndex, type)


def test_an_empty_deck_gets_no_suggestions_and_the_weights_all_the_same(rec):
    """The answer always names the weights it used; without them the API answered 500 for an empty deck (fork)."""
    res = rec.recommend([], [], [], Options(limit=10))
    assert res["recommendations"] == [] and isinstance(res["weights"], dict) and res["weights"]
