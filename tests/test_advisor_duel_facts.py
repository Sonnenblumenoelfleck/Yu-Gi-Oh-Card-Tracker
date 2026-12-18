# SPDX-License-Identifier: AGPL-3.0-or-later
# (imports the AGPL duel_service package; see docs/DuelEngine-Licensing.md)
"""Engine-side helpers of the Deck Advisor: static card facts and engine-measured opening hands."""
import asyncio

from duel_service.card_facts import extract, scan_script
from tests.duel_scenario import engine_bundle, requires_engine

CONSTS = {"SET_EMBER": 0x500, "CARD_TORCH": 12345678, "TOKEN_ASH": 12345679, "ATTRIBUTE_FIRE": 4}

SCRIPT = """
local s,id=GetID()
function s.initial_effect(c)
	Xyz.AddProcedure(c,aux.FilterBoolFunctionEx(Card.IsSetCard,SET_EMBER),4,2)
	local e1=Effect.CreateEffect(c)
	e1:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)
	e1:SetType(EFFECT_TYPE_QUICK_O)
	c:RegisterEffect(e1)
end
s.listed_series={SET_EMBER}
s.listed_names={id,CARD_TORCH,TOKEN_ASH,88888888}
function s.filter(c) return Duel.GetOperationInfo(0,CATEGORY_NEGATE) end
"""


def test_scan_script_reads_declared_metadata_only():
    f = scan_script(SCRIPT, 11111111, CONSTS)
    assert f["names"] == sorted([12345678, 12345679, 88888888])      # own id excluded, constants resolved
    assert f["series"] == [0x500] and f["mat_series"] == [0x500] and f["procs"] == ["xyz"]
    assert f["cat"] == ["SEARCH", "TOHAND"]                            # NEGATE is only checked, not declared
    assert "quick" in f["flags"]


@requires_engine
def test_extract_from_installed_bundle():
    data = extract(engine_bundle())
    assert data["format"] == "openyugi-card-facts/1" and data["scripts_scanned"] > 10000
    trooper = data["cards"]["22411609"]                                # Volcanic Trooper
    assert 0x32 in trooper["set"] and 0x32 in trooper["series"]
    assert data["setnames"]["0x32"] == "Volcanic"


@requires_engine
def test_engine_opening_hands_same_seeds_are_deterministic():
    from src.services.duel.engine_client import DuelWorker
    POT, TROOPER, REBORN = 55144522, 22411609, 83764718

    async def go():
        w = DuelWorker(engine_bundle())
        await w.start()
        try:
            deck = {"main": [TROOPER] * 3 + [REBORN] * 3 + [POT] * 34, "extra": []}
            a = await w.request("opening_hands", deck=deck, seeds=list(range(1, 41)))
            b = await w.request("opening_hands", deck=deck, seeds=list(range(1, 41)))
        finally:
            await w.close()
        return a, b

    a, b = asyncio.run(go())
    assert a["hands"] == b["hands"] and len(a["hands"]) == 40 and a["undetermined"] == 0
    for h in a["hands"]:
        assert len(h["hand"]) == 5
        assert REBORN not in h["activatable"]          # empty GYs: Monster Reborn has no legal target
        if TROOPER in h["hand"]:
            assert TROOPER in h["summonable"]
        if POT in h["hand"]:
            assert POT in h["activatable"]
