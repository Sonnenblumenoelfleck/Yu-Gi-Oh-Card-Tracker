"""Localized database merge: German completeness, identity, idempotency, safety."""

import copy

from src.core.models import ApiCard
from src.core.utils import generate_variant_id, transform_set_code
from src.services.multisource.localized_merge import SYNTHETIC_ID_BASE, LocalizedDatabaseMerger
from tests.multisource_fixtures import (
    TROOPER_ID,
    TROOPER_KONAMI,
    api_card,
    api_set,
    english_reference,
    printing,
    trooper_yy,
    yy_cards,
    yy_raw,
)


def merge(lang, local, raws, reference=None):
    return LocalizedDatabaseMerger().merge(lang, local, yy_cards(raws), reference)


def by_id(cards):
    return {c.id: c for c in cards}


def test_missing_german_card_is_imported_with_genuine_german_data():
    # YGOPRODeck's German database lacks Volcanic Trooper entirely (real regression).
    result = merge("de", [], [trooper_yy()], english_reference())
    card = by_id(result.cards)[TROOPER_ID]
    assert card.name == "Vulkanischer Soldat"
    assert card.name_en == "Volcanic Trooper"
    assert card.konami_id == TROOPER_KONAMI
    assert "Volcanic Trooper" not in card.desc  # German text, not the English template
    assert [(s.set_code, s.set_rarity, s.print_language, s.source) for s in card.card_sets] == [
        ("LD10-DE019", "Ultra Rare", "DE", "yaml_yugi")
    ]
    # Technical metadata comes from the English reference, not fabricated.
    assert card.type == "Effect Monster" and card.attribute == "FIRE" and card.card_images[0].id == TROOPER_ID
    assert result.report.cards_added == 1 and result.report.printings_added == 1


def test_localized_set_code_is_genuine_not_rewritten_from_english():
    raw = trooper_yy()
    raw["sets"]["de"] = [printing("LD10-DE020", ["Ultra Rare"])]  # deliberately different number
    result = merge("de", [], [raw], english_reference())
    codes = [s.set_code for s in by_id(result.cards)[TROOPER_ID].card_sets]
    assert codes == ["LD10-DE020"]  # never derived as LD10-EN019 -> LD10-DE019


