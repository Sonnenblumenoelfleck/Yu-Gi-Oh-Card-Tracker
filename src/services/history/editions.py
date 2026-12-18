"""Chronological edition index: products, regional release dates and card printings.

Inputs (all local; see :mod:`src.services.history.sources` for the download step):

* ``data/sources/history/ygojson_sets.json``: per product and locale the set-code prefix,
  release date and printed cards (YGOJSON, derived from Yugipedia/YGOPRODeck/YAML Yugi);
* ``data/sources/history/ygoprodeck_cardsets.json``: every TCG product with its TCG date;
* ``data/sources/yaml_yugi/cards.compact.json``: current printings in en/de/fr/it/pt;
* ``data/db/card_db.json``: card identities (alternate passwords) and English printings.

Regions and how a product's date is chosen (never alphabetically, always by date):

========  ===============================================  ======================================
region    verified date                                    fallback (labelled ``inferred``)
========  ===============================================  ======================================
``eu``    earliest of the European locales (eu, de, fr,    English locale date, else the
          it, sp, pt)                                      YGOPRODeck TCG date
``na``    North American / English locale date, else       –
          the YGOPRODeck TCG date
``ocg``   Japanese / Asian-English locale date             –
========  ===============================================  ======================================

A card's release in a region is the earliest date of any product that printed it in one
of the region's locales. Cards without a dated printing in the region are ``unknown`` and
are never treated as eligible by default.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from bisect import bisect_right
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

EDITION_FORMAT = "openyugi-editions"
EDITION_VERSION = 2
REGIONS = ("eu", "na", "ocg")
REGION_LABELS = {"eu": "European TCG", "na": "North American TCG", "ocg": "OCG (Japan/Asia)"}
REGION_LOCALES = {
    "eu": ("eu", "de", "fr", "it", "sp", "pt", "en"),
    "na": ("na", "en"),
    "ocg": ("jp", "ae", "ja"),
}
EU_VERIFIED = ("eu", "de", "fr", "it", "sp", "pt")
YAML_LANG_LOCALE = {"en": "en", "de": "de", "fr": "fr", "it": "it", "pt": "pt", "es": "sp"}
COLLECTION_LANG_LOCALE = {"EN": "en", "DE": "de", "FR": "fr", "IT": "it", "PT": "pt", "ES": "sp", "SP": "sp",
                          "JP": "jp", "JA": "jp", "AE": "ae", "KR": "kr"}

PRODUCT_TYPES = [
    (r"structure deck", "structure_deck"), (r"starter deck|starter set|2-player starter", "starter_deck"),
    (r"duelist pack", "duelist_pack"), (r"\btin\b|tins\b", "tin"),
    (r"promo|promotional|prize|participation|premiere|sneak peek|championship|tournament pack|"
     r"jump|magazine|movie pack|video game|game promotional|turbo pack|astral pack|ots", "promo"),
    (r"legendary collection|collectors|collector's|collection|gold|premium pack|secret slayers|"
     r"25th anniversary|anniversary|rarity collection|quarter century|maximum gold", "collector"),
    (r"legendary decks|legendary duelists|dark beginning|dark legends|duelist saga|duel power|battle pack|"
     r"hidden arsenal|mega pack|reprint|speed duel|duel devastator|dragons of legend|fusion enforcers|"
     r"destiny soldiers|ghosts from the past|spirit warriors|hidden summoners|duelist nexus", "reprint_set"),
    (r"special edition|deluxe edition|advent calendar|box", "special_edition"),
    (r"deck|decks", "preconstructed"),
]


def classify_product(name: str, distribution: Sequence[str] = ()) -> str:
    low = (name or "").lower()
    for pat, kind in PRODUCT_TYPES:
        if re.search(pat, low):
            return kind
    if "preconstructed" in distribution:
        return "preconstructed"
    if "promo" in distribution:
        return "promo"
    return "booster"


def default_path(directory: Optional[str] = None) -> str:
    base = directory or os.environ.get("OPENYUGI_ADVISOR_DIR") or os.path.join(os.getcwd(), "data", "advisor")
    return os.path.join(base, "editions.json.gz")


def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _file_sig(path: str) -> Optional[str]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return f"{st.st_size}:{h.hexdigest()[:16]}"


def input_paths(data_dir: str) -> Dict[str, str]:
    hist = os.path.join(data_dir, "sources", "history")
    return {"ygojson": os.path.join(hist, "ygojson_sets.json"),
            "cardsets": os.path.join(hist, "ygoprodeck_cardsets.json"),
            "yaml": os.path.join(data_dir, "sources", "yaml_yugi", "cards.compact.json"),
            "card_db": os.path.join(data_dir, "db", "card_db.json")}


def fingerprint(data_dir: str) -> str:
    h = hashlib.sha1(f"{EDITION_FORMAT}/{EDITION_VERSION}".encode())
    for key, path in sorted(input_paths(data_dir).items()):
        h.update(f"{key}={_file_sig(path)}".encode())
    return h.hexdigest()


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def build(data_dir: str, log=lambda *_: None) -> Dict[str, Any]:
    t0 = time.time()
    paths = input_paths(data_dir)
    cards = _read_json(paths["card_db"])
    card_ids: Set[int] = set()
    alias: Dict[int, int] = {}
    en_printings: List[Tuple[int, str, str]] = []
    for c in cards:
        if c.get("type") in ("Skill Card", "Token") or not c.get("id"):
            continue
        cid = int(c["id"])
        card_ids.add(cid)
        for a in c.get("alt_ids") or []:
            alias[int(a)] = cid
        for s in c.get("card_sets") or []:
            if s.get("set_name") and s.get("set_code"):
                en_printings.append((cid, s["set_code"], s["set_name"]))
    del cards

    def canon(pw: int) -> Optional[int]:
        if pw in card_ids:
            return pw
        return alias.get(pw)

    editions: List[Dict[str, Any]] = []
    by_name: Dict[str, int] = {}
    # ------------------------------------------------------------------ YGOJSON products
    ygo = _read_json(paths["ygojson"]) if os.path.isfile(paths["ygojson"]) else {"sets": []}
    # card printings: (card, edition, locale, prefix, suffix)
    printings: List[Tuple[int, int, str, str, str]] = []
    for s in ygo.get("sets") or []:
        name = (s.get("name") or {}).get("en") or next(iter((s.get("name") or {}).values()), "")
        if not name:
            continue
        locales = s.get("locales") or {}
        ed = {"id": s.get("id") or f"ygojson:{name}", "name": name, "names": s.get("name") or {},
              "type": classify_product(name, s.get("distribution") or ()), "prefixes": {}, "dates": {},
              "conf": {}, "sources": ["ygojson"], "formats": s.get("formats") or []}
        loc_dates: Dict[str, str] = {}
        for key, loc in locales.items():
            if loc.get("prefix"):
                ed["prefixes"][key] = loc["prefix"]
            if loc.get("date"):
                loc_dates[key] = loc["date"]
        ed["_loc_dates"] = loc_dates
        idx = len(editions)
        editions.append(ed)
        by_name.setdefault(_norm(name), idx)
        for key, loc in locales.items():
            prefix = loc.get("prefix") or ""
            for pw, suffix in loc.get("cards") or []:
                cid = canon(int(pw))
                if cid is not None:
                    printings.append((cid, idx, key, prefix, str(suffix)))
    del ygo
    log(f"ygojson: {len(editions)} products, {len(printings)} printings ({time.time() - t0:.1f}s)")
    # ------------------------------------------------------------------ YGOPRODeck TCG list
    cardsets = _read_json(paths["cardsets"]) if os.path.isfile(paths["cardsets"]) else []
    for cs in cardsets:
        name = cs.get("set_name")
        if not name:
            continue
        idx = by_name.get(_norm(name))
        if idx is None:
            idx = len(editions)
            editions.append({"id": f"ygoprodeck:{name}", "name": name, "names": {"en": name},
                             "type": classify_product(name), "prefixes": {}, "dates": {}, "conf": {},
                             "sources": [], "formats": ["tcg"], "_loc_dates": {}})
            by_name[_norm(name)] = idx
        ed = editions[idx]
        ed["sources"].append("ygoprodeck")
        if cs.get("tcg_date"):
            ed["_tcg_date"] = cs["tcg_date"]
        if cs.get("set_code"):
            ed["code"] = cs["set_code"]
    # ------------------------------------------------------------------ YAML Yugi + card_db printings
    unmatched: Dict[str, int] = {}
    yaml_path = paths["yaml"]
    if os.path.isfile(yaml_path):
        y = _read_json(yaml_path)
        for c in y.get("cards") or []:
            pw = c.get("password")
            cid = canon(int(pw)) if pw else None
            if cid is None:
                continue
            for lang, lst in (c.get("sets") or {}).items():
                loc = YAML_LANG_LOCALE.get(lang)
                if loc is None:
                    continue
                for entry in lst:
                    code, set_name = entry[0], entry[1]
                    idx = by_name.get(_norm(set_name))
                    if idx is None:
                        unmatched[set_name] = unmatched.get(set_name, 0) + 1
                        continue
                    prefix, _, suffix = code.rpartition("-")
                    prefix = prefix + "-" + re.match(r"^[A-Z]*", suffix).group(0) if suffix else code
                    printings.append((cid, idx, loc, prefix, re.sub(r"^[A-Z]*", "", suffix)))
        del y
    for cid, code, set_name in en_printings:
        idx = by_name.get(_norm(set_name))
        if idx is None:
            unmatched[set_name] = unmatched.get(set_name, 0) + 1
            continue
        base, _, suffix = code.rpartition("-")
        letters = re.match(r"^[A-Z]*", suffix).group(0)
        printings.append((cid, idx, "en", f"{base}-{letters}" if letters else base, suffix[len(letters):]))
    log(f"printings joined: {len(printings)} ({time.time() - t0:.1f}s)")
    # ------------------------------------------------------------------ dates per region
    for ed in editions:
        ld = ed.pop("_loc_dates")
        tcg = ed.pop("_tcg_date", None)
        eu = [ld[k] for k in EU_VERIFIED if k in ld]
        if eu:
            ed["dates"]["eu"], ed["conf"]["eu"] = min(eu), "verified"
        elif ld.get("en") or tcg:
            ed["dates"]["eu"], ed["conf"]["eu"] = min(d for d in (ld.get("en"), tcg) if d), "inferred"
        na = [ld[k] for k in ("na", "en") if k in ld] or ([tcg] if tcg else [])
        if na:
            ed["dates"]["na"], ed["conf"]["na"] = min(na), "verified"
        oc = [ld[k] for k in ("jp", "ae") if k in ld]
        if oc:
            ed["dates"]["ocg"], ed["conf"]["ocg"] = min(oc), "verified"
        bases = [p.split("-")[0] for k, p in ed["prefixes"].items() if p and "-" in p]
        primary = ed.get("code") or next((ed["prefixes"][k].split("-")[0] for k in ("en", "na", "eu", "de", "jp")
                                          if "-" in (ed["prefixes"].get(k) or "")), None) or \
            (max(set(bases), key=bases.count) if bases else None)
        codes = set(b for b in bases if len(b) >= 2)
        if primary:
            codes.add(primary)
        ed["codes"] = ([primary] if primary else []) + sorted(codes - {primary})
    # ------------------------------------------------------------------ cards
    region_of_locale = {}
    for region, locs in REGION_LOCALES.items():
        for loc in locs:
            region_of_locale.setdefault(loc, set()).add(region)
    prefix_ids: Dict[str, int] = {}
    locale_ids: Dict[str, int] = {}
    card_print: Dict[int, List[Tuple[int, int, int, str]]] = {}
    seen = set()
    for cid, idx, loc, prefix, suffix in printings:
        key = (cid, idx, loc, prefix, suffix)
        if key in seen:
            continue
        seen.add(key)
        pid = prefix_ids.setdefault(prefix, len(prefix_ids))
        card_print.setdefault(cid, []).append((idx, locale_ids.setdefault(loc, len(locale_ids)), pid, suffix))
    locale_names = [k for k, _ in sorted(locale_ids.items(), key=lambda kv: kv[1])]
    card_release: Dict[str, Dict[str, Any]] = {}
    for cid in card_ids:
        entry: Dict[str, Any] = {}
        prints = card_print.get(cid, [])
        for region in REGIONS:
            best: Optional[Tuple[str, int]] = None
            best_inferred: Optional[Tuple[str, int]] = None
            has_regional = False
            for idx, locid, _pid, _s in prints:
                loc = locale_names[locid]
                if region not in region_of_locale.get(loc, ()):
                    continue
                has_regional = True
                d = editions[idx]["dates"].get(region)
                if not d:
                    continue
                if editions[idx]["conf"].get(region) == "verified":
                    if best is None or d < best[0]:
                        best = (d, idx)
                elif best_inferred is None or d < best_inferred[0]:
                    best_inferred = (d, idx)
            # an inferred (North American) date is only used when no verified regional date exists
            best = best or best_inferred
            if best:
                entry[region] = [best[0], best[1], editions[best[1]]["conf"][region]]
            elif has_regional:
                entry[region] = [None, None, "unknown"]
        card_release[str(cid)] = entry
    data = {
        "meta": {"format": EDITION_FORMAT, "version": EDITION_VERSION, "fingerprint": fingerprint(data_dir),
                 "built": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds": round(time.time() - t0, 2),
                 "unmatched_set_names": dict(sorted(unmatched.items(), key=lambda kv: -kv[1])[:200]),
                 "sources": {k: _file_sig(p) for k, p in paths.items()}},
        "editions": editions,
        "locales": locale_names,
        "prefixes": [p for p, _ in sorted(prefix_ids.items(), key=lambda kv: kv[1])],
        "cards": card_release,
        "printings": {str(cid): v for cid, v in card_print.items()},
    }
    return data


def write(data: Dict[str, Any], path: str) -> int:
    payload = gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode(), 6)
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".editions")
    with os.fdopen(fd, "wb") as fh:
        fh.write(payload)
    os.replace(tmp, path)
    return len(payload)


# ============================================================================ loader
class EditionIndex:
    """Read-only view used by filters, the Deck Advisor and the Deck Generator."""

    def __init__(self, data: Dict[str, Any]):
        self.meta = data["meta"]
        self.editions: List[Dict[str, Any]] = data["editions"]
        self.locales: List[str] = data["locales"]
        self.prefixes: List[str] = data["prefixes"]
        self.cards: Dict[int, Dict[str, Any]] = {int(k): v for k, v in data["cards"].items()}
        self.printings: Dict[int, List[List[Any]]] = {int(k): v for k, v in data["printings"].items()}
        self.prefix_index: Dict[str, int] = {p: i for i, p in enumerate(self.prefixes)}
        self.by_id: Dict[str, int] = {e["id"]: i for i, e in enumerate(self.editions)}
        self._region_of_locale: Dict[str, Set[str]] = {}
        for region, locs in REGION_LOCALES.items():
            for loc in locs:
                self._region_of_locale.setdefault(loc, set()).add(region)

    @classmethod
    def load(cls, path: Optional[str] = None) -> "EditionIndex":
        with gzip.open(path or default_path(), "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("meta", {}).get("format") != EDITION_FORMAT or data["meta"].get("version") != EDITION_VERSION:
            raise ValueError("incompatible edition index; rebuild required")
        return cls(data)

    # ------------------------------------------------------------------ editions
    def edition(self, ref: Any) -> Optional[Dict[str, Any]]:
        if isinstance(ref, int):
            return self.editions[ref] if 0 <= ref < len(self.editions) else None
        i = self.by_id.get(str(ref))
        if i is not None:
            return self.editions[i]
        # allow a set code ("5DS3") or exact name
        low = str(ref).strip().lower()
        best = None
        for e in self.editions:
            if low in (c.lower() for c in e.get("codes", [])) or e["name"].lower() == low:
                if best is None or len(e.get("codes", [])) > len(best.get("codes", [])) or \
                        (e.get("dates") and not best.get("dates")):
                    best = e
        return best

    def date(self, ref: Any, region: str) -> Tuple[Optional[str], str]:
        e = self.edition(ref)
        if e is None:
            return None, "unknown"
        return e["dates"].get(region), e["conf"].get(region, "unknown")

    def search(self, query: str = "", region: str = "eu", limit: int = 50,
               types: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
        """Searchable by set prefix, English/localized name and release year."""
        q = (query or "").strip().lower()
        types = set(types or [])
        out = []
        for i, e in enumerate(self.editions):
            d = e["dates"].get(region)
            if types and e["type"] not in types:
                continue
            hay = " ".join([e["name"], *e.get("names", {}).values(), *e.get("codes", []),
                            *e.get("prefixes", {}).values(), d or ""]).lower()
            if q and not all(tok in hay for tok in q.split()):
                continue
            out.append(self.describe(i, region))
        out.sort(key=lambda x: (x["date"] or "9999", x["label"]))
        return out[:limit] if limit else out

    def describe(self, i: int, region: str) -> Dict[str, Any]:
        e = self.editions[i]
        d = e["dates"].get(region)
        code = (e.get("codes") or [""])[0]
        label = f"{code} – {e['name']}" if code else e["name"]
        return {"id": e["id"], "label": f"{label} – {d[:4] if d else 'date unknown'}", "name": e["name"],
                "code": code, "codes": e.get("codes", []), "date": d,
                "confidence": e["conf"].get(region, "unknown"), "type": e["type"], "names": e.get("names", {})}

    def ordered(self, region: str) -> List[Tuple[str, int]]:
        return sorted((e["dates"][region], i) for i, e in enumerate(self.editions) if e["dates"].get(region))

    def same_day(self, ref: Any, region: str) -> List[Dict[str, Any]]:
        d, _ = self.date(ref, region)
        if not d:
            return []
        return [self.describe(i, region) for i, e in enumerate(self.editions) if e["dates"].get(region) == d]

    # ------------------------------------------------------------------ cards
    def card_release(self, card_id: int, region: str) -> Tuple[Optional[str], str, Optional[int]]:
        """(earliest date, confidence, edition index) — ('', 'not_released', None) without regional printings."""
        r = self.cards.get(int(card_id), {}).get(region)
        if r is None:
            return None, "not_released" if int(card_id) in self.cards else "unknown", None
        return r[0], r[2], r[1]

    def card_printings(self, card_id: int, region: Optional[str] = None) -> List[Dict[str, Any]]:
        out = []
        for idx, locid, pid, suffix in self.printings.get(int(card_id), []):
            loc = self.locales[locid]
            if region and region not in self._region_of_locale.get(loc, ()):
                continue
            e = self.editions[idx]
            out.append({"edition": idx, "locale": loc, "prefix": self.prefixes[pid], "suffix": suffix,
                        "date": e["dates"].get(region) if region else None, "name": e["name"]})
        return out

    def printing_date(self, card_id: int, set_code: str, language: str, region: str) -> Tuple[Optional[str], str]:
        """Release date of a physical printing (strict mode). Ambiguous codes resolve to the latest date."""
        code = (set_code or "").strip().upper()
        base, _, num = code.rpartition("-")
        letters = re.match(r"^[A-Z]*", num).group(0) if num else ""
        prefix = f"{base}-{letters}" if letters else (base or code)
        suffix = num[len(letters):]
        loc = COLLECTION_LANG_LOCALE.get((language or "").upper())
        dates = []
        for idx, locid, pid, suf in self.printings.get(int(card_id), []):
            if self.prefixes[pid] != prefix or (suffix and suf and suf != suffix):
                continue
            ploc = self.locales[locid]
            if loc and ploc != loc and not (ploc in ("en", "na", "eu") and loc == "en"):
                continue
            d = self.editions[idx]["dates"].get(region)
            dates.append(d)
        if not dates:
            return None, "unknown"
        if any(d is None for d in dates):
            known = [d for d in dates if d]
            return (max(known), "ambiguous") if known else (None, "unknown")
        return max(dates), "verified" if len(set(dates)) == 1 else "ambiguous"

    def stats(self) -> Dict[str, Any]:
        out = {"editions": len(self.editions), "cards": len(self.cards)}
        for region in REGIONS:
            dated = {"verified": 0, "inferred": 0, "unknown": 0, "not_released": 0}
            for cid, entry in self.cards.items():
                r = entry.get(region)
                if r is None:
                    dated["not_released"] += 1
                else:
                    dated[r[2] if r[0] else "unknown"] += 1
            out[region] = {"editions_dated": sum(1 for e in self.editions if e["dates"].get(region)),
                           "verified_editions": sum(1 for e in self.editions if e["conf"].get(region) == "verified"),
                           "cards": dated}
        return out


def run(data_dir: str, out_path: Optional[str] = None, force: bool = False, log=lambda *_: None) -> Dict[str, Any]:
    out_path = out_path or default_path()
    fp = fingerprint(data_dir)
    if not force and os.path.isfile(out_path):
        try:
            with gzip.open(out_path, "rt", encoding="utf-8") as fh:
                head = json.load(fh)["meta"]
            if head.get("fingerprint") == fp and head.get("version") == EDITION_VERSION:
                return {"ok": True, "unchanged": True, "fingerprint": fp}
        except (OSError, ValueError, KeyError):
            pass
    data = build(data_dir, log)
    size = write(data, out_path)
    st = EditionIndex(data).stats()
    return {"ok": True, "built": True, "fingerprint": fp, "bytes": size, "seconds": data["meta"]["seconds"],
            "stats": st}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.services.history.editions")
    ap.add_argument("--data-dir", default=os.path.join(os.getcwd(), "data"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    log = (lambda m: print(m, file=sys.stderr, flush=True)) if args.verbose else (lambda *_: None)
    try:
        os.nice(5)
    except OSError:
        pass
    print(json.dumps(run(args.data_dir, args.out, args.force, log)))
    return 0


if __name__ == "__main__":
    sys.exit(main())


def bisect_dates(ordered: List[Tuple[str, int]], date: str) -> int:
    return bisect_right(ordered, (date, 1 << 30))
