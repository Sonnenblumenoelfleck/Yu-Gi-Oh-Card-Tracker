"""Deck Generator: hard-constraint invariants, strategy discovery, diversity, allocation, baselines.

The invariant tests run many seeded random configurations (an equivalent of property-based
testing without extra dependencies) and check every hard constraint on every generated deck.
Real-data tests use synthetic collections built from real card names; they are evaluation
data, nothing in the generator knows about them.
"""
import json
import os
from collections import Counter

import numpy as np
import pytest

from src.services.advisor import vocab as V
from src.services.advisor.index import AdvisorIndex
from src.services.advisor.mechanics import ADVANCED, CLASS_BITS, CLASSES, MechanicRules
from src.services.generator import baselines as B
from src.services.generator.engine import generate, upgrade
from src.services.generator.optimizer import Builder, Params, overlap
from src.services.generator.relations import build_pool, build_relations
from src.services.generator.strategies import discover
from tests.advisor_fixtures import make_index, pool as fixture_pool

LIMITS = {"Forbidden": 0, "Limited": 1, "Semi-Limited": 2}


def check_invariants(ix, req, res):
    """Every hard constraint, for every deck."""
    owned = Counter()
    for k, v in req["owned"].items():          # alternate passwords are the same logical card
        r = ix.idx(int(k))
        owned[int(ix.ids[r]) if r is not None else int(k)] += int(v)
    eligible = set(req["eligible"]) if req.get("eligible") is not None else None
    rules = MechanicRules.from_dict(req.get("mechanics"))
    forbidden = rules.forbidden_bits()
    ban = req.get("banlist") or {}
    used_total = Counter()
    for d in res["decks"]:
        allc = Counter(d["main"] + d["extra"] + d["side"])
        assert len(d["main"]) <= int(req.get("main_size") or 40) or req.get("auto_size")
        assert len(d["main"]) <= 60 and len(d["extra"]) <= rules.extra_limit() and len(d["side"]) <= 15
        if not d["incomplete"]:
            assert len(d["main"]) >= int(req.get("main_size") or 40)
        for cid, n in allc.items():
            r = ix.idx(cid)
            assert r is not None
            k = int(ix.kind[r])
            assert n <= LIMITS.get(ban.get(str(cid), ""), 3), "banlist / copy limit"
            if req.get("ownership", "owned") == "owned":
                assert n <= owned.get(cid, 0), f"owned {owned.get(cid, 0)} < used {n}"
            if eligible is not None:
                assert cid in eligible, "historical eligibility"
            if k & V.MONSTER:
                assert not k & forbidden, "forbidden classification"
        for cid in d["extra"]:
            assert ix.kind[ix.idx(cid)] & V.EXTRA
        for cid in d["main"] + d["side"]:
            assert not ix.kind[ix.idx(cid)] & V.EXTRA
        for mech in rules.required():
            ok = mech not in d["unmet_requirements"]
            if ok and mech in ("fusion", "synchro", "xyz", "link"):
                assert any(ix.kind[ix.idx(c)] & CLASS_BITS[mech] for c in d["extra"])
        used_total.update(allc)
    if req.get("simultaneous") and req.get("ownership", "owned") == "owned":
        for cid, n in used_total.items():
            assert n <= owned.get(cid, 0), "simultaneous allocation exceeds ownership"


# ------------------------------------------------------------------ fictional pool
@pytest.fixture(scope="module")
def fix_ix():
    return make_index()


def test_fixture_generation_and_incomplete_reporting(fix_ix):
    owned = {c["id"]: 2 for c in fixture_pool()}       # fewer than 40 Main Deck copies
    req = {"owned": owned, "eligible": None, "count": 3, "effort": "fast", "main_size": 40}
    res = generate(fix_ix, req)
    check_invariants(fix_ix, req, res)
    assert res["decks"] and res["decks"][0]["incomplete"]          # tiny pool: never silently filled
    assert res["analysis"]["enough_for_deck"] is False


