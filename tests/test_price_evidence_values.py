"""Values with the new evidence: CardTrader cross references, elimination, stated links across languages, blocks,
the old manual mappings, certainty and the pricing modes. All sets, products and prices are invented
(``tests.test_market_values`` builds the world)."""

import json

import pytest

from src.core.models import Collection, CollectionCard, CollectionEntry, CollectionVariant
from src.services import cross_references
from src.services.market_values import CardRef, certainty
from tests.test_market_values import run, world  # noqa: F401  (fixture)

SECRET, SUPER = CardRef(3, "MIX-EN003", "Secret Rare", None, "secret3"), CardRef(3, "MIX-EN003", "Super Rare", None, "super3")
GERMAN_SECRET = CardRef(3, "MIX-DE003", "Secret Rare", None, "de-secret3")


def with_cross_reference(world):  # noqa: F811
    """TCGplayer lists the Secret Rare of card 3, and CardTrader names Cardmarket's product 3003 for it."""
    products = json.loads(world.store.document_path("tcgplayer_products") and "{}")
    products = {"sets": {"7": "Plain Set", "8": "Mixed Set"}, "products": [
        *[[500 + n, 7, f"Test Card {chr(65 + n)}", f"PLN-EN{n:03}", "Ultra Rare"] for n in range(1, 9)],
        [603, 8, "Test Card D", "MIX-EN003", "Secret Rare"]]}
    world.store.write("tcgplayer_products", json.dumps(products).encode())
    world.store.write(cross_references.DOCUMENT, json.dumps({"sets": {"8": {"rows": [[603, 3003, "MIX-EN003", "Secret Rare"]]}}}).encode())
    world.book.use_cross_references = lambda: True  # the owner switched TCGTracking on (it is opt-in)


def test_a_cross_reference_settles_both_versions_and_other_languages_follow(world):  # noqa: F811
    with_cross_reference(world)
    run(world)
    secret, super_, german = world.book.values([SECRET, SUPER, GERMAN_SECRET])
    assert (secret.price.value, secret.link, certainty(secret)) == (50.0, "cross reference", "verified")
    assert "cross_reference" in secret.marks
    assert (super_.price.value, super_.link, certainty(super_)) == (2.0, "elimination", "inferred")
    assert german.price.value == 50.0 and "other_language" in german.marks and certainty(german) == "verified"


def test_without_evidence_the_versions_stay_an_estimate(world):  # noqa: F811
    run(world)
    secret = world.book.values([SECRET])[0]
    assert secret.price.value == 2.0 and secret.price.high == 50.0 and certainty(secret) == "estimated"


def test_a_link_stated_for_english_holds_for_the_german_printing_and_a_block_removes_the_value(world):  # noqa: F811
    run(world)
    world.book.record_link(CardRef(3, "MIX-EN003", "Secret Rare").key, {"cardmarket": 3003, "source": "owner"}, "test")
    german = world.book.values([GERMAN_SECRET])[0]
    assert german.price.value == 50.0 and german.link == "recorded" and certainty(german) == "verified"
    world.book.record_link(CardRef(3, "MIX-DE003", "Secret Rare").key, {"blocked": True, "source": "owner"}, "test")
    german = world.book.values([GERMAN_SECRET])[0]
    assert german.price.value is None and certainty(german) == "unknown"
    assert world.book.values([SECRET])[0].price.value == 50.0  # the English link is untouched


def test_two_different_statements_in_other_languages_decide_nothing(world):  # noqa: F811
    run(world)
    world.book.record_link(CardRef(3, "MIX-EN003", "Secret Rare").key, {"cardmarket": 3003, "source": "owner"}, "test")
    world.book.record_link(CardRef(3, "MIX-FR003", "Secret Rare").key, {"cardmarket": 2003, "source": "owner"}, "test")
    assert certainty(world.book.values([GERMAN_SECRET])[0]) == "estimated"


def mine(*rows):
    return Collection(name="Mine", cards=[CollectionCard(card_id=card, name="x", variants=[CollectionVariant(
        variant_id=variant, set_code=code, rarity=rarity, entries=[CollectionEntry(quantity=quantity)])])
        for card, variant, code, rarity, quantity in rows])


def test_details_show_every_cardmarket_figure_and_the_dollar_price_per_edition(world):  # noqa: F811
    run(world)
    found = world.book.details(CardRef(3, "PLN-EN003", "Ultra Rare", None, "plain3"))
    assert found["cardmarket_products"] == [1003] and found["certainty"] == "verified" and found["method"] == "exact"
    assert found["cardmarket"][1003]["trend"] == 30.0 and found["cardmarket_date"] == "2026-12-30"
    assert found["tcgplayer_product"] == 503 and found["tcgplayer"]["Unlimited"]["market"] == 36.0
    assert found["rate"] == 1.2 and found["tcgplayer_date"] == "2026-12-30"
    nothing = world.book.details(CardRef(3, "NOT-EN003", "Rare"))
    assert nothing["cardmarket_products"] == [] and nothing["certainty"] == "unknown" and nothing["tcgplayer"] == {}


