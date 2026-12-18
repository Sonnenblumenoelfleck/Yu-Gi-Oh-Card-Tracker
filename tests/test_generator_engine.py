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