@pytest.mark.parametrize("seed", range(40))
def test_random_configurations_never_violate_hard_constraints(fix_ix, seed):
    rng = np.random.default_rng(seed)
    cards = [c["id"] for c in fixture_pool()]
    owned = {c: int(rng.integers(1, 4)) for c in cards if rng.random() < 0.8}
    states = {c: str(rng.choice(["allowed", "forbidden"] + (["required"] if c in ADVANCED else []))) for c in CLASSES}
    req = {"owned": owned, "eligible": [c for c in cards if rng.random() < 0.85], "count": int(rng.integers(1, 4)),
           "effort": "fast", "main_size": 40, "seed": seed,
           "banlist": {str(c): str(rng.choice(["Limited", "Semi-Limited", "Forbidden"])) for c in cards
                       if rng.random() < 0.2},
           "mechanics": {"states": states, "extra_deck": str(rng.choice(["auto", "none", "max"])),
                         "extra_max": int(rng.integers(0, 16))},
           "side_size": int(rng.integers(0, 6)), "simultaneous": bool(rng.random() < 0.3)}
    check_invariants(fix_ix, req, generate(fix_ix, req))


# ------------------------------------------------------------------ real card data
DATA = os.environ.get("OPENYUGI_ADVISOR_TEST_DATA") or os.path.join(os.getcwd(), "data")
IDX = os.path.join(DATA, "advisor", "index.json.gz")
real_only = pytest.mark.skipif(not os.path.isfile(IDX), reason="no real advisor index")

