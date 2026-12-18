# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Static card facts from the installed duel resources, for the Deck Advisor.

Reads the active resource bundle (BabelCDB databases, CardScripts, strings.conf) and
writes a small JSON file of *factual* card metadata. Lua is never executed and never
copied: scripts are scanned as text for a few declarative fields that the
CardScripts project maintains as metadata:

* ``s.listed_names``   card codes a card refers to (its "mentions" list);
* ``s.listed_series``  archetype setcodes a card refers to;
* ``s.material_setcode`` and literal card codes in Fusion/Synchro/Xyz/Link
  procedure calls (named materials);
* the effect categories a script declares with ``SetCategory`` (``CATEGORY_*``);
* presence of player-level Special Summon locks and Quick Effects.

Static scanning cannot understand arbitrary Lua, so consumers must treat everything
here as *evidence*, not as rules. Output (``--out``)::

    {"format": "openyugi-card-facts/1", "bundle": id, "components": {...},
     "setnames": {"0x32": "Volcanic", ...},
     "cards": {"22411609": {"set": [50], "alias": 0, "names": [...], "series": [50],
                            "mat_codes": [...], "mat_series": [...], "cat": [...],
                            "flags": [...]}, ...}}

CLI::

    python -m duel_service.card_facts --out data/advisor/card_facts.json [--bundle DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from typing import Any, Dict, Iterable, List, Optional, Set

from .resources import ResourceManager, bundle_paths

FORMAT = "openyugi-card-facts/1"
EXTRACTOR_VERSION = 1
MAX_SCRIPT_BYTES = 512 * 1024

_CONST_RE = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(0x[0-9a-fA-F]+|\d+)\s*(?:--.*)?$", re.M)
_LISTED_RE = re.compile(r"^\s*s\.(listed_names|listed_series|material_setcode)\s*=\s*(\{[^}\n]*\}|[A-Za-z0-9_x]+)",
                        re.M)
_PROC_RE = re.compile(r"\b(Fusion\.AddProc[A-Za-z0-9]*|Synchro\.AddProcedure|Xyz\.AddProcedure|"
                      r"Link\.AddProcedure|Ritual\.AddProc[A-Za-z0-9]*)\s*\(([^\n]*)\)")
_SETCAT_RE = re.compile(r"SetCategory\(([^)\n]*)\)")
_CATEGORY_RE = re.compile(r"\bCATEGORY_([A-Z_]+)")
_TOKEN_RE = re.compile(r"\b(?:0x[0-9a-fA-F]+|\d{3,10}|[A-Z][A-Z0-9_]+|id)\b")


def _int(text: str) -> Optional[int]:
    try:
        return int(text, 16) if text.lower().startswith("0x") else int(text)
    except ValueError:
        return None


def load_constants(script_roots: Iterable[str]) -> Dict[str, int]:
    """CARD_/TOKEN_/SET_/ATTRIBUTE_/RACE_/TYPE_ numeric constants from the shared script files."""
    consts: Dict[str, int] = {}
    for root in script_roots:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            if not name.endswith(".lua"):
                continue
            path = os.path.join(root, name)
            if not os.path.isfile(path) or os.path.getsize(path) > 4 * MAX_SCRIPT_BYTES:
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            for key, val in _CONST_RE.findall(text):
                v = _int(val)
                if v is not None and key not in consts:
                    consts[key] = v
    return consts


def load_setnames(strings_path: str) -> Dict[int, str]:
    out: Dict[int, str] = {}
    try:
        with open(strings_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("!setname "):
                    parts = line.rstrip("\n").split(" ", 2)
                    if len(parts) == 3:
                        code = _int(parts[1])
                        name = parts[2].split("\t")[0].strip()
                        if code is not None and name:
                            out[code] = name
    except OSError:
        pass
    return out


def _setcodes(packed: int) -> List[int]:
    out = []
    for i in range(4):
        v = (packed >> (16 * i)) & 0xFFFF
        if v:
            out.append(v)
    return out


def load_cdb_cards(cdb_paths: Iterable[str]) -> Dict[int, Dict[str, Any]]:
    cards: Dict[int, Dict[str, Any]] = {}
    for path in cdb_paths:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            for code, alias, setcode, ctype in con.execute("SELECT id, alias, setcode, type FROM datas"):
                cards[int(code)] = {"alias": int(alias or 0), "set": _setcodes(int(setcode or 0)),
                                    "type": int(ctype or 0)}
        finally:
            con.close()
    return cards


def _resolve(tokens: Iterable[str], own: int, consts: Dict[str, int], prefix: Optional[str] = None) -> List[int]:
    out: List[int] = []
    for tok in tokens:
        if tok == "id":
            val: Optional[int] = own
        elif tok[0].isdigit():
            val = _int(tok)
        elif prefix is None or tok.startswith(prefix):
            val = consts.get(tok)
        else:
            val = None
        if val is not None and val not in out:
            out.append(val)
    return out


def scan_script(text: str, code: int, consts: Dict[str, int]) -> Dict[str, Any]:
    facts: Dict[str, Any] = {}
    for field, value in _LISTED_RE.findall(text):
        toks = _TOKEN_RE.findall(value)
        if field == "listed_names":
            vals = [v for v in _resolve(toks, code, consts) if v != code and v > 1000]
            if vals:
                facts["names"] = sorted(set(facts.get("names", []) + vals))
        else:
            vals = [v for v in _resolve(toks, code, consts, "SET_") if 0 < v <= 0xFFFF]
            key = "series" if field == "listed_series" else "mat_series"
            if vals:
                facts[key] = sorted(set(facts.get(key, []) + vals))
    mat_codes: Set[int] = set()
    mat_series: Set[int] = set(facts.get("mat_series", []))
    procs: Set[str] = set()
    for proc, args in _PROC_RE.findall(text):
        procs.add(proc.split(".")[0].lower())
        toks = _TOKEN_RE.findall(args)
        for tok in toks:
            if tok.startswith("SET_") and tok in consts:
                mat_series.add(consts[tok])
            elif tok.startswith("CARD_") and tok in consts:
                mat_codes.add(consts[tok])
            elif tok.isdigit() and len(tok) >= 5:
                mat_codes.add(int(tok))
    mat_codes.discard(code)
    if mat_codes:
        facts["mat_codes"] = sorted(mat_codes)
    if mat_series:
        facts["mat_series"] = sorted(mat_series)
    if procs:
        facts["procs"] = sorted(procs)
    # only categories an effect declares it performs (SetCategory), not ones it merely checks for
    cats = sorted({c for arg in _SETCAT_RE.findall(text) for c in _CATEGORY_RE.findall(arg)})
    if cats:
        facts["cat"] = cats
    flags = []
    if "EFFECT_TYPE_QUICK_O" in text:
        flags.append("quick")
    if "LOCATION_HAND" in text and "EFFECT_TYPE_QUICK_O" in text and "SetRange(LOCATION_HAND)" in text:
        flags.append("hand_quick")
    if "EFFECT_CANNOT_SPECIAL_SUMMON" in text and "Duel.RegisterEffect" in text:
        flags.append("ss_lock")
    if "addTempLizardCheck" in text or "lizard" in text.lower():
        flags.append("extra_lock")
    if "EFFECT_CANNOT_ACTIVATE" in text and "Duel.RegisterEffect" in text:
        flags.append("activate_lock")
    if flags:
        facts["flags"] = flags
    return facts


def extract(bundle_dir: str) -> Dict[str, Any]:
    paths = bundle_paths(bundle_dir, "official")
    roots = paths["scripts"]
    base_root = roots[0] if roots else os.path.join(bundle_dir, "scripts")
    consts = load_constants([base_root])
    setnames = load_setnames(paths["strings"])
    cdb = load_cdb_cards(paths["cdbs"])
    official = os.path.join(base_root, "official")
    cards: Dict[str, Dict[str, Any]] = {}
    scanned = 0
    for code, row in cdb.items():
        entry: Dict[str, Any] = {}
        if row["set"]:
            entry["set"] = row["set"]
        if row["alias"]:
            entry["alias"] = row["alias"]
        script = os.path.join(official, f"c{code}.lua")
        if os.path.isfile(script) and os.path.getsize(script) <= MAX_SCRIPT_BYTES:
            with open(script, encoding="utf-8", errors="replace") as fh:
                entry.update(scan_script(fh.read(), code, consts))
            scanned += 1
        if entry:
            cards[str(code)] = entry
    manifest: Dict[str, Any] = {}
    try:
        with open(os.path.join(bundle_dir, "manifest.json")) as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        pass
    comps = manifest.get("components") or {}
    return {
        "format": FORMAT,
        "extractor": EXTRACTOR_VERSION,
        "bundle": manifest.get("id") or os.path.basename(bundle_dir.rstrip("/")),
        "components": {k: (comps.get(k) or {}).get("commit") for k in ("scripts", "cdb", "strings")},
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scripts_scanned": scanned,
        "setnames": {f"0x{k:x}": v for k, v in sorted(setnames.items())},
        "cards": cards,
    }


def _write_atomic(path: str, data: Dict[str, Any]) -> None:
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".facts-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m duel_service.card_facts")
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle", help="bundle directory (default: the active bundle)")
    ap.add_argument("--root", help="duel resource root (default: OPENYUGI_DUEL_DIR or data/duel)")
    ap.add_argument("--if-bundle-changed", action="store_true",
                    help="do nothing when --out was already generated from the same bundle and extractor")
    args = ap.parse_args(argv)
    bundle = args.bundle or ResourceManager(args.root).current_bundle()
    if not bundle:
        print(json.dumps({"ok": False, "error": "no duel resource bundle installed"}))
        return 2
    if args.if_bundle_changed and os.path.isfile(args.out):
        try:
            with open(args.out) as fh:
                head = json.load(fh)
            if head.get("bundle") == os.path.basename(bundle.rstrip("/")) and head.get("extractor") == EXTRACTOR_VERSION:
                print(json.dumps({"ok": True, "unchanged": True, "bundle": head.get("bundle")}))
                return 0
        except (OSError, ValueError):
            pass
    t0 = time.time()
    data = extract(bundle)
    _write_atomic(args.out, data)
    print(json.dumps({"ok": True, "bundle": data["bundle"], "cards": len(data["cards"]),
                      "scripts_scanned": data["scripts_scanned"], "seconds": round(time.time() - t0, 2)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
