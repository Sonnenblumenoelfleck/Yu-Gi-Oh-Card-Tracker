"""Cross-language search and migration of existing installations."""

import asyncio
from unittest.mock import MagicMock

from src.core.models import Collection
from src.services.card_text_match import card_identity_matches, card_text_matches
from src.services.collection_editor import CollectionEditor
from src.services.search_service import SearchService
from src.services.multisource.localized_merge import LocalizedDatabaseMerger
from src.services.ygo_api import YugiohService
from tests.multisource_fixtures import (
    TROOPER_ID,
    TROOPER_KONAMI,
    api_card,
    api_set,
    english_reference,
    trooper_yy,
    yy_cards,
)


def german_db():
    local = [api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")], name_en="Volcanic Trooper")]
    return LocalizedDatabaseMerger().merge("de", local, yy_cards([trooper_yy()]), english_reference()).cards


def test_identity_match_by_names_passwords_and_konami_id():
    card = german_db()[0]
    for query in ("vulkanischer", "Volcanic Trooper", "volcanic-trooper", "22411609", "022411609", str(TROOPER_KONAMI)):
        assert card_identity_matches(card, query), query
    assert not card_identity_matches(card, "Blue-Eyes")
    assert card_text_matches(api_card(1, "X", [], desc="Pyro text"), "pyro text")


def test_search_service_finds_german_card_by_english_name_konami_and_set_codes():
    service = SearchService()
    service.build_index({"de": german_db()}, primary_language="de")
    for query in ("Volcanic Trooper", "Vulkanischer Soldat", "LD10-DE019", "LD10-EN019", str(TROOPER_KONAMI), "22411609"):
        hits = service.search(query, primary_language="de")
        assert hits and hits[0].card_id == TROOPER_ID, query
    exact = service.search("LD10-DE019", primary_language="de")[0]
    assert exact.matched_text == "LD10-DE019"


def test_ygo_service_lookups_by_konami_english_name_and_alt_ids():
    service = YugiohService()
    cards = german_db()
    cards[0].alt_ids = [100432019]
    service._cards_cache["de"] = cards
    service._rebuild_card_lookups("de", cards)
    assert service.lookup_by_konami_id(TROOPER_KONAMI, "de").id == TROOPER_ID
    assert service.lookup_by_normalized_name("Volcanic Trooper", "de").id == TROOPER_ID
    assert service.search_by_name("Vulkanischer Soldat", "de").id == TROOPER_ID
    assert service.lookup_by_passcode("100432019", "de").id == TROOPER_ID
    printings = service.lookup_by_exact_set_code("LD10-DE019", "de", fallback_languages=False)
    assert [s.set_code for _c, s in printings] == ["LD10-DE019"]


def test_existing_collections_remain_valid_after_migration():
    """A German collection made with upstream (EN code transformed to DE) resolves to the new printing."""
    old_db = [api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")])]
    collection = Collection(name="mine")
    CollectionEditor.apply_change(collection, old_db[0], "LD10-DE019", "Ultra Rare", "DE", 2, "Near Mint", False, TROOPER_ID, mode="ADD")
    before = collection.model_dump()
    new_db = LocalizedDatabaseMerger().merge("de", old_db, yy_cards([trooper_yy()]), english_reference()).cards
    variant = collection.cards[0].variants[0]
    db_variant_ids = {s.variant_id for s in new_db[0].card_sets}
    assert variant.variant_id in db_variant_ids  # reference now points at a real database printing
    assert collection.model_dump() == before  # the collection itself is untouched


def test_migration_from_experimental_manual_merge_creates_no_duplicates():
    """Production may contain entries added by an earlier standalone YAML Yugi script."""
    experimental = api_set(TROOPER_ID, "LD10-DE019", "Ultra Rare")
    experimental.variant_id = "7c8a3e0e-uuid-from-script"  # different id scheme
    local = [api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare"), experimental])]
    merged = LocalizedDatabaseMerger().merge("de", local, yy_cards([trooper_yy()]), english_reference()).cards
    codes = [(s.set_code, s.set_rarity) for s in merged[0].card_sets]
    assert codes.count(("LD10-DE019", "Ultra Rare")) == 1
    assert merged[0].card_sets[1].variant_id == "7c8a3e0e-uuid-from-script"  # existing id preserved


def test_data_services_install_sets_hook_once():
    from src.services import data_services

    service = MagicMock()
    original = data_services.ygo_service
    try:
        data_services.ygo_service = service
        data_services._installed = False
        data_services.install()
        data_services.install()
        service.set_post_merge_hook.assert_called_once()
    finally:
        data_services.ygo_service = original
        data_services._installed = False
    assert asyncio
