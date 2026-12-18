"""Read-only migration validation tool."""

import json
import os

from src.core.models import Collection
from src.services.collection_editor import CollectionEditor
from src.tools.validate_data import main, validate
from tests.multisource_fixtures import TROOPER_ID, api_card, api_set


def _write(tmp_path, cards, lang="de"):
    os.makedirs(tmp_path / "db", exist_ok=True)
    name = "card_db.json" if lang == "en" else f"card_db_{lang}.json"
    (tmp_path / "db" / name).write_text(json.dumps([c.model_dump(mode="json", by_alias=True) for c in cards]))


def test_reports_unresolved_references_duplicates_and_is_read_only(tmp_path):
    card = api_card(TROOPER_ID, "Vulkanischer Soldat", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")] * 2)
    _write(tmp_path, [card])
    os.makedirs(tmp_path / "collections")
    col = Collection(name="c")
    CollectionEditor.apply_change(col, card, "LD10-DE019", "Ultra Rare", "DE", 3, "Near Mint", False, TROOPER_ID,
                                  storage_location="Box A", mode="ADD")
    (tmp_path / "collections" / "c.json").write_text(json.dumps(col.model_dump(mode="json")))
    before = {p: os.path.getmtime(p) for p in map(str, tmp_path.rglob("*.json"))}
    report = validate(str(tmp_path))
    assert report["databases"]["de"]["duplicate_printings"] == 1
    assert report["collections"]["c.json"] == {"cards": 1, "variants": 1, "total_quantity": 3,
                                               "storage_entries": 1, "unresolved_variants": 1}
    assert not report["errors"] and len(report["warnings"]) == 2
    assert before == {p: os.path.getmtime(p) for p in map(str, tmp_path.rglob("*.json"))}


def test_corrupt_files_are_errors(tmp_path):
    os.makedirs(tmp_path / "db")
    (tmp_path / "db" / "card_db.json").write_text("{broken")
    assert main(["--data-dir", str(tmp_path)]) == 1