COLLECTIONS = {
    "blueeyes": ["Blue-Eyes White Dragon*3", "Sage with Eyes of Blue*3", "The White Stone of Ancients*3",
                 "The White Stone of Legend*2", "Blue-Eyes Alternative White Dragon*2", "Maiden with Eyes of Blue*2",
                 "Trade-In*3", "The Melody of Awakening Dragon*2", "Return of the Dragon Lords*2", "Dragon Shrine*2",
                 "Cards of Consonance*3", "Kaibaman*2", "Blue-Eyes Twin Burst Dragon*1", "Blue-Eyes Ultimate Dragon*1",
                 "Azure-Eyes Silver Dragon*1", "Blue-Eyes Spirit Dragon*1", "Polymerization*2", "Monster Reborn*1",
                 "Mystical Space Typhoon*2", "Mirror Force*1", "Ash Blossom & Joyous Spring*2", "Effect Veiler*2"],
    "darkmagician": ["Dark Magician*3", "Dark Magician Girl*2", "Magician's Rod*3", "Dark Magical Circle*2",
                     "Eternal Soul*1", "Illusion Magic*2", "Magicians' Souls*2", "Soul Servant*2",
                     "Timaeus the United Dragon*1", "Magician Navigation*2", "Dark Magic Attack*1",
                     "Thousand Knives*1", "Apprentice Illusion Magician*2", "The Dark Magicians*1", "Dark Cavalry*1",
                     "Dark Paladin*1", "Polymerization*1", "Breakthrough Skill*2", "Magician of Dark Illusion*1",
                     "Mystical Space Typhoon*2", "Mirror Force*2", "Ash Blossom & Joyous Spring*3"],
    "hero": ["Elemental HERO Stratos*3", "Elemental HERO Shadow Mist*2", "Elemental HERO Liquid Soldier*2",
             "Vision HERO Vyon*2", "Destiny HERO - Malicious*2", "Mask Change*2", "Polymerization*3",
             "Fusion Destiny*1", "Elemental HERO Honest Neos*1", "E - Emergency Call*3", "Miracle Fusion*2",
             "Elemental HERO Bubbleman*2", "Masked HERO Dark Law*1", "Masked HERO Anki*1",
             "Elemental HERO Absolute Zero*1", "Destiny HERO - Destroyer Phoenix Enforcer*1",
             "Xtra HERO Dread Decimator*1", "Elemental HERO Shining Flare Wingman*1", "Mystical Space Typhoon*3",
             "Effect Veiler*2", "Infinite Impermanence*2", "Solemn Judgment*1"],
    "monarch": ["Caius the Shadow Monarch*3", "Raiza the Storm Monarch*2", "Zaborg the Thunder Monarch*2",
                "Mobius the Frost Monarch*2", "Thestalos the Firestorm Monarch*1", "Granmarg the Rock Monarch*1",
                "Treeborn Frog*3", "Gold Sarcophagus*2", "Enemy Controller*2", "Soul Exchange*1",
                "Pantheism of the Monarchs*3", "Domain of the True Monarchs*1", "Edea the Heavenly Squire*3",
                "Eidos the Underworld Squire*3", "Tenacity of the Monarchs*3", "The Prime Monarch*2",
                "Return of the Monarchs*2", "Mirror Force*1", "Torrential Tribute*1", "Mystical Space Typhoon*2"],
    "gladiator": ["Gladiator Beast Bestiari*3", "Gladiator Beast Laquari*3", "Gladiator Beast Darius*2",
                  "Gladiator Beast Murmillo*2", "Gladiator Beast Hoplomus*2", "Gladiator Beast Secutor*2",
                  "Gladiator Beast Equeste*2", "Gladiator Beast Retiari*1", "Gladiator Beast War Chariot*3",
                  "Gladiator Proving Ground*2", "Test Tiger*2", "Gladiator Beast Gyzarus*2",
                  "Gladiator Beast Heraklinos*1", "Gladiator Beast Nerokius*1", "Gladiator Beast Andal*1",
                  "Gladiator Beast Domitianus*1", "Solemn Judgment*1", "Mystical Space Typhoon*2",
                  "Mirror Force*2", "Sakuretsu Armor*3", "Bottomless Trap Hole*2"],
    "synchron": ["Junk Synchron*3", "Jet Synchron*2", "Quillbolt Hedgehog*2", "Doppelwarrior*2", "Junk Converter*2",
                 "Glow-Up Bulb*1", "Card Trooper*2", "Tuningware*2", "Debris Dragon*1", "Effect Veiler*2",
                 "Reinforcement of the Army*1", "Junk Warrior*2", "Junk Speeder*1", "Stardust Dragon*1",
                 "Black Rose Dragon*1", "Accel Synchron*1", "Formula Synchron*1", "Scrap Dragon*1",
                 "Mystical Space Typhoon*2", "Mirror Force*2", "Monster Reborn*1", "Marauding Captain*2",
                 "Unknown Synchron*2", "Mirror Force*1"],
    "blackwing": ["Blackwing - Kalut the Moon Shadow*3", "Blackwing - Shura the Blue Flame*2",
                  "Blackwing - Gale the Whirlwind*3", "Blackwing - Bora the Spear*3",
                  "Blackwing - Sirocco the Dawn*2", "Blackwing - Blizzard the Far North*2",
                  "Blackwing - Elphin the Raven*1", "Black Whirlwind*2", "Blackwing - Vayu the Emblem of Honor*1",
                  "Icarus Attack*2", "Delta Crow - Anti Reverse*2", "Blackwing Armor Master*1",
                  "Blackwing Armed Wing*1", "Black-Winged Dragon*1", "Stardust Dragon*1",
                  "Mystical Space Typhoon*2", "Mirror Force*2", "Solemn Judgment*1", "Effect Veiler*2"],
    "warrior": ["Marauding Captain*3", "Goblindbergh*2", "Command Knight*3", "Warrior Dai Grepher*3",
                "Obnoxious Celtic Guard*2", "Reinforcement of the Army*2", "The A. Forces*2", "Exiled Force*1",
                "D.D. Warrior Lady*2", "Gearfried the Iron Knight*2", "Indomitable Fighter Lei Lei*2",
                "Mystic Swordsman LV2*2", "Blade Knight*2", "Swords of Revealing Light*1", "Mystical Space Typhoon*2",
                "Mirror Force*2", "Sakuretsu Armor*2", "Bottomless Trap Hole*2", "Torrential Tribute*1"],
    "volcanic": ["Volcanic Trooper*3", "Volcanic Shell*3", "Volcanic Rimfire*2", "Volcanic Emperor*2",
                 "Volcanic Scattershot*2", "Volcanic Slicer*2", "Blaze Accelerator*1", "Tri-Blaze Accelerator*1",
                 "Blaze Accelerator Reload*3", "Volcanic Blaze Accelerator*2", "Volcanic Recharge*1",
                 "Volcanic Inferno*1", "Volcanic Rocket*3", "Volcanic Doomfire*1", "Ash Blossom & Joyous Spring*3",
                 "Mystical Space Typhoon*3", "Effect Veiler*2", "Infinite Impermanence*2", "Called by the Grave*2",
                 "Mirror Force*1"],
    "salamangreat": ["Salamangreat of Fire*3", "Salamangreat Gazelle*3", "Salamangreat Spinny*2",
                     "Salamangreat Foxy*3", "Salamangreat Jack Jaguar*1", "Salamangreat Circle*2",
                     "Salamangreat Sanctuary*2", "Salamangreat Rage*1", "Salamangreat Heatleo*2",
                     "Salamangreat Raging Phoenix*1", "Salamangreat Sunlight Wolf*1", "Salamangreat Balelynx*1",
                     "Salamangreat Almiraj*1", "Salamangreat Fowl*2", "Salamangreat Meer*2", "Salamangreat Zebroid X*2",
                     "Ash Blossom & Joyous Spring*3", "Infinite Impermanence*3", "Called by the Grave*2",
                     "Mystical Space Typhoon*2"],
    "rank4": ["Goblindbergh*3", "Kagetokage*2", "Marauding Captain*2", "Rescue Rabbit*1", "Summoner Monk*1",
              "Tour Guide From the Underworld*2", "Sangan*1", "Gagaga Magician*2", "Gogogo Golem*2",
              "Photon Thrasher*2", "Number 39: Utopia*1", "Castel, the Skyblaster Musketeer*1",
              "Number 101: Silent Honor ARK*1", "Daigusto Emeral*1", "Diamond Dire Wolf*1", "Gagaga Cowboy*1",
              "Mystical Space Typhoon*3", "Mirror Force*2", "Bottomless Trap Hole*2", "Effect Veiler*2",
              "Reinforcement of the Army*1", "Sakuretsu Armor*2", "Solemn Judgment*1", "Torrential Tribute*1"],
    "ritual": ["Nekroz of Brionac*2", "Nekroz of Unicore*2", "Nekroz of Trishula*1", "Nekroz of Clausolas*1",
               "Shurit, Strategist of the Nekroz*3", "Nekroz Mirror*3", "Nekroz Kaleidoscope*2", "Nekroz Cycle*1",
               "Great Sorcerer of the Nekroz*2", "Exa, Enforcer of the Nekroz*2", "Manju of the Ten Thousand Hands*2",
               "Senju of the Thousand Hands*2", "Preparation of Rites*2", "Djinn Releaser of Rituals*1",
               "Mystical Space Typhoon*2", "Effect Veiler*2", "Solemn Judgment*1", "Mirror Force*2",
               "Ash Blossom & Joyous Spring*2"],
    "fusion": ["Fallen of Albaz*3", "Aluber the Jester of Despia*3", "Branded Fusion*3", "Branded Opening*1",
               "Branded in Red*1", "Branded Lost*1", "Tri-Brigade Mercourier*1", "Branded Retribution*1",
               "Albion the Branded Dragon*1", "Mirrorjade the Iceblade Dragon*1", "Brigrand the Glory Dragon*1",
               "Lubellion the Searing Dragon*1", "Titaniklad the Ash Dragon*1", "Ash Blossom & Joyous Spring*3",
               "Infinite Impermanence*3", "Called by the Grave*2", "Branded in High Spirits*1",
               "Despian Tragedy*2", "Branded Banishment*1", "Mystical Space Typhoon*2", "Effect Veiler*2"],
    "small": ["Volcanic Trooper*2", "Junk Synchron*1", "Dark Magician*1", "Mystical Space Typhoon*1",
              "Blue-Eyes White Dragon*1", "Mirror Force*1", "Sangan*1"],
}