def test_existing_german_card_gets_localized_printing_and_keeps_english_printing():
    local = [api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")])]
    result = merge("de", local, [trooper_yy()], english_reference())
    card = by_id(result.cards)[TROOPER_ID]
    assert [s.set_code for s in card.card_sets] == ["LD10-EN019", "LD10-DE019"]
    assert result.report.cards_added == 0


def test_variant_ids_match_existing_collection_references():
    # Collections created before the merge store transform_set_code(EN -> DE) + generate_variant_id.
    legacy_code = transform_set_code("LD10-EN019", "DE")
    legacy_variant = generate_variant_id(TROOPER_ID, legacy_code, "Ultra Rare", TROOPER_ID)
    result = merge("de", [], [trooper_yy()], english_reference())
    assert by_id(result.cards)[TROOPER_ID].card_sets[0].variant_id == legacy_variant


def test_merge_is_idempotent_and_prevents_duplicates():
    local = [api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")])]
    first = merge("de", local, [trooper_yy()], english_reference())
    snapshot = [c.model_dump() for c in first.cards]
    second = merge("de", copy.deepcopy(first.cards), [trooper_yy(), trooper_yy()], english_reference())
    assert [c.model_dump() for c in second.cards] == snapshot
    assert second.report.printings_added == 0 and second.report.cards_added == 0


def test_alternative_password_resolves_to_existing_card():
    # YAML Yugi's password 10443957 is an alt-art image id of YGOPRODeck card 10443958.
    raw = yy_raw(10443957, 11765, {"en": "Cyber Dragon Infinity", "de": "Cyberdrache Unendlichkeit"},
                 {"de": [printing("MP15-DE001", ["Ultra Rare"], "Mega Pack")]}, monster_type_line="Machine / Xyz / Effect")
    result = merge("de", [], [raw], english_reference())
    assert 10443957 not in by_id(result.cards)
    card = by_id(result.cards)[10443958]
    assert card.card_sets[0].set_code == "MP15-DE001"


def test_localized_entry_under_alt_id_is_recognised_via_konami_enrichment():
    local = [api_card(10443957, "Cyberdrache Unendlichkeit", [api_set(10443957, "MP15-EN001", "Ultra Rare", "Mega Pack")])]
    raw = yy_raw(10443957, 11765, {"en": "Cyber Dragon Infinity", "de": "Cyberdrache Unendlichkeit"},
                 {"de": [printing("MP15-DE001", ["Ultra Rare"], "Mega Pack")]})
    result = merge("de", local, [raw], english_reference())
    assert result.report.identity_conflicts == 0
    assert len(result.cards) == 1 and result.cards[0].konami_id == 11765


def test_leading_zero_password_keeps_numeric_identity():
    raw = yy_raw(473469, 4941, {"en": "Driving Snow", "de": "Schneetreiben"},
                 {"de": [printing("LOB-G001", ["Common"], "Legend")]}, card_type="Trap", property="Normal")
    result = merge("de", [], [raw], english_reference())
    card = by_id(result.cards)[473469]
    assert card.name == "Schneetreiben" and card.card_sets[0].set_code == "LOB-G001"


def test_card_without_printed_password_uses_fake_password_or_synthetic_id():
    obelisk = yy_raw(None, 4998, {"en": "Obelisk the Tormentor", "de": "Obelisk der Peiniger"},
                     {"de": [printing("YGLD-DEA01", ["Ultra Rare"], "Yugi's Legendary Decks")]},
                     fake_password=10000000, monster_type_line="Divine-Beast / Effect", level=10)
    no_ids = yy_raw(None, 21000, {"en": "Brand New", "de": "Ganz Neu"},
                    {"de": [printing("ABCD-DE001", ["Common"], "Some Set")]})
    reference = english_reference() + [api_card(10000000, "Obelisk the Tormentor", [], konami=4998, type="Effect Monster")]
    result = merge("de", [], [obelisk, no_ids], reference)
    ids = by_id(result.cards)
    assert ids[10000000].name == "Obelisk der Peiniger"
    assert ids[SYNTHETIC_ID_BASE + 21000].name == "Ganz Neu"
    # repeated merges produce the same synthetic id
    again = merge("de", [], [no_ids], reference)
    assert again.cards[0].id == SYNTHETIC_ID_BASE + 21000


def test_card_unknown_to_ygoprodeck_is_built_from_yaml_yugi_metadata():
    raw = yy_raw(12345678, 22000, {"en": "New Link", "de": "Neuer Link"},
                 {"de": [printing("NEWS-DE001", ["Secret Rare"], "New Set")]},
                 monster_type_line="Cyberse / Link / Effect", level=None, link_arrows=["↙", "↘"], atk=1500)
    reference = english_reference() + [
        api_card(1, "Some Link", [], type="Link Monster", frameType="link", typeline=["Cyberse", "Link", "Effect"])
    ]
    result = merge("de", [], [raw], reference)
    card = by_id(result.cards)[12345678]
    assert (card.type, card.frameType, card.race) == ("Link Monster", "link", "Cyberse")
    assert card.linkmarkers == ["Bottom-Left", "Bottom-Right"] and card.linkval == 2 and card.level is None
    assert card.card_images == [] and card.archetype is None
    assert result.report.cards_added_without_template == 1


def test_quarter_century_secret_rare_with_empty_abbreviation_is_imported():
    local = [api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "RA03-EN019", "Quarter Century Secret Rare", "RA03", set_rarity_code="")])]
    raw = trooper_yy()
    raw["sets"]["de"] = [printing("RA03-DE019", ["Quarter Century Secret Rare", "Super Rare"], "Rarity Collection 3")]
    result = merge("de", local, [raw], english_reference())
    rarities = sorted(s.set_rarity for s in by_id(result.cards)[TROOPER_ID].card_sets if s.set_code == "RA03-DE019")
    assert rarities == ["Quarter Century Secret Rare", "Super Rare"]


def test_missing_translation_is_reported_not_fabricated():
    raw = yy_raw(55555555, 23000, {"en": "Untranslated"}, {"de": [printing("ABCD-DE002", ["Common"], "Some Set")]})
    result = merge("de", [], [raw], english_reference())
    assert result.cards == []
    assert result.report.missing_translations == 1


def test_unofficial_translation_is_skipped_by_default():
    raw = yy_raw(55555556, 23001, {"en": "Fan", "de": "Fan-Übersetzung"}, {"de": [printing("ABCD-DE003", ["Common"], "S")]},
                 is_translation_unofficial={"name": {"de": True}})
    assert merge("de", [], [raw], english_reference()).report.unofficial_translations_skipped == 1


