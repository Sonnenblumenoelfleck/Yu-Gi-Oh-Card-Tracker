"""Deck Advisor evaluation on the real card database (skipped when no card database is available).

Point ``OPENYUGI_ADVISOR_TEST_DATA`` at an OpenYuGi ``data`` directory containing
``db/card_db.json`` (and optionally ``db/card_db_de.json``). When a duel resource bundle
is installed, CardScripts / BabelCDB facts are used as well.

The deck lists are an evaluation dataset: the expectations below are checked against
the generic scoring; nothing in the scoring knows about these decks.
"""
import json
import os
import time

import pytest

from src.services.advisor import builder
from src.services.advisor.index import AdvisorIndex, index_path
from src.services.advisor.recommender import SUBSTANTIVE, Options, Recommender

DATA = os.environ.get("OPENYUGI_ADVISOR_TEST_DATA") or os.path.join(os.getcwd(), "data")
DB = os.path.join(DATA, "db", "card_db.json")
pytestmark = pytest.mark.skipif(not os.path.isfile(DB), reason="no real card database available")

DECKS = {
    "volcanic": (["Volcanic Trooper*3", "Volcanic Shell*3", "Volcanic Rimfire*2", "Volcanic Emperor*2",
                  "Volcanic Scattershot*2", "Volcanic Slicer", "Blaze Accelerator", "Tri-Blaze Accelerator",
                  "Blaze Accelerator Reload*2", "Volcanic Blaze Accelerator", "Volcanic Recharge", "Volcanic Inferno",
                  "Ash Blossom & Joyous Spring*3", "Pot of Desires*2", "Called by the Grave"], []),
    "salamangreat": (["Salamangreat of Fire*3", "Salamangreat Gazelle*3", "Salamangreat Spinny*2",
                      "Salamangreat Foxy*2", "Salamangreat Jack Jaguar", "Salamangreat Circle*2",
                      "Salamangreat Sanctuary*2", "Salamangreat Rage", "Ash Blossom & Joyous Spring*3"],
                     ["Salamangreat Heatleo*2", "Salamangreat Raging Phoenix", "Salamangreat Sunlight Wolf"]),
    "blueeyes": (["Blue-Eyes White Dragon*3", "Blue-Eyes Alternative White Dragon*2", "Sage with Eyes of Blue*3",
                  "The White Stone of Ancients*2", "Bingo Machine, Go!!!*2", "The Melody of Awakening Dragon*2",
                  "Trade-In*2", "Return of the Dragon Lords", "Ash Blossom & Joyous Spring*3"],
                 ["Blue-Eyes Twin Burst Dragon", "Blue-Eyes Spirit Dragon", "Azure-Eyes Silver Dragon"]),
    "darkmagician": (["Dark Magician*3", "Dark Magician Girl", "Magician's Rod*3", "Dark Magical Circle*2",
                      "Eternal Soul", "Illusion Magic*2", "Magicians' Souls*2", "Soul Servant*2",
                      "Timaeus the United Dragon"], ["The Dark Magicians", "Dark Cavalry"]),
    "hero": (["Elemental HERO Stratos*3", "Elemental HERO Shadow Mist*2", "Elemental HERO Liquid Soldier*2",
              "Vision HERO Vyon*2", "Destiny HERO - Malicious*2", "Mask Change*2", "Polymerization*2",
              "Fusion Destiny", "Elemental HERO Honest Neos"],
             ["Masked HERO Dark Law", "Masked HERO Anki", "Elemental HERO Absolute Zero",
              "Destiny HERO - Destroyer Phoenix Enforcer", "Xtra HERO Dread Decimator"]),
    "skystriker": (["Sky Striker Ace - Raye*3", "Sky Striker Ace - Roze", "Sky Striker Mobilize - Engage!*3",
                    "Sky Striker Mecha - Hornet Drones*2", "Sky Striker Maneuver - Afterburners!",
                    "Sky Striker Mecha Modules - Multirole", "Sky Striker Maneuver - Jamming Waves!",
                    "Sky Striker Mecha - Widow Anchor*2", "Pot of Prosperity"],
                   ["Sky Striker Ace - Kagari", "Sky Striker Ace - Shizuku", "Sky Striker Ace - Hayate",
                    "Sky Striker Ace - Kaina"]),
    "branded": (["Fallen of Albaz*3", "Aluber the Jester of Despia*3", "Branded Fusion*3", "Branded Opening",
                 "Branded in Red", "Branded Lost", "Tri-Brigade Mercourier", "Branded Retribution"],
                ["Albion the Branded Dragon", "Mirrorjade the Iceblade Dragon", "Brigrand the Glory Dragon",
                 "Lubellion the Searing Dragon", "Titaniklad the Ash Dragon"]),
    "rank4": (["Goblindbergh*3", "Rescue Rabbit", "Tour Guide From the Underworld*2", "Sangan", "Summoner Monk",
               "Kagetokage*2", "Marauding Captain*2", "Reinforcement of the Army"],
              ["Number 39: Utopia", "Number 101: Silent Honor ARK", "Castel, the Skyblaster Musketeer"]),
    "synchro": (["Jet Synchron*3", "Junk Synchron*3", "Quillbolt Hedgehog*2", "Doppelwarrior*2", "Junk Converter*2",
                 "Glow-Up Bulb", "Card Trooper", "Tuningware*2"],
                ["Junk Warrior", "Junk Speeder", "Stardust Dragon", "Black Rose Dragon", "Accel Synchron"]),
    "mixed": (["Volcanic Trooper*3", "Volcanic Rimfire*2", "Salamangreat of Fire*2", "Salamangreat Gazelle*3",
               "Blaze Accelerator Reload*2", "Salamangreat Circle*2"], ["Salamangreat Heatleo"]),
    "incomplete": (["Salamangreat Gazelle*2", "Salamangreat Spinny"], []),
}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    out = tmp_path_factory.mktemp("advisor")
    facts = None
    try:
        from duel_service.card_facts import extract
        from duel_service.resources import ResourceManager
        bundle = ResourceManager().current_bundle()
        if bundle:
            facts = str(out / "card_facts.json")
            with open(facts, "w") as fh:
                json.dump(extract(bundle), fh)
    except Exception:
        facts = None
    t0 = time.time()
    res = builder.run(DATA, str(out), facts, False, True)
    build_s = time.time() - t0
    assert res["ok"]
    ix = AdvisorIndex.load(index_path(str(out)))
    with open(DB, encoding="utf-8") as fh:
        cards = json.load(fh)
    ban_path = None
    bdir = os.path.join(DATA, "banlists")
    if os.path.isdir(bdir):
        tcg = sorted(f for f in os.listdir(bdir) if f.startswith("TCG"))
        ban_path = os.path.join(bdir, tcg[-1]) if tcg else None
    banlist = json.load(open(ban_path))["cards"] if ban_path else {}
    de = {}
    de_path = os.path.join(DATA, "db", "card_db_de.json")
    if os.path.isfile(de_path):
        with open(de_path, encoding="utf-8") as fh:
            de = {c["id"]: c["name"] for c in json.load(fh)}
    return {"ix": ix, "rec": Recommender(ix), "names": {c["name"]: c["id"] for c in cards}, "banlist": banlist,
            "de": de, "build_s": build_s, "facts": facts is not None}