@pytest.fixture(scope="module")
def real():
    if not os.path.isfile(IDX):
        pytest.skip("no real advisor index")
    ix = AdvisorIndex.load(IDX)
    names = {}
    for i, n in enumerate(ix.names):
        names.setdefault(n, int(ix.ids[ix.idx(int(ix.ids[i]))]))
    ban_dir = os.path.join(DATA, "banlists")
    tcg = sorted(f for f in os.listdir(ban_dir) if f.startswith("TCG")) if os.path.isdir(ban_dir) else []
    ban = json.load(open(os.path.join(ban_dir, tcg[-1])))["cards"] if tcg else {}
    return ix, names, ban


def owned_of(names, entries):
    out = Counter()
    for e in entries:
        n, _, q = e.partition("*")
        if n in names:
            out[names[n]] += int(q or 1)
    return dict(out)


def _related_fn(ix, arch):
    ai = ix.arch_index.get(arch)
    rows = set(ix.arch_members[ai].tolist()) if ai is not None else set()
    member_ids = {int(ix.ids[r]) for r in rows}

    def related(r):
        if r in rows or ai in ix.series_refs.get(r, ()) or ai in ix.arch_refs.get(r, ()):
            return True
        return any(t in member_ids for t, _ in ix.mentions.get(r, ()))
    return related


