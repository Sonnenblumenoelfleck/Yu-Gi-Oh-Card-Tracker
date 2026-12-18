"""Read-only integrity check of an OpenYuGi data directory.

Run from the OpenYuGi working directory (the one containing ``data/``)::

    python -m src.tools.validate_data            # human readable
    python -m src.tools.validate_data --json     # machine readable

Checks (nothing is modified):

* every card database file parses; card/printing counts per language
* duplicate printings (same card, set code, rarity and artwork), e.g. created
  by earlier standalone import scripts - reported, never deleted, because
  collections may reference them
* every collection parses, and every collection variant resolves to a card
  database printing (by variant id, or by card + set code + rarity)
* Cardmarket mapping / manual mapping / price files parse

Exit code 0 = no errors (warnings allowed), 1 = errors found.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from typing import Any, Dict, List

LANGS = ["en", "de", "fr", "it", "pt"]


def _db_path(data_dir: str, lang: str) -> str:
    return os.path.join(data_dir, "db", "card_db.json" if lang == "en" else f"card_db_{lang}.json")


def validate(data_dir: str = "data") -> Dict[str, Any]:
    report: Dict[str, Any] = {"errors": [], "warnings": [], "databases": {}, "collections": {}, "pricing": {}}
    printings_by_lang: Dict[str, Dict[str, Any]] = {}
    for lang in LANGS:
        path = _db_path(data_dir, lang)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as f:
                cards = json.load(f)
        except (OSError, ValueError) as exc:
            report["errors"].append(f"{path}: unreadable ({exc})")
            continue
        variant_ids = set()
        keys = set()
        dup = Counter()
        sources = Counter()
        for card in cards:
            for s in card.get("card_sets") or []:
                key = (card["id"], str(s.get("set_code", "")).upper(), str(s.get("set_rarity", "")).lower(), s.get("image_id"))
                dup[key] += 1
                keys.add((card["id"], key[1], key[2]))
                if s.get("variant_id"):
                    variant_ids.add(s["variant_id"])
                sources[s.get("source") or "legacy"] += 1
        duplicates = {k: n for k, n in dup.items() if n > 1}
        report["databases"][lang] = {
            "cards": len(cards),
            "printings": sum(dup.values()),
            "duplicate_printings": sum(n - 1 for n in duplicates.values()),
            "printings_by_source": dict(sources),
            "cards_with_konami_id": sum(1 for c in cards if c.get("konami_id") is not None),
        }
        if duplicates:
            sample = [f"{k[0]} {k[1]} {k[2]}" for k in list(duplicates)[:10]]
            report["warnings"].append(f"{lang}: {len(duplicates)} duplicated printings (e.g. {', '.join(sample)})")
        printings_by_lang[lang] = {"variant_ids": variant_ids, "keys": keys}

    coll_dir = os.path.join(data_dir, "collections")
    if os.path.isdir(coll_dir):
        sys.path.insert(0, os.getcwd())
        from src.core.persistence import PersistenceManager

        pm = PersistenceManager(coll_dir, os.path.join(data_dir, "decks"))
        all_ids = set().union(*(v["variant_ids"] for v in printings_by_lang.values())) if printings_by_lang else set()
        all_keys = set().union(*(v["keys"] for v in printings_by_lang.values())) if printings_by_lang else set()
        for name in sorted(pm.list_collections()):
            try:
                collection = pm.load_collection(name)
            except Exception as exc:
                report["errors"].append(f"collection {name}: unreadable ({exc})")
                continue
            variants = [(c, v) for c in collection.cards for v in c.variants]
            unresolved: List[str] = []
            for c, v in variants:
                if v.variant_id in all_ids or (c.card_id, v.set_code.upper(), v.rarity.lower()) in all_keys:
                    continue
                unresolved.append(f"{c.card_id} {v.set_code} {v.rarity}")
            report["collections"][name] = {
                "cards": len(collection.cards),
                "variants": len(variants),
                "total_quantity": collection.total_cards,
                "storage_entries": sum(1 for _c, v in variants for e in v.entries if e.storage_location),
                "unresolved_variants": len(unresolved),
            }
            if unresolved and printings_by_lang:
                report["warnings"].append(
                    f"collection {name}: {len(unresolved)} variant(s) not found in any card database "
                    f"(e.g. {', '.join(unresolved[:5])}); they stay in the collection and are shown as unknown"
                )

    for label, rel in (
        ("mapping", ("prices", "cardmarket_mapping.json")),
        ("manual_mappings", ("prices", "cardmarket_overrides.json")),
        ("daily_pricing", ("prices", "daily_card_pricing.json")),
        ("valuation_history", ("prices", "valuation_history.json")),
    ):
        path = os.path.join(data_dir, *rel)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as f:
                data = json.load(f)
            size = len(data.get("slots", {})) if label == "mapping" else len(data)
            report["pricing"][label] = {"entries": size}
        except (OSError, ValueError) as exc:
            report["errors"].append(f"{path}: unreadable ({exc})")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = validate(args.data_dir)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for lang, info in report["databases"].items():
            print(f"DB {lang}: {info['cards']:,} cards, {info['printings']:,} printings, "
                  f"{info['duplicate_printings']} duplicates, {info['cards_with_konami_id']:,} with Konami ID")
        for name, info in report["collections"].items():
            print(f"Collection {name}: {info['cards']} cards, {info['variants']} variants, qty {info['total_quantity']}, "
                  f"{info['unresolved_variants']} unresolved")
        for label, info in report["pricing"].items():
            print(f"Pricing {label}: {info['entries']:,} entries")
        for w in report["warnings"]:
            print("WARNING:", w)
        for e in report["errors"]:
            print("ERROR:", e)
        print("RESULT:", "OK" if not report["errors"] else "ERRORS FOUND")
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