def ids(env, entries):
    out = []
    for e in entries:
        name, _, n = e.partition("*")
        if name not in env["names"]:
            pytest.skip(f"card {name!r} not in this card database")
        out += [env["names"][name]] * int(n or 1)
    return out


def run(env, deck, **kw):
    main, extra = DECKS[deck]
    m, x = ids(env, main), ids(env, extra)
    t0 = time.perf_counter()
    res = env["rec"].recommend(m, x, [], Options(banlist=env["banlist"], limit=kw.pop("limit", 40), **kw))
    res["ms"] = (time.perf_counter() - t0) * 1000
    res["main"], res["extra"] = m, x
    return res


def archetypes(env, card_id):
    ix = env["ix"]
    return set(ix.archetypes_of(ix.idx(card_id)))


def substantive(r):
    return any(e.criterion in SUBSTANTIVE for e in r.evidence)


def name(env, cid):
    ix = env["ix"]
    return ix.names[ix.idx(cid)]


@pytest.mark.parametrize("deck", list(DECKS))
def test_generic_quality_rules(env, deck):
    res = run(env, deck)
    recs = res["recommendations"]
    assert recs, deck
    deck_counts = {}
    for cid in res["main"] + res["extra"]:
        k = env["ix"].idx(cid)
        deck_counts[k] = deck_counts.get(k, 0) + 1
    for r in recs:
        k = env["ix"].idx(r.card_id)
        status = env["banlist"].get(str(r.card_id), "")
        limit = {"Forbidden": 0, "Limited": 1, "Semi-Limited": 2}.get(status, 3)
        assert deck_counts.get(k, 0) < limit, (deck, name(env, r.card_id), "already at the maximum")
        assert status != "Forbidden"
        for e in r.evidence:  # explanations reference real cards
            for p in e.text:
                if isinstance(p, dict):
                    assert env["ix"].idx(p["card"]) is not None
    # weak signals (type / edition / co-occurrence) never make up the top 10 alone
    assert all(substantive(r) for r in recs[:10]), deck
    assert res["ms"] < 1500, f"{deck}: {res['ms']:.0f} ms"