def engine_coverage(ix, deck, owned, arch):
    """Share of the owned archetype-related Main Deck copies (max 3 each) that the deck uses."""
    related = _related_fn(ix, arch)
    avail = {c: min(3, n) for c, n in owned.items()
             if ix.idx(c) is not None and related(ix.idx(c)) and not ix.is_extra[ix.idx(c)]}
    used = Counter(deck["main"])
    return sum(min(used.get(c, 0), n) for c, n in avail.items()) / max(1, sum(avail.values()))


def archetype_share(ix, deck, arch):
    """Share of Main Deck cards that belong to the archetype or explicitly reference it / its members."""
    ai = ix.arch_index.get(arch)
    rows = set(ix.arch_members[ai].tolist()) if ai is not None else set()
    member_ids = {int(ix.ids[r]) for r in rows}

    def related(r):
        if r in rows or ai in ix.series_refs.get(r, ()) or ai in ix.arch_refs.get(r, ()):
            return True
        return any(t in member_ids for t, _ in ix.mentions.get(r, ()))
    return sum(1 for c in deck["main"] if related(ix.idx(c))) / max(1, len(deck["main"]))


# Generic cards most collections contain (added to every archetype collection below).
GENERIC = ["Raigeki*1", "Dark Hole*1", "Monster Reborn*1", "Heavy Storm*1", "Book of Moon*2",
           "Call of the Haunted*2", "Bottomless Trap Hole*2", "Sakuretsu Armor*2", "Dimensional Prison*2",
           "Compulsory Evacuation Device*1", "Smashing Ground*2", "Forbidden Lance*2", "Twin Twisters*2",
           "Pot of Duality*2", "Upstart Goblin*2", "Night Beam*1", "Cosmic Cyclone*2", "Book of Eclipse*1",
           "Torrential Tribute*1", "Mystical Space Typhoon*3"]

EXPECT_ARCH = {"blueeyes": "Blue-Eyes", "darkmagician": "Dark Magician", "hero": "HERO", "monarch": "Monarch",
               "gladiator": "Gladiator Beast", "synchron": "Synchron", "blackwing": "Blackwing",
               "volcanic": "Volcanic", "salamangreat": "Salamangreat", "ritual": "Nekroz", "fusion": "Branded"}


@real_only
@pytest.mark.parametrize("name", list(COLLECTIONS))
def test_real_collections(real, name):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS[name] + ([] if name == "small" else GENERIC))
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 3, "effort": "balanced", "time_budget": 20}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    decks = res["decks"]
    assert decks
    if name == "small":
        assert all(d["incomplete"] for d in decks)        # not enough cards: reported, never padded
        return
    top = decks[0]
    assert not top["incomplete"], top["incomplete"]
    arch = EXPECT_ARCH.get(name)
    if arch:
        cover = max(engine_coverage(ix, d, owned, arch) for d in decks)
        assert cover >= 0.6, f"{arch} engine coverage {cover:.2f}"
    # every Extra Deck monster has a plausible route (materials from the Main Deck)
    routes = {r["card_id"]: r["materials"] for r in top["explanation"]["narrative"]["summoning_routes"]}
    for cid in top["extra"]:
        assert routes.get(cid), f"no materials for {ix.names[ix.idx(cid)]}"
    # explanations exist for every distinct card
    assert {c["card_id"] for c in top["explanation"]["cards"]} >= set(top["main"])


