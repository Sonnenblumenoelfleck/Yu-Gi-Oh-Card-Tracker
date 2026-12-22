"""Links from several kinds of evidence: CardTrader's cross references, elimination, rarity names, voted expansions.

Shaped after real cases (VASM-EN004/DE004 Super Rare and Collector's Rare, MP25-EN145, LD10-EN019, RA01, SGX3-ENI31),
but every set, card, number and product is invented: no Cardmarket data in the repository.
"""

from types import SimpleNamespace

from src.services import market_links as ml

SET, PREFIX = "Invented Smashers", "INVS"


def card(number, name, *printings):
    return SimpleNamespace(id=number, name=name, card_sets=[
        SimpleNamespace(set_name=s, set_code=c, set_rarity=r) for s, c, r in printings])


def links_for(catalog, products, cross=None, us=None, europe=None, expansions=None):
    sets = ml.sets_of(catalog)
    found = expansions if expansions is not None else ml.match_expansions(products, [], sets)
    conflicts = {}
    links = ml.cardmarket_links(sets, products, found, europe or {}, us or {}, cross or {}, conflicts)
    return links, conflicts


def smashers(extra_cards=8):
    """One set: card 1 in Super Rare and Collector's Rare (two products, V.1 and V.2), the others once."""
    catalog = [card(1, "Invented Dark Blade", (SET, f"{PREFIX}-EN004", "Super Rare"), (SET, f"{PREFIX}-EN004", "Collector's Rare"))]
    products = [{"idProduct": 9001, "idExpansion": 77, "name": "Invented Dark Blade (V.1 - Super Rare)"},
                {"idProduct": 9002, "idExpansion": 77, "name": "Invented Dark Blade (V.2 - Collector's Rare)"}]
    for n in range(2, 2 + extra_cards):
        catalog.append(card(n, f"Invented Card {n}", (SET, f"{PREFIX}-EN{n + 10:03}", "Common")))
        products.append({"idProduct": 9100 + n, "idExpansion": 77, "name": f"Invented Card {n}"})
    return catalog, products


SR, CR = (1, f"{PREFIX}-EN004", "Super Rare"), (1, f"{PREFIX}-EN004", "Collector's Rare")


def test_two_versions_without_evidence_stay_unconfirmed():
    catalog, products = smashers()
    links, _ = links_for(catalog, products)
    assert links[CR] == ml.Link((9001, 9002), ml.OPEN) and not links[CR].confirmed
    assert links[SR] == ml.Link((9001, 9002), ml.OPEN)


def test_a_cross_reference_names_the_collectors_rare_and_the_super_rare_is_the_one_left():
    catalog, products = smashers()
    links, conflicts = links_for(catalog, products, cross={CR: 9002})
    assert links[CR] == ml.Link((9002,), ml.CROSS)
    assert links[SR] == ml.Link((9001,), ml.ELIMINATED)
    assert ml.CERTAINTY[links[CR].method] == "verified" and ml.CERTAINTY[links[SR].method] == "inferred"
    assert not conflicts


def test_version_numbers_and_prices_never_decide_against_a_cross_reference():
    catalog, products = smashers()
    # The US prices would prove the opposite order (V.1 dearer); the stated link wins and the order is not used.
    us = {SR: 30.0, CR: 0.5}
    europe = {9001: 30.0, 9002: 0.4}
    links, _ = links_for(catalog, products, cross={CR: 9002, SR: 9001}, us=us, europe=europe)
    assert links[CR] == ml.Link((9002,), ml.CROSS) and links[SR] == ml.Link((9001,), ml.CROSS)


def test_a_cross_reference_to_a_product_of_another_card_is_a_conflict_and_ignored():
    catalog, products = smashers()
    links, conflicts = links_for(catalog, products, cross={CR: 9103})  # CardTrader's mistake: another card
    assert links[CR].method == ml.OPEN and conflicts[CR] == (9103,)


def test_two_versions_named_for_the_same_product_are_both_left_open():
    catalog, products = smashers()
    links, _ = links_for(catalog, products, cross={CR: 9002, SR: 9002})
    assert links[CR].method == links[SR].method == ml.OPEN


def test_one_product_for_one_printing_is_exact_and_a_disagreeing_cross_reference_does_not_change_it():
    catalog, products = smashers()
    one = (3, f"{PREFIX}-EN013", "Common")
    links, conflicts = links_for(catalog, products, cross={one: 9104})
    assert links[one] == ml.Link((9103,), ml.EXACT) and conflicts[one] == (9104,)


def test_rarities_are_never_merged():
    catalog, products = smashers()
    links, _ = links_for(catalog, products, cross={CR: 9002})
    assert links[CR].products != links[SR].products


