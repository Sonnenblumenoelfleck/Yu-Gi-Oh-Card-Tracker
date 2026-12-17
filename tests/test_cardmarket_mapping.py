"""Cardmarket product mapping: verified links only, ambiguity is reported."""

from src.services.cardmarket.mapping import (
    REASON_ALT_ART,
    REASON_MULTI_RARITY,
    REASON_REPRINT,
    STRATEGY_MANUAL,
    STRATEGY_OFFICIAL_NAME,
    VERIFIED_NAME,
    CardmarketMapper,
    CardmarketMapping,
    card_identity,
    normalize_product_name,
    slot_key,
)
from tests.multisource_fixtures import (
    LD10_NAME,
    TROOPER_ID,
    TROOPER_KONAMI,
    api_card,
    api_set,
    product,
)


def ld10_cards(extra_cards=3):
    cards = [api_card(TROOPER_ID, "Volcanic Trooper", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")], konami=TROOPER_KONAMI)]
    for i in range(1, extra_cards + 1):
        cards.append(api_card(100 + i, f"Salamangreat {i}", [api_set(100 + i, f"LD10-EN{i:03d}", "Common")], konami=900 + i))
    return cards


def ld10_products(expansion=5338, start=725364, extra=3):
    prods = [product(start, "Volcanic Trooper", expansion, 420009)]
    prods += [product(start + i, f"Salamangreat {i}", expansion, 500 + i) for i in range(1, extra + 1)]
    return prods


def ocg_duelist_pack():
    """Real trap: an OCG expansion with three Volcanic Trooper products."""
    return [
        product(715847, "Volcanic Trooper", 5361, 420009, "2023-05-30 13:34:15"),
        product(715848, "Volcanic Trooper", 5361, 420009, "2023-05-30 13:34:31"),
        product(715849, "Volcanic Trooper", 5361, 420009, "2023-05-30 13:35:19"),
        product(715850, "Salamangreat 1", 5361, 501),
        product(715851, "Battlin' Boxer Headgeared", 5361, 777),
    ]


def test_ld10_de019_maps_to_verified_product_and_ignores_ocg_expansion():
    cards = ld10_cards()
    mapping = CardmarketMapper().build(ld10_products() + ocg_duelist_pack(), cards)
    trooper = cards[0]
    assert mapping.product_for(trooper, "LD10-EN019", "Ultra Rare") == (725364, "mapped")
    assert mapping.product_for(trooper, "LD10-DE019", "Ultra Rare") == (725364, "mapped")  # language independent
    assert mapping.expansions["5361"]["status"] != "mapped"
    slot = mapping.slots[slot_key(card_identity(trooper), "LD10-EN019", "Ultra Rare")]
    assert slot["e"] == 5338 and slot["card_id"] == TROOPER_ID and slot["set_code"] == "LD10-EN019" and slot["at"]


def test_other_rarity_is_never_mapped_from_this_product():
    cards = ld10_cards()
    assert CardmarketMapper().build(ld10_products(), cards).product_for(cards[0], "LD10-EN019", "Secret Rare")[1] == "unmapped"


def test_multiple_rarities_in_one_expansion_stay_ambiguous():
    card = api_card(7, "Dual", [api_set(7, "RA01-EN007", "Super Rare", "RA"), api_set(7, "RA01-EN007", "Secret Rare", "RA")], konami=7)
    others = [api_card(8, "Other", [api_set(8, "RA01-EN008", "Super Rare", "RA")], konami=8)]
    prods = [product(1, "Dual", 10, 70), product(2, "Dual", 10, 70), product(3, "Other", 10, 80)]
    mapping = CardmarketMapper().build(prods, [card, *others])
    assert mapping.product_for(card, "RA01-EN007", "Super Rare") == (None, "ambiguous")
    assert mapping.ambiguous[slot_key("k7", "RA01-EN007", "Super Rare")] == REASON_MULTI_RARITY
    assert mapping.product_for(others[0], "RA01-EN008", "Super Rare") == (3, "mapped")


def test_alternative_artwork_products_for_one_printing_stay_ambiguous():
    card = api_card(9, "Art", [api_set(9, "ALT-EN001", "Ultra Rare", "Alt")], konami=9)
    filler = api_card(10, "Filler", [api_set(10, "ALT-EN002", "Common", "Alt")], konami=10)
    prods = [product(1, "Art", 20, 90), product(2, "Art", 20, 90), product(3, "Filler", 20, 91)]
    mapping = CardmarketMapper().build(prods, [card, filler])
    assert mapping.ambiguous[slot_key("k9", "ALT-EN001", "Ultra Rare")] == REASON_ALT_ART


def test_reprint_expansions_with_identical_card_list_are_contested():
    cards = ld10_cards()
    prods = ld10_products(5338, 1000) + ld10_products(6000, 2000)
    mapping = CardmarketMapper().build(prods, cards)
    key = slot_key(card_identity(cards[0]), "LD10-EN019", "Ultra Rare")
    assert key not in mapping.slots and mapping.unresolved[key] == REASON_REPRINT
    earliest = CardmarketMapper(contested_policy="earliest").build(prods, cards)
    assert earliest.slots[key]["v"] == "policy_unverified"


def test_official_expansion_name_resolves_reprint_contest():
    cards = ld10_cards(extra_cards=9)  # 10 cards
    for card in cards:
        card.cardmarket_ref_url = "https://www.cardmarket.com/en/YuGiOh/Products/Singles/Legendary-Duelists-Soulburning-Volcano/X"

    def prods_for(expansion, start, skip=None):
        out = [product(start, "Volcanic Trooper", expansion, 420009)]
        out += [product(start + i, f"Salamangreat {i}", expansion, 500 + i) for i in range(1, 10) if i != skip]
        return out

    # The reprint lacks one card: still a reprint (Jaccard 0.9), but only the
    # original expansion contains every card whose Cardmarket URL names the set.
    prods = prods_for(5338, 1000) + prods_for(6000, 2000, skip=9)
    mapping = CardmarketMapper().build(prods, cards)
    slot = mapping.slots[slot_key(card_identity(cards[0]), "LD10-EN019", "Ultra Rare")]
    assert slot["p"] == 1000 and slot["m"] == STRATEGY_OFFICIAL_NAME and slot["v"] == VERIFIED_NAME
    assert mapping.expansions["6000"]["status"] == "reprint_of_named_expansion"
    # Without the official-name evidence the same data stays contested.
    for card in cards:
        card.cardmarket_ref_url = None
    assert CardmarketMapper().build(prods, cards).lookup(slot_key(card_identity(cards[0]), "LD10-EN019", "Ultra Rare"))[0] is None


def test_ambiguous_names_are_not_matched():
    a = api_card(1, "Raimei", [api_set(1, "S-EN001", "Common", "S")], konami=4841)
    b = api_card(2, "Rai-Mei", [api_set(2, "S-EN002", "Common", "S")], konami=8082)
    mapping = CardmarketMapper().build([product(5, "Raimei", 1, 55)], [a, b])
    assert mapping.slots == {} and mapping.stats["metacards_ambiguous"] == 1


def test_skill_suffix_and_quote_escaping_are_normalized():
    assert normalize_product_name('""A"" Cell Breeding Device')[0] == normalize_product_name('"A" Cell Breeding Device')[0]
    assert normalize_product_name("Destiny Draw (Skill)") == ("destinydraw", True)


def test_manual_mappings_win_and_survive_rebuilds():
    cards = ld10_cards()
    key = slot_key(card_identity(cards[0]), "LD10-EN019", "Ultra Rare")
    overrides = {key: {"product_id": 999, "card_id": TROOPER_ID, "set_code": "LD10-EN019", "rarity": "Ultra Rare"}}
    mapping = CardmarketMapper().build(ld10_products(), cards, overrides)
    assert mapping.slots[key]["p"] == 999 and mapping.slots[key]["m"] == STRATEGY_MANUAL
    assert mapping.slots[key]["auto"]["p"] == 725364  # automatic result kept for comparison
    # block: automatic mapping marked wrong
    blocked = CardmarketMapper().build(ld10_products(), cards, {key: {"product_id": None}})
    assert blocked.lookup(key) == (None, "blocked")
    # legacy integer override format still accepted
    assert CardmarketMapper().build(ld10_products(), cards, {key: 1234}).slots[key]["p"] == 1234


def test_mapping_serialization_roundtrip_and_stats():
    cards = ld10_cards()
    mapping = CardmarketMapper().build(ld10_products(), cards)
    restored = CardmarketMapping.from_dict(mapping.to_dict())
    assert restored.slots == mapping.slots and restored.identities[str(TROOPER_ID)] == f"k{TROOPER_KONAMI}"
    assert mapping.stats["mapping_coverage_pct"] == 100.0
    assert CardmarketMapping.from_dict({"version": 1, "slots": {"x": {}}}).slots == {}  # old format ignored safely
    assert LD10_NAME