def test_volcanic(env):
    res = run(env, "volcanic")
    top = res["recommendations"]
    core = {"Volcanic", "Blaze Accelerator"}
    assert sum(1 for r in top[:15] if archetypes(env, r.card_id) & core) >= 8
    names = [name(env, r.card_id) for r in top[:25]]
    assert "Volcanic Rocket" in names
    cross = [r for r in top if not archetypes(env, r.card_id) & core and substantive(r)]
    assert cross, "expected cross-archetype support"
    assert "Volcanic" in [a["name"] for a in res["profile"]["archetypes"]]


def test_salamangreat(env):
    res = run(env, "salamangreat")
    top = res["recommendations"]
    assert any(r.placement == "extra" for r in top[:10])
    assert sum(1 for r in top[:15] if "Salamangreat" in archetypes(env, r.card_id)) >= 10
    extra = [r for r in top if r.placement == "extra"]
    assert any(e.criterion == "material" for r in extra for e in r.evidence)
    assert "Link" in [s["name"] for s in res["profile"]["strategies"]]


def test_named_support_blue_eyes_and_dark_magician(env):
    be = run(env, "blueeyes")["recommendations"][:10]
    assert sum(1 for r in be if any(e.criterion == "explicit" for e in r.evidence)) >= 5
    dm = run(env, "darkmagician")
    assert "Dark Magician" not in [name(env, r.card_id) for r in dm["recommendations"]]  # 3 copies (all passwords)


def test_fusion_and_extra_deck_decks(env):
    for deck in ("hero", "branded"):
        top = run(env, deck)["recommendations"][:20]
        assert any(r.placement == "extra" for r in top), deck
    sky = run(env, "skystriker")["recommendations"][:10]
    assert sum(1 for r in sky if "Sky Striker" in archetypes(env, r.card_id)) >= 6


def test_rank4_and_synchro(env):
    ix = env["ix"]
    r4 = run(env, "rank4", limit=40)["recommendations"][:30]
    xyz4 = [r for r in r4 if ix.kind[ix.idx(r.card_id)] & (1 << 8) and int(ix.level[ix.idx(r.card_id)]) == 4]
    assert len(xyz4) >= 3
    syn = run(env, "synchro")["recommendations"][:25]
    synchros = [r for r in syn if ix.kind[ix.idx(r.card_id)] & (1 << 7)]
    assert len(synchros) >= 2
    assert any(any("reachable" in "".join(p for p in e.text if isinstance(p, str)) for e in r.evidence)
               for r in synchros)


def test_mixed_and_incomplete(env):
    res = run(env, "mixed")
    archs = [a["name"] for a in res["profile"]["archetypes"]]
    assert "Salamangreat" in archs and "Volcanic" in archs
    top = res["recommendations"][:15]
    assert any("Salamangreat" in archetypes(env, r.card_id) for r in top)
    assert any(archetypes(env, r.card_id) & {"Volcanic", "Blaze Accelerator"} for r in top)
    inc = run(env, "incomplete")["recommendations"][:10]
    assert sum(1 for r in inc if "Salamangreat" in archetypes(env, r.card_id)) >= 7


def test_unrelated_same_edition_cards_do_not_dominate(env):
    # build a set-name map from the card database and enable the edition signal
    with open(DB, encoding="utf-8") as fh:
        eds = {c["id"]: {s.get("set_name") for s in c.get("card_sets") or []} for c in json.load(fh)}
    main, extra = DECKS["volcanic"]
    res = env["rec"].recommend(ids(env, main), ids(env, extra), [],
                               Options(banlist=env["banlist"], editions=eds, limit=30))
    for r in res["recommendations"][:15]:
        assert substantive(r)
        weak = sum(r.criteria.get(k, 0) for k in ("edition", "profile", "cooccur"))
        strong = sum(r.criteria.get(k, 0) for k in SUBSTANTIVE)
        assert strong >= weak * 0.5


def test_german_names_for_explanations(env):
    if not env["de"]:
        pytest.skip("no German card database")
    res = run(env, "volcanic")
    trooper = env["names"]["Volcanic Trooper"]
    assert env["de"].get(trooper) == "Vulkanischer Soldat"
    refs = {p["card"] for r in res["recommendations"] for e in r.evidence for p in e.text if isinstance(p, dict)}
    assert refs and all(cid in env["de"] or env["ix"].idx(cid) is not None for cid in refs)


def test_index_size_and_build_time(env):
    st = env["ix"].stats()
    assert st["cards"] > 10000 and st["actions"] > 10000 and st["materials"] > 2000
    assert env["build_s"] < 120
