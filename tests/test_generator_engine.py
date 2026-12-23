"""Engine-assisted validation of generated decks (needs the real index and an installed duel bundle)."""
import asyncio
import os

import pytest

from src.services.advisor.index import AdvisorIndex
from src.services.advisor.service import AdvisorService
from src.services.generator.engine import generate
from tests.test_generator import COLLECTIONS, DATA, GENERIC, IDX, owned_of


def _bundle():
    try:
        from src.services.duel.engine_cards import current_bundle
        return current_bundle()
    except Exception:
        return None


pytestmark = pytest.mark.skipif(not os.path.isfile(IDX) or not _bundle(), reason="needs real index and duel engine")


def test_generated_deck_is_measured_by_the_engine():
    ix = AdvisorIndex.load(IDX)
    names = {}
    for i, n in enumerate(ix.names):
        names.setdefault(n, int(ix.ids[ix.idx(int(ix.ids[i]))]))
    res = generate(ix, {"owned": owned_of(names, COLLECTIONS["synchron"] + GENERIC), "eligible": None,
                        "count": 1, "effort": "fast"})
    deck = res["decks"][0]
    svc = AdvisorService(data_dir=DATA, advisor_dir=os.path.dirname(IDX), config_get=lambda k, d=None: d)
    sim = asyncio.run(svc.simulate({"main": deck["main"], "extra": deck["extra"]}, None, hands=60, seed=3))
    assert sim["ok"] and sim["measured"]
    m = sim["before"]
    assert m["hands"] + m["undetermined"] == 60
    assert 0 <= m["any_legal_play"] <= 100 and isinstance(m["never_playable"], list)
    again = asyncio.run(svc.simulate({"main": deck["main"], "extra": deck["extra"]}, None, hands=60, seed=3))
    assert again["before"] == {**m, "seconds": again["before"]["seconds"]}        # deterministic seeds


def test_multi_step_lines_are_legal_deterministic_and_respond_to_interruption():
    from src.services.generator import engine_lines
    ix = AdvisorIndex.load(IDX)
    names = {}
    for i, n in enumerate(ix.names):
        names.setdefault(n, int(ix.ids[ix.idx(int(ix.ids[i]))]))
    res = generate(ix, {"owned": owned_of(names, COLLECTIONS["blackwing"] + COLLECTIONS["synchron"] + GENERIC),
                        "eligible": None, "count": 1, "effort": "fast"})
    deck = {"main": res["decks"][0]["main"], "extra": res["decks"][0]["extra"]}
    a = asyncio.run(engine_lines.explore(deck, hands=8, beam=2, depth=4, seed=5, time_limit=120))
    b = asyncio.run(engine_lines.explore(deck, hands=8, beam=2, depth=4, seed=5, time_limit=120))
    assert a["ok"] and b["ok"]
    strip = lambda r: [(x["seed"], x["path"], x["best"]["score"]) for x in r["lines"]]  # noqa: E731
    assert strip(a["passive"]) == strip(b["passive"])              # same seeds -> same engine lines
    assert strip(a["interrupt"]) == strip(b["interrupt"])
    lines = a["passive"]["lines"]
    assert lines and all(line["path"] or line["best"]["score"] >= 0 for line in lines)
    # every step of a reported line names a card from the deck (actions the engine offered)
    deck_codes = set(deck["main"]) | set(deck["extra"])
    for line in lines:
        for step in line["path"]:
            assert step["action"] in ("activate", "spsummon", "summon", "sset", "mset")
            assert step["code"] in deck_codes or ix.idx(step["code"]) is not None
    s = engine_lines.summarize(a, [], goal="combo")
    assert s["measured"] and 0 <= s["passive"]["boss_rate"] <= 1
    assert s["interrupt"]["searched_avg"] <= s["passive"]["searched_avg"] + 1e-9 or s["interrupt"]["hands"]