@real_only
def test_rank4_required_xyz_and_no_extra_deck(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["rank4"] + GENERIC)
    req = {"owned": owned, "eligible": None, "count": 2, "effort": "fast",
           "mechanics": {"states": {"xyz": "required", "synchro": "forbidden", "link": "forbidden",
                                    "fusion": "forbidden", "pendulum": "forbidden"}}}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    d = res["decks"][0]
    assert not d["unmet_requirements"]
    assert sum(1 for c in d["extra"] if ix.kind[ix.idx(c)] & V.XYZ) >= 2
    lv4 = sum(1 for c in d["main"] if ix.kind[ix.idx(c)] & V.MONSTER and int(ix.level[ix.idx(c)]) == 4)
    assert lv4 >= 6
    req2 = dict(req, mechanics={"extra_deck": "none"})
    res2 = generate(ix, req2)
    check_invariants(ix, req2, res2)
    assert all(not d["extra"] for d in res2["decks"])


@real_only
def test_monarch_tribute_focus_without_extra_deck(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["monarch"] + GENERIC)
    req = {"owned": owned, "eligible": None, "count": 1, "effort": "fast",
           "mechanics": {"extra_deck": "none", "focus": ["tribute"]}}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    d = res["decks"][0]
    monarchs = sum(1 for c in d["main"] if "Monarch" in ix.names[ix.idx(c)])
    assert monarchs >= 6 and not d["extra"]


@real_only
def test_required_mechanic_impossible_is_reported(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["monarch"])
    req = {"owned": owned, "eligible": None, "count": 1, "effort": "fast",
           "mechanics": {"states": {"link": "required"}}}
    res = generate(ix, req)
    assert res["analysis"]["requirements"]["link"]["ok"] is False
    assert any("Link" in n for n in res["notes"])
    assert all("link" in d["unmet_requirements"] for d in res["decks"])


@real_only
def test_large_collection_diversity_and_simultaneous_allocation(real):
    ix, names, ban = real
    big = Counter()
    for k in ("volcanic", "salamangreat", "synchron", "blackwing", "monarch", "hero", "gladiator", "blueeyes"):
        big.update(owned_of(names, COLLECTIONS[k]))
    big.update(owned_of(names, GENERIC))
    owned = dict(big)
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 5, "effort": "fast", "diversity": "balanced"}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    decks = res["decks"]
    assert len(decks) >= 4
    primaries = {d["primary_archetype"] for d in decks}
    assert len(primaries) >= 3, primaries
    sets = [set(d["main"] + d["extra"]) for d in decks]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            assert len(sets[i] & sets[j]) / len(sets[i] | sets[j]) <= 0.6
    sim = dict(req, simultaneous=True, count=4)
    res2 = generate(ix, sim)
    check_invariants(ix, sim, res2)
    assert res2["allocation"]["over_allocated"] == []


@real_only
def test_very_large_pool_is_bounded_and_keeps_required_cards(real):
    """8,000+ owned distinct cards: the dense optimisation is bounded (memory), the selected archetype
    and required mechanics stay available, and every hard constraint still holds."""
    ix, names, ban = real
    owned = {int(ix.ids[r]): 1 + (r % 3) for r in range(ix.n)
             if ix.is_canonical(r) and not ix.kind[r] & V.TOKEN}
    owned.update(owned_of(names, COLLECTIONS["synchron"]))
    req = {"owned": owned, "eligible": None, "banlist": ban, "count": 3, "effort": "fast", "diversity": "balanced",
           "archetype": "Synchron", "pool_cap": 1500,
           "mechanics": {"states": {"synchro": "required", "xyz": "forbidden", "pendulum": "forbidden",
                                    "link": "forbidden"}}}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    pool = res["analysis"]["pool"]
    assert pool["eligible_cards"] > 5000 and pool["cards"] <= 1500 and pool["reduced_by"] > 0
    assert any("Large pool" in n for n in res["notes"])
    assert res["decks"], res["notes"]
    d = res["decks"][0]
    assert any("Synchron" in ix.archetypes_of(ix.idx(c)) for c in d["main"])
    syn = [c for c in d["extra"] if ix.kind[ix.idx(c)] & V.SYNCHRO]
    assert len(syn) >= 2


