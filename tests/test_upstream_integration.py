"""Localized supplements and the catalog overlay (#591): the one-time migration never freezes YAML Yugi printings
or cards into the overlay as local edits."""
import asyncio
import json
import os

from src.core.models import ApiCard, ApiCardSet


def _write(path, content, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as handle:
        handle.write(content)


# --------------------------------------------------------------------------- catalog overlay
def _card(cid, name, sets, source=None):
    return ApiCard(id=cid, name=name, type="Effect Monster", frameType="effect", desc="d", source=source,
                   card_sets=[ApiCardSet(set_name="S", set_code=code, set_rarity="Common", variant_id=vid, source=src)
                              for code, vid, src in sets])


def test_overlay_migration_ignores_multi_source_supplements():
    from src.services.ygo_api import _without_supplements

    local = [
        _card(1, "Trooper", [("LD10-EN019", "a", "ygoprodeck"), ("LD10-DE019", "random-de", "yaml_yugi")]),
        _card(1_000_021_000, "OCG only", [("X-JP001", "j", "yaml_yugi")], source="yaml_yugi"),
        _card(7, "My custom card", [("CUS-001", "c", "custom")], source="custom"),
    ]
    kept = _without_supplements(local)
    assert [c.id for c in kept] == [1, 7]
    assert [s.set_code for s in kept[0].card_sets] == ["LD10-EN019"]
    assert len(local[0].card_sets) == 2            # the loaded database itself is not changed


def test_overlay_migration_records_custom_cards_but_not_supplements(tmp_path, monkeypatch):
    from src.services import catalog_migration, ygo_api

    monkeypatch.setattr(ygo_api, "DB_DIR", str(tmp_path / "db"))
    service = ygo_api.YugiohService()
    monkeypatch.setattr(service, "_get_db_file", lambda lang="en": str(tmp_path / "db" / "card_db.json"))
    _write(str(tmp_path / "db" / "card_db.json"), "[]")
    upstream = [_card(1, "Trooper", [("LD10-EN019", None, None)])]
    for c in upstream:
        for s in c.card_sets:
            s.variant_id = catalog_migration.generate_variant_id(c.id, s.set_code, s.set_rarity, s.image_id)
    local = [
        _card(1, "Trooper", [(upstream[0].card_sets[0].set_code, upstream[0].card_sets[0].variant_id, "ygoprodeck"),
                             ("LD10-DE019", "random-de", "yaml_yugi")]),
        _card(1_000_021_000, "OCG only", [("X-JP001", "j", "yaml_yugi")], source="yaml_yugi"),
        _card(7, "My custom card", [("CUS-001", "c", "custom")]),
    ]
    service._migrate_language_sync("en", local, upstream, {})
    cards = service.overlay.load()["languages"]["en"]["cards"]
    assert "7" in cards and cards["7"].get("card")                # a real local edit is kept
    assert "1000021000" not in cards                              # supplement card is not frozen
    assert not (cards.get("1") or {}).get("variants")             # supplement printing is not frozen


# --------------------------------------------------------------------------- backups
