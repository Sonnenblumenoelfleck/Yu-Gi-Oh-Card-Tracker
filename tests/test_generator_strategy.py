"""Strategy-first construction: decks never borrow unrelated engines, mixed strategies need real
cross-links, required mechanics are met with the strategy's own cards, and complete decks are
evaluated by their engine graph (real card index)."""
from collections import Counter

import pytest

from src.services.advisor import vocab as V
from src.services.generator.engine import generate
from tests.test_generator import COLLECTIONS, GENERIC, check_invariants, owned_of, real, real_only  # noqa: F401


def _archs(ix, cards):
    out = Counter()
    for c in cards:
        for a in ix.archetypes_of(ix.idx(c)):
            out[a] += 1
    return out


def _cards_of(ix, deck, arch):
    return [c for c in deck["main"] + deck["extra"] if arch in ix.archetypes_of(ix.idx(c))]


@real_only
def test_unrelated_engines_are_never_combined(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["gladiator"] + COLLECTIONS["volcanic"] + GENERIC)
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 5, "effort": "balanced", "time_budget": 20}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    assert res["decks"]
    for d in res["decks"]:
        a = _archs(ix, d["main"] + d["extra"])
        glad, volc = a.get("Gladiator Beast", 0), a.get("Volcanic", 0)
        assert not (glad >= 2 and volc >= 2), f"{d['name']}: {dict(a)}"
    assert not any(s["key"].startswith("mixed:") and "Volcanic" in s["key"] and "Gladiator" in s["key"]
                   for s in res["analysis"]["strategies"])


@real_only
def test_small_engine_is_reported_not_padded_with_another_engine(real):
    ix, names, ban = real
    glad = owned_of(names, COLLECTIONS["gladiator"])
    small = dict(list(glad.items())[:8])                        # a few Gladiator cards only
    owned = dict(small)
    owned.update(owned_of(names, COLLECTIONS["volcanic"]))     # plus a complete unrelated engine
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 3, "effort": "fast",
           "archetype": "Gladiator Beast"}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    gl = [d for d in res["decks"] if _cards_of(ix, d, "Gladiator Beast")]
    for d in gl:
        assert not _cards_of(ix, d, "Volcanic"), f"{d['name']} borrowed Volcanic cards"
        assert d["incomplete"] or d["composition"].get("filler") or len(d["main"]) >= 40


@real_only
def test_required_mechanic_is_met_with_the_strategys_own_cards(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["gladiator"] + COLLECTIONS["synchron"] + GENERIC)
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 3, "effort": "balanced", "time_budget": 20,
           "mechanics": {"states": {"synchro": "required"}}}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    assert res["decks"]
    for d in res["decks"]:
        assert not d["unmet_requirements"], d["name"]
        syn = [c for c in d["extra"] if int(ix.kind[ix.idx(c)]) & V.SYNCHRO]
        assert len(syn) >= 2
        # never a Gladiator Beast deck with a borrowed Synchron engine (or the reverse): Tuners and
        # Synchros come from the deck's own engine or are archetype-free generic cards
        glad, synchron = len(_cards_of(ix, d, "Gladiator Beast")), len(_cards_of(ix, d, "Synchron"))
        assert not (glad >= 4 and synchron >= 4), f"{d['name']}: {glad} Gladiator Beast, {synchron} Synchron"
        routes = {r["card_id"]: r["materials"] for r in d["explanation"]["narrative"]["summoning_routes"]}
        assert all(routes.get(c) for c in syn), "every Synchro needs materials from the deck"


@real_only
def test_mixed_strategies_require_cross_links_and_decks_report_engine_structure(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["synchron"] + COLLECTIONS["blackwing"] + GENERIC)
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 3, "effort": "balanced", "time_budget": 20}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    for s in res["analysis"]["strategies"]:
        if s["key"].startswith("mixed:"):
            assert "link" in " ".join(s["reasons"]), s
    top = res["decks"][0]
    eg = top["engine_graph"]
    assert eg["routes"] > 0 and eg["payoffs_reached"] >= 2, eg
    comp = top["composition"]
    assert sum(comp.values()) == len(top["main"]) + len(top["extra"])
    assert comp.get("core", 0) >= 15 and "other engine" not in comp


@real_only
@pytest.mark.parametrize("extra", ["none", "auto"])
def test_each_strategy_deck_is_strategically_pure(real, extra):
    """Every proposal from a multi-engine collection is built around one engine (or a validated
    shared strategy): at most 3 copies of any second unrelated named engine."""
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["volcanic"] + COLLECTIONS["salamangreat"] + COLLECTIONS["blackwing"] +
                     COLLECTIONS["gladiator"] + GENERIC)
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 5, "effort": "fast",
           "mechanics": {"extra_deck": extra}}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    engines = ("Volcanic", "Salamangreat", "Blackwing", "Gladiator Beast")
    for d in res["decks"]:
        a = _archs(ix, d["main"] + d["extra"])
        big = [e for e in engines if a.get(e, 0) >= 4]
        assert len(big) <= 1 or (d["strategy_kind"] in ("mixed", "mechanic")), f"{d['name']} {d['strategy']}: {dict(a)}"
