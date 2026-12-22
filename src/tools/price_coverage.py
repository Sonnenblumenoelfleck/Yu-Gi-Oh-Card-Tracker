"""Read-only report: how many printings and owned copies have a price, and how sure it is.

    python -m src.tools.price_coverage [--data DIR] [--json] [--collections]

Run it in the installation folder (for example as the service user). It reads ``data/`` and writes nothing: no
file is created, changed or removed, no download is made, and nothing leaves the machine. With ``--collections``
it also counts owned copies; card names and collection contents are not printed, only numbers.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional


def _read_gzip_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with gzip.open(path, "rb") as handle:
            return json.loads(handle.read())
    except (OSError, EOFError, ValueError):
        return None


def _language(code: str) -> str:
    from src.services.art_sources import CODE_RE

    match = CODE_RE.match(code or "")
    region = (match.group("region") if match else "").upper()
    return {"": "EN (no region)", "E": "EN (old EU)", "G": "DE (old)", "F": "FR (old)", "I": "IT (old)",
            "S": "ES (old)", "P": "PT (old)"}.get(region, region)


def report(data: str, with_collections: bool) -> Dict[str, Any]:
    from src.services.market_values import MARKS, certainty_of

    prices = os.path.join(data, "prices")
    current = _read_gzip_json(os.path.join(prices, "current.json.gz"))
    links = _read_gzip_json(os.path.join(prices, "links.json.gz"))
    out: Dict[str, Any] = {"data": os.path.abspath(data), "values_file": bool(current), "links_file": bool(links)}
    if not current:
        out["note"] = "No values yet: the price book is built after the first automatic price update."
        return out
    rows = current["printings"]
    names = current.get("mark_names") or MARKS
    kinds: Counter = Counter()
    by_language: Dict[str, Counter] = defaultdict(Counter)
    by_rarity: Dict[str, Counter] = defaultdict(Counter)
    index = {}
    for card_id, code, rarity, cents, confirmed, bits in zip(rows["card_id"], rows["set_code"], rows["rarity"],
                                                             rows["value"], rows["confirmed"], rows["marks"]):
        marks = [name for n, name in enumerate(names) if bits & (1 << n)]
        kind = certainty_of(cents / 100 if cents is not None else None, marks, bool(confirmed))
        kinds[kind] += 1
        by_language[_language(code)][kind] += 1
        by_rarity[rarity][kind] += 1
        index[(card_id, code.upper(), rarity)] = kind
    total = sum(kinds.values())

    def shares(counter: Counter) -> Dict[str, Any]:
        n = sum(counter.values())
        return {"printings": n, **{k: round(100 * counter[k] / n, 2) for k in ("verified", "manual", "inferred", "estimated", "unknown") if n}}

    out.update(rule=current.get("rule_version"), day=current.get("day"), price_date=current.get("price_date"),
               printings=shares(kinds), by_language={k: shares(v) for k, v in sorted(by_language.items())},
               by_rarity={k: shares(v) for k, v in sorted(by_rarity.items(), key=lambda kv: -sum(kv[1].values()))[:25]})
    if links:
        methods = Counter(row[4] for row in links.get("printings") or [])
        out["link_methods"] = dict(methods)
        out["conflicts_with_cardtrader"] = len(links.get("conflicts") or [])
    if with_collections:
        out["collections"] = _owned(data, index)
    out["note"] = ("verified = product certain; inferred = concluded from prices or the other versions; estimated = "
                   "lowest of several possible products or converted from dollars; the fallback price is never counted.")
    out["printings_total"] = total
    return out


def _owned(data: str, index: Dict[Any, str]) -> Dict[str, Any]:
    from src.core import rarities
    from src.services.art_sources import code_key

    twins: Dict[Any, List[str]] = defaultdict(list)
    for (card_id, code, rarity), kind in index.items():
        twins[card_id, code_key(code), rarities.key(rarity)].append(kind)
    folder = os.path.join(data, "collections")
    copies: Counter = Counter()
    printings: Counter = Counter()
    files = 0
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                collection = json.load(handle)
        except (OSError, ValueError):
            continue
        files += 1
        for card in collection.get("cards") or []:
            for variant in card.get("variants") or []:
                qty = sum(int(e.get("quantity") or 0) for e in variant.get("entries") or [])
                if qty <= 0:
                    continue
                key = (card.get("card_id"), (variant.get("set_code") or "").upper(), variant.get("rarity"))
                kind = index.get(key)
                if kind is None:
                    same = set(twins.get((card.get("card_id"), code_key(variant.get("set_code") or ""),
                                          rarities.key(variant.get("rarity") or "")), []))
                    kind = same.pop() if len(same) == 1 else "unknown"
                copies[kind] += qty
                printings[kind] += 1
    total_c, total_p = sum(copies.values()), sum(printings.values())
    return {"collections": files, "copies": total_c, "owned_printings": total_p,
            "copies_pct": {k: round(100 * v / total_c, 2) for k, v in copies.items()} if total_c else {},
            "printings_pct": {k: round(100 * v / total_p, 2) for k, v in printings.items()} if total_p else {}}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only price coverage report")
    parser.add_argument("--data", default="data", help="data folder (default: ./data)")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--collections", action="store_true", help="also count owned copies (numbers only)")
    args = parser.parse_args(argv)
    result = report(args.data, args.collections)
    if args.json:
        print(json.dumps(result, indent=1))
        return 0
    print(f"Data: {result['data']}")
    if not result.get("values_file"):
        print(result["note"])
        return 0
    print(f"Rule {result['rule']}, values of {result['day']}, Cardmarket prices of {result['price_date']}")
    print(f"Printings: {result['printings_total']:,}  {result['printings']}")
    for title in ("by_language", "by_rarity"):
        print(f"\n{title.replace('_', ' ').capitalize()}:")
        for key, value in result[title].items():
            print(f"  {key:<34} {value}")
    if "link_methods" in result:
        print(f"\nLink methods: {result['link_methods']}; conflicts with CardTrader: {result['conflicts_with_cardtrader']}")
    if "collections" in result:
        print(f"\nOwned: {result['collections']}")
    print(f"\n{result['note']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