def test_preliminary_and_foreign_region_codes_and_missing_rarities_are_excluded():
    raw = trooper_yy()
    raw["sets"]["de"] = [
        printing("MZMC-DE0??", None, "Maze of Machines"),
        printing("LD10-EN019", ["Ultra Rare"]),  # English code listed under German: rejected
        printing("IMPH-DE012", [], "Impact"),
    ]
    result = merge("de", [], [raw], english_reference())
    report = result.report
    assert report.preliminary_set_codes == 1
    assert report.region_mismatches >= 1
    assert report.printings_without_rarity == 1
    codes = {s.set_code for c in result.cards for s in c.card_sets}
    assert "LD10-EN019" not in codes and "MZMC-DE0??" not in codes


def test_existing_entries_and_manual_corrections_are_preserved():
    manual = api_set(TROOPER_ID, "LD10-DE019", "Ultra Rare", cardmarket_url="https://cardmarket/x", set_price="9.99")
    manual.image_id = 999  # manually corrected artwork
    local = [api_card(TROOPER_ID, "Mein Name", [manual], desc="corrected text")]
    result = merge("de", local, [trooper_yy()], english_reference())
    card = by_id(result.cards)[TROOPER_ID]
    assert card.name == "Mein Name" and card.desc == "corrected text"
    assert len(card.card_sets) == 1
    s = card.card_sets[0]
    assert (s.cardmarket_url, s.set_price, s.image_id) == ("https://cardmarket/x", "9.99", 999)


def test_identity_conflict_is_reported_and_skipped():
    reference = english_reference()
    raw = yy_raw(TROOPER_ID, 99999, {"en": "Volcanic Trooper", "de": "Vulkanischer Soldat"},
                 {"de": [printing("LD10-DE019", ["Ultra Rare"])]})
    result = merge("de", [], [raw], reference)
    assert result.cards == [] and result.report.identity_conflicts == 1


def test_custom_yugipedia_card_is_reused_instead_of_duplicated():
    custom = api_card(912345678, "Vulkanischer Soldat", [])
    result = merge("de", [custom], [trooper_yy()], [])
    assert [c.id for c in result.cards] == [912345678]
    assert result.cards[0].card_sets[0].set_code == "LD10-DE019"


def test_all_supported_languages_use_their_own_region_codes():
    for lang, code in (("en", "LD10-EN019"), ("fr", "LD10-FR019"), ("it", "LD10-IT019"), ("pt", "LD10-PT019")):
        reference = english_reference() if lang != "en" else None
        local = [] if lang != "en" else [api_card(TROOPER_ID, "Volcanic Trooper", [], konami=TROOPER_KONAMI)]
        result = merge(lang, local, [trooper_yy()], reference)
        codes = [s.set_code for c in result.cards for s in c.card_sets]
        assert codes == [code], lang


def test_legacy_database_without_new_fields_still_loads():
    legacy = {
        "id": 1, "name": "Old", "type": "Normal Monster", "frameType": "normal", "desc": "",
        "card_sets": [{"set_name": "S", "set_code": "S-EN001", "set_rarity": "Common", "variant_id": "v"}],
    }
    card = ApiCard(**legacy)
    assert card.konami_id is None and card.alt_ids == [] and card.card_sets[0].source is None


def test_english_merge_is_idempotent_for_cards_unknown_to_ygoprodeck():
    raw = yy_raw(12345679, 22001, {"en": "Only In Yaml"}, {"en": [printing("NEWS-EN002", ["Common"], "New Set")]})
    reference = english_reference()
    first = LocalizedDatabaseMerger().merge("en", copy.deepcopy(reference), yy_cards([raw]))
    snapshot = [c.model_dump() for c in first.cards]
    second = LocalizedDatabaseMerger().merge("en", copy.deepcopy(first.cards), yy_cards([raw]))
    assert [c.model_dump() for c in second.cards] == snapshot
    assert by_id(second.cards)[12345679].name_en is None


def test_child_processes_get_absolute_paths(tmp_path, monkeypatch):
    """The checks run in the program folder; a data folder elsewhere must still be found (found in a container)."""
    import os
    import subprocess
    from types import SimpleNamespace

    from src.services.multisource import yaml_yugi

    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd) or SimpleNamespace(returncode=0, stderr="", stdout=""))
    monkeypatch.chdir(tmp_path)
    yaml_yugi.build_compact_in_subprocess("data/sources/yaml_yugi/cards.json", "data/sources/yaml_yugi/cards.compact.json", "x")
    yaml_yugi.validate_cards_file_isolated("data/sources/yaml_yugi/cards.json")
    paths = [part for cmd in seen for part in cmd if str(part).endswith(".json")]
    assert len(paths) == 3 and all(os.path.isabs(p) for p in paths)
