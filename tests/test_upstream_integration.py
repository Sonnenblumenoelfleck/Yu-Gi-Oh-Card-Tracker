"""Fork-specific integration with upstream #591 (catalog overlay), #602 (backups) and #603
(price history): supplements are not frozen into the overlay, regenerable local resources
stay out of bundles and survive a restore, and price changes from other processes and the
nightly owned-printing snapshot go through the price history store."""
import asyncio
import json
import os

from src.core.models import ApiCard, ApiCardSet
from src.services import backup_service as bs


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
def test_backups_leave_out_regenerable_resources_and_restore_carries_them_over(tmp_path):
    data = tmp_path / "data"
    _write(str(data / "collections" / "Main.json"), json.dumps({"name": "Main", "cards": []}))
    _write(str(data / "advisor" / "exclusions.json"), '{"deck": [1]}')          # user data: kept
    for rel in bs.GENERATED_FILES:
        _write(str(data / rel), "generated")
    _write(str(data / "duel" / "bundles" / "engine.so"), "engine")
    _write(str(data / "sources" / "yaml_yugi" / "cards.json"), "[]")
    bundle = tmp_path / "b.zip"
    bs.export_bundle(str(bundle), str(data))
    import zipfile
    names = set(zipfile.ZipFile(bundle).namelist())
    assert "data/advisor/exclusions.json" in names and "data/collections/Main.json" in names
    assert not any(n.startswith(("data/duel/", "data/sources/")) for n in names)
    assert not any(n == "data/" + rel for rel in bs.GENERATED_FILES for n in names)

    target = tmp_path / "target" / "data"
    _write(str(target / "duel" / "bundles" / "engine.so"), "installed engine")
    _write(str(target / "sources" / "yaml_yugi" / "cards.json"), "[1]")
    _write(str(target / "advisor" / "sync_state.json"), '{"collection_revision": 41}')
    bs.restore_bundle(str(bundle), str(target))
    assert open(target / "duel" / "bundles" / "engine.so").read() == "installed engine"
    assert open(target / "sources" / "yaml_yugi" / "cards.json").read() == "[1]"
    assert json.load(open(target / "advisor" / "sync_state.json"))["collection_revision"] == 41
    assert open(target / "advisor" / "exclusions.json").read() == '{"deck": [1]}'


# --------------------------------------------------------------------------- price history
def test_price_written_by_another_process_is_picked_up(tmp_path):
    from src.services.pricing_service import PricingService

    a = PricingService(str(tmp_path / "prices" / "daily_card_pricing.json"),
                       str(tmp_path / "prices" / "offers.json"))
    b = PricingService(str(tmp_path / "prices" / "daily_card_pricing.json"),
                       str(tmp_path / "prices" / "offers.json"))
    assert a.market_price("1", "v1") is None
    gen = a.generation
    b.history.add_points([{"subject": {"kind": "variant", "card_id": "1", "variant_id": "v1"},
                           "source": "cardmarket-priceguide", "currency": "EUR", "price_type": "trend",
                           "observed_at": "2026-12-18", "price": 2.5}])
    assert a.reload_if_changed() is True
    assert a.generation > gen
    assert a.market_price("1", "v1") == 2.5
    assert a.reload_if_changed() is False


def test_nightly_owned_snapshot_writes_price_history(tmp_path):
    from types import SimpleNamespace

    from src.core.models import Collection, CollectionCard, CollectionEntry, CollectionVariant
    from src.core.persistence import PersistenceManager
    from src.services.data_update_manager import DataUpdateManager
    from src.services.pricing_service import PricingService

    pm = PersistenceManager(data_dir=str(tmp_path / "collections"), decks_dir=str(tmp_path / "decks"))
    pm.save_collection(Collection(name="Main", cards=[CollectionCard(card_id=1, name="A", variants=[
        CollectionVariant(variant_id="v1", set_code="LOB-EN001", rarity="Ultra Rare",
                          entries=[CollectionEntry(quantity=2)])])]), "main.json")
    pricing = PricingService(str(tmp_path / "prices" / "daily.json"), str(tmp_path / "prices" / "offers.json"))
    quote = SimpleNamespace(has_price=True, source="cardmarket_price_guide", price=3.25, metric="trend")
    mgr = DataUpdateManager.__new__(DataUpdateManager)
    mgr.persistence = pm
    mgr.legacy_pricing = pricing
    mgr.cardmarket = SimpleNamespace(price_created_at="2026-12-18T10:00:00", quote=lambda *a, **k: quote)
    mgr.valuation = SimpleNamespace(value_collection=lambda c: SimpleNamespace(to_dict=lambda: {}))
    mgr.history = None
    mgr.state = SimpleNamespace(mark_result=lambda *a, **k: None)
    res = mgr.record_owned_history_and_value()
    assert res["history_points_written"] == 1
    assert pricing.market_price("1", "v1") == 3.25
    info = pricing.market_price_info("1", "v1")
    assert info["date"] == "2026-12-18" and info["source"] == "cardmarket-priceguide"
    assert not os.path.exists(tmp_path / "prices" / "daily.json")     # the legacy file is not the store