def test_the_review_lists_unverified_owned_printings_dearest_first_and_its_decisions_count(world):  # noqa: F811
    from src.services import price_review

    with_cross_reference(world)
    run(world)
    collection = mine((3, "secret3", "MIX-EN003", "Secret Rare", 1),   # verified: not listed
                      (3, "super3", "MIX-EN003", "Super Rare", 1),     # inferred
                      (5, "secret5", "MIX-EN005", "Secret Rare", 4),   # estimated, up to 50 x 4
                      (6, "none", "NOT-EN006", "Rare", 1))             # unknown
    rows = price_review.review_rows(world.book, [("mine.json", collection)])
    assert [(r.set_code, r.rarity, r.certainty) for r in rows] == [
        ("MIX-EN005", "Secret Rare", "estimated"), ("MIX-EN003", "Super Rare", "inferred"), ("NOT-EN006", "Rare", "unknown")]
    estimated = rows[0]
    assert estimated.candidates == [(2005, 2.0), (3005, 50.0)] and estimated.priority == 200.0
    assert price_review.confirm_many(world.book, rows) == 1  # only the inferred row has a single product
    price_review.confirm(world.book, estimated, 3005)
    assert world.book.values([CardRef(5, "MIX-EN005", "Secret Rare")])[0].price.value == 50.0
    with pytest.raises(LookupError):
        price_review.confirm(world.book, estimated, 999999)
    left = price_review.review_rows(world.book, [("mine.json", collection)])
    assert [(r.set_code, r.certainty) for r in left] == [("NOT-EN006", "unknown")]
    price_review.block(world.book, rows[1])
    assert certainty(world.book.values([SUPER])[0]) == "unknown"
    assert price_review.take_back(world.book, rows[1])


def test_the_coverage_report_reads_and_never_writes(world, tmp_path):  # noqa: F811
    import os

    from src.tools import price_coverage

    with_cross_reference(world)
    run(world)
    data = world.tmp
    (data / "prices").exists() or os.symlink(world.archive.directory, data / "prices")
    os.makedirs(data / "collections", exist_ok=True)
    collection = mine((3, "secret3", "MIX-DE003", "Secret Rare", 2), (6, "none", "NOT-EN006", "Rare", 1))
    (data / "collections" / "mine.json").write_text(collection.model_dump_json())
    before = {p: p.stat().st_mtime_ns for p in data.rglob("*") if p.is_file()}
    result = price_coverage.report(str(data), True)
    assert result["printings"]["verified"] > 0 and result["link_methods"]["cross reference"] == 1
    assert result["collections"]["copies"] == 3 and result["collections"]["copies_pct"] == {"verified": 66.67, "unknown": 33.33}
    assert {p: p.stat().st_mtime_ns for p in data.rglob("*") if p.is_file()} == before


def test_lists_show_the_value_of_the_day_and_unknown_is_not_zero(world, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from src.services import updates
    from src.ui import collection as page

    with_cross_reference(world)
    run(world)
    monkeypatch.setattr(updates, "price_book", world.book)
    card = SimpleNamespace(id=3, card_images=[], card_sets=[], card_prices=[])
    assert page.get_display_price_for_variant(card, "secret3", "MIX-EN003", "Secret Rare") == 50.0
    assert page.get_display_price_for_variant(card, "de", "MIX-DE003", "Secret Rare") == 50.0  # same number
    assert page.get_display_price_for_variant(card, "x", "NOT-EN003", "Rare") is None
    assert page.price_text(None) == "–" and page.price_text(2.5) == "€2.50"


def test_decisions_of_the_review_and_printing_statements_can_be_taken_back_through_the_api(world):  # noqa: F811
    from src.services import price_review

    run(world)
    rows = price_review.review_rows(world.book, [("mine.json", mine((5, "secret5", "MIX-EN005", "Secret Rare", 1)))])
    price_review.confirm(world.book, rows[0], 3005)
    assert world.api.delete("/api/v1/prices/links", params={"item": "card:5/secret5"}).status_code == 200
    assert certainty(world.book.values([CardRef(5, "MIX-EN005", "Secret Rare")])[0]) == "estimated"
    world.book.record_link(CardRef(5, "MIX-EN005", "Secret Rare").key, {"cardmarket": 3005, "source": "owner"}, "test")
    assert world.api.delete("/api/v1/prices/links", params={"item": "card:5/secret5"}).status_code == 200
    assert world.book.recorded() == {}


def test_without_the_owners_consent_cross_references_are_not_used_and_the_file_stays(world):  # noqa: F811
    import os

    with_cross_reference(world)
    world.book.use_cross_references = lambda: False  # opt-in source not switched on
    run(world)
    secret = world.book.values([SECRET])[0]
    assert secret.link == "unconfirmed" and certainty(secret) == "estimated"  # Cardmarket prices still work
    assert secret.price.value == 2.0 and secret.price.high == 50.0
    assert os.path.exists(world.store.document_path(cross_references.DOCUMENT))  # downloaded data is kept
    before = world.book.signature("catalog")
    world.book.use_cross_references = lambda: True
    assert world.book.signature("catalog") != before  # switching the source on rebuilds the links and values


def test_readiness_is_not_read_from_disk_for_every_card(world, monkeypatch):  # noqa: F811
    run(world)
    calls = []
    original = world.book.series.days
    monkeypatch.setattr(world.book.series, "days", lambda source: calls.append(source) or original(source))
    assert all(world.book.ready() for _ in range(500))
    assert len(calls) <= 1  # the folder did not change
    import os
    os.utime(world.book.links_path, None)  # new links: asked again once
    os.utime(world.book.links_path, ns=(1, 1))
    assert world.book.ready() and len(calls) <= 2