def test_tcgplayer_names_for_the_same_rarity_are_matched_only_when_unique():
    catalog = [card(1, "Invented Card", ("Rarity Set", "INVR-EN001", "Collector's Rare"),
                    ("Rarity Set", "INVR-EN001", "Ultimate Rare"), ("Rarity Set", "INVR-EN001", "Secret Rare")),
               card(2, "Other Card", ("Old Set", "INVO-001", "Short Print"))]
    tcg = [[501, 1, "Invented Card", "INVR-EN001", "Prismatic Collector's Rare"],
           [502, 1, "Invented Card", "INVR-EN001", "Prismatic Ultimate Rare"],
           [503, 1, "Invented Card", "INVR-EN001", "Secret Rare"],
           [504, 2, "Other Card", "INVO-001", "Common / Short Print"]]
    links = ml.tcgplayer_links(ml.sets_of(catalog), tcg, {"1": "Rarity Set", "2": "Old Set"})
    assert links[1, "INVR-EN001", "Collector's Rare"] == (501,)
    assert links[1, "INVR-EN001", "Ultimate Rare"] == (502,)
    assert links[1, "INVR-EN001", "Secret Rare"] == (503,)
    assert links[2, "INVO-001", "Short Print"] == (504,)


def test_a_shared_tcgplayer_name_is_not_used_when_two_printings_could_mean_it():
    catalog = [card(2, "Other Card", ("Old Set", "INVO-001", "Short Print"), ("Old Set", "INVO-001", "Common"))]
    tcg = [[504, 2, "Other Card", "INVO-001", "Common / Short Print"]]
    links = ml.tcgplayer_links(ml.sets_of(catalog), tcg, {"2": "Old Set"})
    assert links == {}


def test_a_set_without_a_fitting_expansion_gets_the_one_cardtrader_puts_nearly_all_its_cards_in():
    catalog = [card(n, f"Promo Card {n}", ("Invented Promotion", f"INVP-EN{n:03}", "Ultra Rare")) for n in range(1, 6)]
    products = [{"idProduct": 7000 + n, "idExpansion": 40, "name": f"Promo Card {n}"} for n in range(1, 6)]
    products += [{"idProduct": 7100 + n, "idExpansion": 41, "name": f"Promo Card {n}"} for n in range(1, 6)]
    sets = ml.sets_of(catalog)
    cross = {(n, f"INVP-EN{n:03}", "Ultra Rare"): 7000 + n for n in range(1, 5)}
    found = ml.expansions_from_cross(sets, products, {}, cross)
    assert found[("Invented Promotion", "INVP")] == [40]
    links = ml.cardmarket_links(sets, products, found, {}, {}, cross)
    assert links[5, "INVP-EN005", "Ultra Rare"] == ml.Link((7005,), ml.EXACT)  # card 5 had no cross reference


def test_one_or_two_cross_references_never_decide_a_set():
    catalog = [card(n, f"Promo Card {n}", ("Invented Promotion", f"INVP-EN{n:03}", "Ultra Rare")) for n in range(1, 6)]
    products = [{"idProduct": 7000 + n, "idExpansion": 40, "name": f"Promo Card {n}"} for n in range(1, 6)]
    cross = {(1, "INVP-EN001", "Ultra Rare"): 7001, (2, "INVP-EN002", "Ultra Rare"): 7002}
    assert ml.expansions_from_cross(ml.sets_of(catalog), products, {}, cross) == {}


def test_split_votes_decide_nothing():
    catalog = [card(n, f"Promo Card {n}", ("Invented Promotion", f"INVP-EN{n:03}", "Ultra Rare")) for n in range(1, 9)]
    products = [{"idProduct": 7000 + n, "idExpansion": 40 + n % 2, "name": f"Promo Card {n}"} for n in range(1, 9)]
    cross = {(n, f"INVP-EN{n:03}", "Ultra Rare"): 7000 + n for n in range(1, 9)}
    assert ml.expansions_from_cross(ml.sets_of(catalog), products, {}, cross) == {}


def test_a_cross_reference_to_a_product_with_another_name_does_not_vote():
    catalog = [card(n, f"Promo Card {n}", ("Invented Promotion", f"INVP-EN{n:03}", "Ultra Rare")) for n in range(1, 6)]
    products = [{"idProduct": 7000 + n, "idExpansion": 40, "name": f"Unrelated Card {n}"} for n in range(1, 6)]
    cross = {(n, f"INVP-EN{n:03}", "Ultra Rare"): 7000 + n for n in range(1, 6)}
    assert ml.expansions_from_cross(ml.sets_of(catalog), products, {}, cross) == {}
