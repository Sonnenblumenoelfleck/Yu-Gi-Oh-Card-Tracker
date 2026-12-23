"""Builds the Deck Advisor index (run in a separate process).

    python -m src.services.advisor.builder [--data-dir data] [--out-dir data/advisor]
                                           [--facts data/advisor/card_facts.json] [--if-changed] [--force]

Inputs:

* ``data/db/card_db.json`` (English card text and stats, the OpenYuGi card database);
* optionally ``card_facts.json`` written by ``python -m duel_service.card_facts`` from the
  installed duel resources (archetype setcodes, CardScripts mention lists).

The index fingerprint covers only fields that affect relationships (names, text, types,
stats, archetypes, alternate passwords) plus the facts' bundle id and the parser
version, so price or printing updates that rewrite ``card_db.json`` do not trigger a
rebuild. ``--if-changed`` exits early when the fingerprint is unchanged.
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
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import vocab as V
from .index import INDEX_FORMAT, INDEX_VERSION, SRC_SCRIPT, SRC_TEXT, AdvisorIndex, default_dir, index_path
from .text_parser import CardAnalysis, Pred, kind_for_card, make_parser

RELEVANT_FIELDS = ("id", "name", "desc", "type", "frameType", "race", "attribute", "level", "linkval", "scale",
                   "atk", "def", "archetype", "typeline", "alt_ids")
EXCLUDED_TYPES = ("Skill Card", "Token")


def state_path(out_dir: str) -> str:
    return os.path.join(out_dir, "state.json")


def read_state(out_dir: Optional[str] = None) -> Dict[str, Any]:
    try:
        with open(state_path(out_dir or default_dir())) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _atomic_write(path: str, payload: bytes) -> None:
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=os.path.basename(path))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _write_state(out_dir: str, st: Dict[str, Any]) -> None:
    _atomic_write(state_path(out_dir), json.dumps(st, indent=1, sort_keys=True).encode())


def source_stat(path: str) -> Optional[List[int]]:
    try:
        st = os.stat(path)
        return [int(st.st_mtime), int(st.st_size)]
    except OSError:
        return None


def fingerprint(cards: List[Dict[str, Any]], facts: Optional[Dict[str, Any]]) -> str:
    h = hashlib.sha256()
    h.update(f"{INDEX_FORMAT}/{INDEX_VERSION}".encode())
    for c in sorted(cards, key=lambda c: int(c.get("id") or 0)):
        h.update(json.dumps([c.get(k) for k in RELEVANT_FIELDS], sort_keys=True, ensure_ascii=False).encode())
    if facts:
        h.update(f"facts:{facts.get('bundle')}:{facts.get('extractor')}".encode())
    return h.hexdigest()


def _reprints(card: Dict[str, Any]) -> int:
    codes = set()
    for s in card.get("card_sets") or []:
        code = (s.get("set_code") or "").split("-")[0]
        if code:
            codes.add(code)
    return len(codes)


def _int(v: Any, default: int = -1) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def build(cards: List[Dict[str, Any]], facts: Optional[Dict[str, Any]] = None,
          log=lambda *_: None) -> Dict[str, Any]:
    t0 = time.time()
    cards = [c for c in cards if c.get("id") and c.get("name") and c.get("type") not in EXCLUDED_TYPES]
    cards.sort(key=lambda c: int(c["id"]))
    n = len(cards)
    name_to_id: Dict[str, int] = {}
    for c in cards:
        name_to_id.setdefault(c["name"], int(c["id"]))
    # ---------------------------------------------------------------- archetypes
    setnames: Dict[int, str] = {}
    fcards: Dict[str, Dict[str, Any]] = {}
    if facts:
        setnames = {int(k, 16): v for k, v in (facts.get("setnames") or {}).items()}
        fcards = facts.get("cards") or {}
    name_codes: Dict[str, List[int]] = {}
    for code, nm in setnames.items():
        for alt in nm.split("|"):          # "Polymerization|Fusion": alternative names of one archetype
            if alt.strip():
                name_codes.setdefault(alt.strip(), []).append(code)
    setnames = {code: nm.split("|")[-1].strip() for code, nm in setnames.items()}
    arch_names = sorted(set(name_codes) | {c["archetype"] for c in cards if c.get("archetype")})
    parser = make_parser(name_to_id, arch_names)

    def card_setcodes(c: Dict[str, Any]) -> Optional[List[int]]:
        for cid in [c["id"]] + list(c.get("alt_ids") or []):
            f = fcards.get(str(cid))
            if f is not None:
                return list(f.get("set") or [])
        return None

    members: Dict[str, List[int]] = {a: [] for a in arch_names}
    word_re: Dict[str, re.Pattern] = {}
    for i, c in enumerate(cards):
        sets = card_setcodes(c)
        if sets is not None and fcards:
            for nm, codes in name_codes.items():
                if any(V.setcode_matches(s, w) for s in sets for w in codes):
                    members[nm].append(i)
            # YGOPRODeck archetype labels the engine does not know as a setname (e.g. "Yo-kai Girl")
            a = c.get("archetype")
            if a and a not in name_codes:
                members[a].append(i)
        else:
            a = c.get("archetype")
            if a:
                members.setdefault(a, []).append(i)
            for nm in arch_names:
                if nm == a or len(nm) < 3:
                    continue
                pat = word_re.get(nm)
                if pat is None:
                    pat = word_re[nm] = re.compile(r"(?<![\w-])" + re.escape(nm) + r"(?![\w])")
                if nm in c["name"] and pat.search(c["name"]):
                    members[nm].append(i)
    log(f"archetypes: {time.time() - t0:.1f}s")
    # ---------------------------------------------------------------- parse
    preds: Dict[Pred, int] = {}

    def pid(p: Pred) -> int:
        if p not in preds:
            preds[p] = len(preds)
        return preds[p]

    col: Dict[str, List[Any]] = {k: [] for k in ("id", "name", "kind", "attr", "race", "level", "link", "atk",
                                               "def", "flags", "reprints")}
    acts: Dict[str, List[int]] = {k: [] for k in ("card", "code", "part", "pred", "loc", "opp")}
    mats: Dict[str, List[int]] = {k: [] for k in ("card", "pred", "min", "max")}
    restr: Dict[str, List[int]] = {k: [] for k in ("card", "scope", "pred", "temporal")}
    mentions: Dict[str, List[Tuple[int, int]]] = {}
    series_refs: Dict[str, List[int]] = {}
    arch_refs: Dict[str, List[int]] = {}
    arch_idx = {a: i for i, a in enumerate(arch_names)}
    alt_ids: Dict[str, int] = {}
    for i, c in enumerate(cards):
        kind = kind_for_card(c.get("type", ""), c.get("frameType", ""), c.get("race") or "", c.get("typeline"))
        a: CardAnalysis = parser.analyse(int(c["id"]), c["name"], c.get("desc") or "", kind)
        f = None
        for cid in [c["id"]] + list(c.get("alt_ids") or []):
            f = fcards.get(str(cid))
            if f:
                break
        flags = a.flags
        if f:
            fl = set(f.get("flags") or [])
            if "quick" in fl:
                flags |= V.F_QUICK | V.F_TRAP_SPEED
        lvl = _int(c.get("level"), 0)
        col["id"].append(int(c["id"]))
        col["name"].append(c["name"])
        col["kind"].append(kind)
        col["attr"].append(V.ATTRIBUTES.get(c.get("attribute") or "", 0))
        col["race"].append(V.RACES.get(c.get("race") or "", 0) if kind & V.MONSTER else 0)
        col["level"].append(max(0, min(13, lvl)))
        col["link"].append(_int(c.get("linkval"), 0) if kind & V.LINK else 0)
        col["atk"].append(_int(c.get("atk")))
        col["def"].append(_int(c.get("def")) if not kind & V.LINK else -1)
        col["flags"].append(flags)
        col["reprints"].append(min(65535, _reprints(c)))
        for alt in c.get("alt_ids") or []:
            alt_ids[str(alt)] = int(c["id"])
        for act in a.actions:
            acts["card"].append(i)
            acts["code"].append(act.code)
            acts["part"].append(act.part)
            acts["pred"].append(pid(act.pred))
            acts["loc"].append(act.loc)
            acts["opp"].append(1 if act.opp else 0)
        for m in a.materials:
            mats["card"].append(i)
            mats["pred"].append(pid(m.pred))
            mats["min"].append(m.min)
            mats["max"].append(m.max)
        for r in a.restrictions:
            restr["card"].append(i)
            restr["scope"].append(r.scope)
            restr["pred"].append(pid(r.pred))
            restr["temporal"].append(r.temporal)
        ment: Dict[int, int] = {cid: SRC_TEXT for cid in a.mentions}
        if f:
            for cid in f.get("names") or []:
                if cid != int(c["id"]) and cid not in (c.get("alt_ids") or []):
                    ment[cid] = ment.get(cid, 0) | SRC_SCRIPT
            for cid in f.get("mat_codes") or []:
                if cid != int(c["id"]):
                    ment[cid] = ment.get(cid, 0) | SRC_SCRIPT
            ser = sorted({arch_idx[nm] for s in (f.get("series") or []) + (f.get("mat_series") or [])
                          for nm, codes in name_codes.items() if s in codes and nm in arch_idx})
            if ser:
                series_refs[str(i)] = ser
        if ment:
            mentions[str(i)] = sorted(ment.items())
        ar = sorted({arch_idx[x] for x in a.arch_refs if x in arch_idx})
        if ar:
            arch_refs[str(i)] = ar
    log(f"parsed {n} cards: {time.time() - t0:.1f}s")
    # resolve mention ids of alternate passwords to base ids
    known = {int(c["id"]) for c in cards}
    for k, lst in mentions.items():
        fixed: Dict[int, int] = {}
        for cid, src in lst:
            base = cid if cid in known else alt_ids.get(str(cid))
            if base is not None and base != col["id"][int(k)]:
                fixed[base] = fixed.get(base, 0) | src
        mentions[k] = sorted(fixed.items())
    mentions = {k: v for k, v in mentions.items() if v}
    pred_list = [None] * len(preds)
    for p, i in preds.items():
        pred_list[i] = p
    data = {
        "meta": {"format": INDEX_FORMAT, "version": INDEX_VERSION},
        "cards": col,
        "alt_ids": alt_ids,
        "arch": {"names": arch_names, "members": [members.get(a, []) for a in arch_names]},
        "preds": {"list": pred_list, "count": [0] * len(pred_list)},
        "actions": acts, "materials": mats, "restrictions": restr,
        "mentions": mentions, "series_refs": series_refs, "arch_refs": arch_refs,
    }
    # global match counts (specificity)
    idx = AdvisorIndex(json.loads(json.dumps(data)))
    counts = []
    for p in idx.preds:
        counts.append(1 if p[0] == "self" else int(idx._mask(p, None).sum()))
    data["preds"]["count"] = counts
    log(f"predicate counts: {time.time() - t0:.1f}s")
    return data


def run(data_dir: str, out_dir: str, facts_path: Optional[str], if_changed: bool, force: bool,
        log=lambda *_: None) -> Dict[str, Any]:
    t0 = time.time()
    db_path = os.path.join(data_dir, "db", "card_db.json")
    st = read_state(out_dir)
    stat = source_stat(db_path)
    facts = None
    facts_id = None
    if facts_path and os.path.isfile(facts_path):
        with open(facts_path) as fh:
            facts = json.load(fh)
        facts_id = f"{facts.get('bundle')}:{facts.get('extractor')}"
    if if_changed and not force and st.get("source_stat") == stat and st.get("facts") == facts_id and \
            st.get("version") == INDEX_VERSION and os.path.isfile(index_path(out_dir)):
        return {"ok": True, "unchanged": True, "reason": "source files unchanged"}
    with open(db_path, encoding="utf-8") as fh:
        cards = json.load(fh)
    fp = fingerprint(cards, facts)
    if if_changed and not force and st.get("fingerprint") == fp and st.get("version") == INDEX_VERSION and \
            os.path.isfile(index_path(out_dir)):
        st.update({"source_stat": stat, "facts": facts_id, "checked": time.strftime("%Y-%m-%dT%H:%M:%S")})
        _write_state(out_dir, st)
        return {"ok": True, "unchanged": True, "reason": "relevant card data unchanged (e.g. price-only update)"}
    data = build(cards, facts, log)
    del cards
    built = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["meta"].update({"fingerprint": fp, "built": built, "facts_bundle": facts and facts.get("bundle"),
                         "facts_components": facts and facts.get("components"),
                         "cards": len(data["cards"]["id"]), "seconds": round(time.time() - t0, 2)})
    payload = gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode(), 6)
    _atomic_write(index_path(out_dir), payload)
    st = {"version": INDEX_VERSION, "fingerprint": fp, "source_stat": stat, "facts": facts_id, "built": built,
          "checked": built, "cards": data["meta"]["cards"], "seconds": data["meta"]["seconds"],
          "bytes": len(payload), "facts_bundle": data["meta"]["facts_bundle"]}
    _write_state(out_dir, st)
    return {"ok": True, "built": True, **st}


def main(argv: Optional[Iterable[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.services.advisor.builder")
    ap.add_argument("--data-dir", default=os.path.join(os.getcwd(), "data"))
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--facts", default=None, help="card facts JSON (default: <out-dir>/card_facts.json if present)")
    ap.add_argument("--if-changed", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(list(argv) if argv is not None else None)
    out_dir = args.out_dir or default_dir()
    facts = args.facts or os.path.join(out_dir, "card_facts.json")
    try:
        os.nice(5)
    except OSError:
        pass
    log = (lambda m: print(m, file=sys.stderr, flush=True)) if args.verbose else (lambda *_: None)
    try:
        res = run(args.data_dir, out_dir, facts, args.if_changed, args.force, log)
    except FileNotFoundError as exc:
        res = {"ok": False, "error": f"missing input: {exc.filename}"}
    print(json.dumps(res))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