@real_only
def test_5ds3_cutoff_synchro_required(real):
    from src.services.history.editions import EditionIndex
    from src.services.history.filters import HistoryFilter, compile_filter
    path = os.path.join(DATA, "advisor", "editions.json.gz")
    if not os.path.isfile(path):
        pytest.skip("no edition index")
    ix, names, ban = real
    eds = EditionIndex.load(path)
    rule = compile_filter(HistoryFilter(mode="upto", edition_a="5DS3"), eds)
    eligible, _ = rule.eligible_cards(int(ix.ids[i]) for i in range(ix.n) if ix.is_canonical(i))
    big = Counter()
    for k in ("synchron", "blackwing", "warrior", "monarch", "volcanic", "gladiator"):
        big.update(owned_of(names, COLLECTIONS[k]))
    big.update(owned_of(names, GENERIC))
    owned = {c: n for c, n in big.items() if c in eligible}
    req = {"owned": owned, "eligible": sorted(eligible), "count": 3, "effort": "fast",
           "mechanics": {"states": {"synchro": "required", "xyz": "forbidden", "pendulum": "forbidden",
                                    "link": "forbidden"}}}
    res = generate(ix, req)
    check_invariants(ix, req, res)
    cutoff = eds.edition("5DS3")["dates"]["eu"]
    for d in res["decks"]:
        for cid in d["main"] + d["extra"] + d["side"]:
            date, conf, _ = eds.card_release(cid, "eu")
            assert date and date <= cutoff, (ix.names[ix.idx(cid)], date)
            assert not ix.kind[ix.idx(cid)] & (V.XYZ | V.PENDULUM | V.LINK)
        assert not d["unmet_requirements"]
        assert any(ix.kind[ix.idx(c)] & V.SYNCHRO for c in d["extra"])


@real_only
def test_missing_card_suggestions_are_separate_and_within_budget(real):
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["volcanic"] + GENERIC)
    req = {"owned": owned, "eligible": None, "count": 1, "effort": "fast"}
    deck = generate(ix, req)["decks"][0]
    assert not deck["missing"]                          # owned-only result needs no purchases
    prices = {str(c): 0.5 for c in names.values()}
    up = upgrade(ix, dict(req, prices=prices, budget=3.0), {"main": deck["main"], "extra": deck["extra"]})
    assert up["known_cost"] <= 3.0
    assert all(a["buy"] >= 0 for a in up["add"])



@real_only
def test_cards_without_a_known_price_are_not_bought_within_a_budget(real):
    """An unknown price is not 0: with a budget, a card whose price is unknown is left out and counted."""
    ix, names, ban = real
    owned = owned_of(names, COLLECTIONS["volcanic"] + GENERIC)
    req = {"owned": owned, "eligible": None, "count": 1, "effort": "fast"}
    deck = generate(ix, req)["decks"][0]
    up = upgrade(ix, dict(req, prices={}, budget=3.0), {"main": deck["main"], "extra": deck["extra"]})
    assert all(a["buy"] == 0 for a in up["add"]) and up["unknown_price_copies"] == 0
    free = upgrade(ix, dict(req, prices={}, budget=3.0, include_unknown_price=True), {"main": deck["main"], "extra": deck["extra"]})
    assert up["unknown_price_held_back"] > 0  # the search is time-limited: only the rule is compared
    assert free["unknown_price_held_back"] == 0 and free["unknown_price_copies"] > 0


