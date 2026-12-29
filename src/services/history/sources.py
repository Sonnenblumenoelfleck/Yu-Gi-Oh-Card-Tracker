"""Release-date sources for the historical edition index.

* YGOPRODeck ``cardsets.php``: every TCG set name with its set code and TCG release date
  (first English/North American TCG release). One request, cached.
* YGOJSON (https://github.com/iconmaster5326/YGOJSON; code MIT; data derived from Yugipedia,
  YGOPRODeck and YAML Yugi. Its maintainer claims no licence on the generated data and would
  like attribution, iconmaster5326/YGOJSON#12; Konami's rights and those of the sources it is
  built from are not covered by that. Credited in Settings -> About): per-locale product release dates (European languages, North
  America, Japan, ...) and per-locale set-code prefixes. The ~57 MB per-set archive is
  streamed from the zip once and reduced to a small facts file; the archive is deleted.

Downloads happen only in the explicit refresh step (``python -m src.services.history.sources``),
at most once per ``max_age_days``; deck generation never performs network requests.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import zipfile
from typing import Any, Dict, List, Optional

from src.services.multisource.downloader import SourceDownloader, atomic_write_json

CARDSETS_URL = "https://db.ygoprodeck.com/api/v7/cardsets.php"
YGOJSON_URL = "https://github.com/iconmaster5326/YGOJSON/releases/download/v1/individual.zip"
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024


def history_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "sources", "history")


def _validate_cardsets(path: str) -> None:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list) or len(data) < 200 or not all("set_name" in s for s in data[:50]):
        raise ValueError("unexpected cardsets payload")


def _validate_zip(path: str) -> None:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    if sum(1 for n in names if n.startswith("sets/") and n.endswith(".json")) < 500:
        raise ValueError("YGOJSON archive does not contain the expected set files")


def slim_ygojson(zip_path: str) -> Dict[str, Any]:
    """Reduce the YGOJSON per-set archive to release facts (streamed, one file at a time).

    Kept per set: names, product distribution/formats and, per locale, the set-code prefix,
    release date, language and the printed cards (password + number suffix). Card texts,
    images and prices are discarded.
    """
    sets: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        if "meta.json" in names:
            meta = json.loads(zf.read("meta.json"))
        uuid_pw: Dict[str, int] = {}
        for name in names:
            if name.startswith("cards/") and name.endswith(".json"):
                raw = json.loads(zf.read(name))
                pws = [int(p) for p in raw.get("passwords") or [] if str(p).isdigit()]
                if pws and raw.get("id"):
                    uuid_pw[raw["id"]] = min(pws)
                del raw
        for name in names:
            if not (name.startswith("sets/") and name.endswith(".json")):
                continue
            raw = json.loads(zf.read(name))
            locales: Dict[str, Dict[str, Any]] = {}
            for key, loc in (raw.get("locales") or {}).items():
                locales[key] = {"prefix": loc.get("prefix"), "date": loc.get("date"),
                                "language": loc.get("language"), "cards": []}
            dist, formats = set(), set()
            for content in raw.get("contents") or []:
                d = content.get("distrobution") or content.get("distribution")
                if d:
                    dist.add(d)
                formats.update(content.get("formats") or [])
                for card in content.get("cards") or []:
                    pw = uuid_pw.get(card.get("card"))
                    if pw is None:
                        continue
                    for key in content.get("locales") or list(locales):
                        if key in locales:
                            locales[key]["cards"].append([pw, card.get("suffix") or ""])
            for loc in locales.values():
                loc["cards"] = sorted({(p, s) for p, s in loc["cards"]})
            sets.append({"id": raw.get("id"), "name": raw.get("name") or {}, "locales": locales,
                         "distribution": sorted(dist), "formats": sorted(formats), "date": raw.get("date")})
            del raw
    return {"format": "openyugi-ygojson-slim/2", "meta": meta, "sets": sets,
            "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def _age_days(path: str) -> Optional[float]:
    try:
        return (time.time() - os.path.getmtime(path)) / 86400
    except OSError:
        return None


def refresh(data_dir: str, max_age_days: float = 7.0, force: bool = False,
            downloader: Optional[SourceDownloader] = None) -> Dict[str, Any]:
    out_dir = history_dir(data_dir)
    os.makedirs(out_dir, exist_ok=True)
    dl = downloader or SourceDownloader(max_bytes=MAX_ARCHIVE_BYTES)
    res: Dict[str, Any] = {"ok": True}
    cardsets = os.path.join(out_dir, "ygoprodeck_cardsets.json")
    age = _age_days(cardsets)
    if force or age is None or age > 1.0:
        try:
            r = dl.fetch(CARDSETS_URL, cardsets, validator=_validate_cardsets)
            res["cardsets"] = {"changed": r.changed, "cached": r.used_cached, "error": r.error}
        except Exception as exc:  # network failure without a previous copy
            res["cardsets"] = {"error": str(exc)}
            res["ok"] = os.path.isfile(cardsets)
    else:
        res["cardsets"] = {"skipped": f"age {age:.1f} d"}
    slim = os.path.join(out_dir, "ygojson_sets.json")
    age = _age_days(slim)
    if force or age is None or age > max_age_days:
        fd, tmp = tempfile.mkstemp(prefix=".ygojson-", suffix=".zip", dir=out_dir)
        os.close(fd)
        os.unlink(tmp)
        try:
            dl.fetch(YGOJSON_URL, tmp, validator=_validate_zip, conditional=False)
            data = slim_ygojson(tmp)
            atomic_write_json(slim, data)
            res["ygojson"] = {"sets": len(data["sets"]), "source_meta": data["meta"]}
        except Exception as exc:
            res["ygojson"] = {"error": str(exc), "kept_previous": os.path.isfile(slim)}
        finally:
            for p in (tmp, tmp + ".meta.json"):
                if os.path.exists(p):
                    os.unlink(p)
    else:
        res["ygojson"] = {"skipped": f"age {age:.1f} d"}
    return res


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.services.history.sources")
    ap.add_argument("--data-dir", default=os.path.join(os.getcwd(), "data"))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--max-age-days", type=float, default=7.0)
    args = ap.parse_args(argv)
    print(json.dumps(refresh(args.data_dir, args.max_age_days, args.force)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