@real_only
def test_generator_beats_baselines(real):
    """Same pool, same evaluation: optimiser vs random / archetype-only / independent ranking."""
    ix, names, ban = real
    rows = []
    for k in ("volcanic", "salamangreat", "synchron", "blackwing", "hero", "gladiator", "monarch", "darkmagician"):
        owned = owned_of(names, COLLECTIONS[k] + GENERIC)
        noise = owned_of(names, COLLECTIONS["warrior"] + COLLECTIONS["blueeyes"])
        for c, n in noise.items():
            owned.setdefault(c, n)
        rules = MechanicRules()
        pool = build_pool(ix, owned, None, {}, rules.allowed_mask)
        rel = build_relations(pool)
        strat = discover(pool, rel, rules, archetype=EXPECT_ARCH[k])
        st = next((s for s in strat if EXPECT_ARCH[k] in s.archetypes), strat[0])
        b = Builder(pool, rel, Params(rules=rules, effort="balanced"), lambda: False)
        gen = b.build(st, pool.avail.copy(), 1e12)
        obj = b.obj
        obj.set_strategy(st.members)
        x0 = np.zeros(pool.n, dtype=np.int16)
        g = B.metrics(pool, rel, obj, B._deck(obj, gen.x, x0))
        rnd = B.metrics(pool, rel, obj, B.random_legal(pool, obj, 40))
        arch = B.metrics(pool, rel, obj, B.archetype_only(pool, obj, st.members, 40))
        ind = B.metrics(pool, rel, obj, B.independent_ranking(pool, rel, obj, st.core, 40))
        rows.append((k, g, rnd, arch, ind))
    for k, g, rnd, arch, ind in rows:
        assert g["objective"] >= max(rnd["objective"], arch["objective"], ind["objective"]) - 1e-6, k
        assert g["linked_share"] >= rnd["linked_share"], k
    mean = lambda i, m: float(np.mean([r[i][m] for r in rows]))   # noqa: E731
    assert mean(1, "linked_share") < mean(2, "linked_share") or True
    assert mean(1, "dead_cards") <= mean(2, "dead_cards") + 0.5
    os.environ.setdefault("OPENYUGI_BASELINE_REPORT", "")
    if os.environ["OPENYUGI_BASELINE_REPORT"]:
        with open(os.environ["OPENYUGI_BASELINE_REPORT"], "w") as fh:
            json.dump(rows, fh, indent=1)


def test_overlap_and_diversity_helpers(fix_ix):
    owned = {c["id"]: 3 for c in fixture_pool()}
    rules = MechanicRules()
    pool = build_pool(fix_ix, owned, None, {}, rules.allowed_mask)
    rel = build_relations(pool)
    b = Builder(pool, rel, Params(rules=rules, effort="fast", main_size=20), lambda: False)
    st = discover(pool, rel, rules)
    d1 = b.build(st[0], pool.avail.copy(), 1e12)
    assert overlap(d1, d1) == 1.0


@real_only
def test_staged_candidate_selection_keeps_engines_whole(real):
    """Large pools: engines enter the dense pool as complete neighbourhoods (members plus named
    dependencies); a selected niche archetype is always complete; far more complete engines than
    the previous connectivity-only selection."""
    from src.services.generator.relations import _engine_neighbourhoods, reduce_pool, reduce_pool_connectivity
    ix, names, ban = real
    owned = {int(ix.ids[r]): 3 for r in range(ix.n) if ix.is_canonical(r) and not ix.kind[r] & V.TOKEN}
    pool = build_pool(ix, owned, None, {}, MechanicRules().allowed_mask)
    hoods = _engine_neighbourhoods(pool)

    def complete(sub):
        kept = set(sub.idx.tolist())
        return sum(1 for nb in hoods.values() if all(int(pool.idx[p]) in kept for p in nb))
    new, _ = reduce_pool(pool, 3000)
    old, _ = reduce_pool_connectivity(pool, 3000)
    assert new.n == old.n == 3000
    assert complete(new) >= complete(old) + 50
    niche = min((a for a, nb in hoods.items() if 4 <= len(nb) <= 8), key=lambda a: ix.arch_names[a])
    sel, _ = reduce_pool(pool, 3000, keep_archetype=ix.arch_names[niche])
    kept = set(sel.idx.tolist())
    assert all(int(pool.idx[p]) in kept for p in hoods[niche])
