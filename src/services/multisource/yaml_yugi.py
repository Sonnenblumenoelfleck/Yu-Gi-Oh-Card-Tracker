"""YAML Yugi bulk data source.

Source: https://dawnbrandbots.github.io/yaml-yugi/cards.json
Project: https://github.com/DawnbrandBots/yaml-yugi

Licensing: OpenYuGi uses only YAML Yugi's aggregated data, which is not part
of its AGPL-3.0 pipeline code and which its maintainer allows downstream clients
to use (DawnbrandBots/yaml-yugi#436, #450); none of the pipeline code is used.
The card texts are (c) Studio Dice/SHUEISHA, TV TOKYO, KONAMI. OpenYuGi never
redistributes the data: it is downloaded at runtime into the local, git-ignored
``data/`` directory of each installation. Credited in Settings -> About.

The full bulk file is ~110 MB and contains many languages OpenYuGi does not
use. After a successful download it is reduced to a compact, validated
representation (``YamlYugiCard``) that only keeps the fields needed for the
localized database merge.
"""

from __future__ import annotations

import json
import os
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    import orjson
except ImportError:  # pragma: no cover - optional speedup
    orjson = None  # type: ignore

logger = logging.getLogger(__name__)

YAML_YUGI_CARDS_URL = "https://dawnbrandbots.github.io/yaml-yugi/cards.json"

# Languages OpenYuGi can build card databases for. Keys are OpenYuGi language
# codes, values the YAML Yugi language keys.
SUPPORTED_LANGUAGES = {"en": "en", "de": "de", "fr": "fr", "it": "it", "pt": "pt"}

# Region codes that are valid for genuine printings of a database language.
# English additionally accepts codes without a language region ("SDY-006",
# "IOC-SE4") and the Asian/Australian English letters, as long as the region
# is not one of another language (see ``region_allowed``).
LANGUAGE_REGION_CODES = {
    "en": {"EN", "E", "AE", "A", ""},
    "de": {"DE", "G"},
    "fr": {"FR", "F", "C"},  # C = legacy French-Canadian prints (LDD-C014)
    "it": {"IT", "I"},
    "pt": {"PT", "P"},
    "es": {"SP", "S"},
}
FOREIGN_REGION_CODES = {"DE", "G", "FR", "F", "IT", "I", "PT", "P", "SP", "S", "JP", "J", "JA", "KR", "K", "TC", "SC", "CN"}


def region_allowed(language: str, region: str) -> bool:
    language = language.lower()
    allowed = LANGUAGE_REGION_CODES.get(language, set())
    if region in allowed:
        return True
    if language == "en":
        return region not in FOREIGN_REGION_CODES
    return False

# Minimum plausible number of cards in a valid bulk file. Protects against
# truncated or otherwise corrupt downloads replacing last-known-good data.
MIN_VALID_CARDS = 10000

_SET_CODE_RE = re.compile(r"^([A-Z0-9!]{2,8})-([A-Z]{0,2})([A-Z0-9]{0,2}\d{1,4}[A-Z]?)$")

LINK_ARROW_MAP = {
    "↖": "Top-Left",
    "⬆": "Top",
    "↗": "Top-Right",
    "⬅": "Left",
    "➡": "Right",
    "↙": "Bottom-Left",
    "⬇": "Bottom",
    "↘": "Bottom-Right",
}

# Rarity spellings seen in the sources mapped onto the canonical names used by
# YGOPRODeck / OpenYuGi (src/core/constants.py).
_RARITY_ALIASES = {
    "ur": "Ultra Rare",
    "str": "Starlight Rare",
    "scr": "Secret Rare",
    "sr": "Super Rare",
    "r": "Rare",
    "c": "Common",
    "cr": "Collector's Rare",
    "qcscr": "Quarter Century Secret Rare",
    "platinum secret rare": "Platinum Secret Rare",  # also fixes "PLatinum Secret Rare"
    "starfoil": "Starfoil Rare",
    "extra secret": "Extra Secret Rare",
}


def canonical_rarity(rarity: Optional[str]) -> Optional[str]:
    """Return the canonical display name of a rarity, or ``None`` if empty."""
    if rarity is None:
        return None
    text = re.sub(r"\s+", " ", str(rarity)).strip()
    if not text:
        return None
    alias = _RARITY_ALIASES.get(text.lower())
    return alias or text


def rarity_key(rarity: Optional[str]) -> str:
    """Case/spacing-insensitive comparison key for rarities."""
    canon = canonical_rarity(rarity)
    return canon.lower() if canon else ""


def parse_set_code(code: str) -> Optional[Tuple[str, str, str]]:
    """Split a confirmed set code into (prefix, region, number).

    Returns ``None`` for preliminary or malformed codes such as
    ``"MZMC-DE0??"``.
    """
    if not code or "?" in code:
        return None
    match = _SET_CODE_RE.match(code.strip().upper())
    if not match:
        return None
    return match.group(1), match.group(2), match.group(3)


def printing_key(set_code: str) -> Optional[str]:
    """Language-independent identity of a set position: ``PREFIX|NUMBER``.

    ``LD10-DE019`` and ``LD10-EN019`` both yield ``LD10|019``. Legacy region
    letters (``LOB-G020``) are handled the same way (``LOB|020``).
    """
    parsed = parse_set_code(set_code)
    if not parsed:
        return None
    prefix, _region, number = parsed
    return f"{prefix}|{number}"


@dataclass
class YamlYugiPrinting:
    set_code: str
    set_name: str
    rarities: List[str]


@dataclass
class YamlYugiCard:
    konami_id: Optional[int]
    password: Optional[int]
    fake_password: Optional[int]
    yugipedia_page_id: Optional[int]
    names: Dict[str, str]
    texts: Dict[str, str]
    pendulum_effects: Dict[str, str]
    unofficial: Dict[str, Dict[str, bool]]
    sets: Dict[str, List[YamlYugiPrinting]]
    card_type: Optional[str] = None
    monster_type_line: Optional[str] = None
    attribute: Optional[str] = None
    level: Optional[int] = None
    rank: Optional[int] = None
    atk: Optional[int] = None
    def_: Optional[int] = None
    link_arrows: List[str] = field(default_factory=list)
    pendulum_scale: Optional[int] = None
    spell_trap_property: Optional[str] = None
    series: List[str] = field(default_factory=list)

    @property
    def source_id(self) -> str:
        if self.password is not None:
            return f"password:{self.password:08d}"
        if self.konami_id is not None:
            return f"konami:{self.konami_id}"
        if self.fake_password is not None:
            return f"fake:{self.fake_password}"
        return f"yugipedia:{self.yugipedia_page_id}"

    def is_unofficial(self, lang: str, what: str) -> bool:
        return bool((self.unofficial.get(what) or {}).get(lang))


def _as_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    return None


def _to_compact(raw: Dict[str, Any], languages: Iterable[str]) -> Optional[YamlYugiCard]:
    names_raw = raw.get("name") or {}
    texts_raw = raw.get("text") or {}
    pend_raw = raw.get("pendulum_effect") or {}
    sets_raw = raw.get("sets") or {}
    unofficial_raw = raw.get("is_translation_unofficial") or {}
    if not isinstance(names_raw, dict) or not isinstance(sets_raw, dict):
        return None

    names = {lang: names_raw[lang] for lang in languages if isinstance(names_raw.get(lang), str) and names_raw[lang].strip()}
    texts = {lang: texts_raw[lang] for lang in languages if isinstance(texts_raw, dict) and isinstance(texts_raw.get(lang), str)}
    pend = {lang: pend_raw[lang] for lang in languages if isinstance(pend_raw, dict) and isinstance(pend_raw.get(lang), str)}
    unofficial = {}
    if isinstance(unofficial_raw, dict):
        for what in ("name", "text"):
            flags = unofficial_raw.get(what)
            if isinstance(flags, dict):
                unofficial[what] = {lang: bool(v) for lang, v in flags.items() if lang in languages}

    sets: Dict[str, List[YamlYugiPrinting]] = {}
    for lang in languages:
        entries = sets_raw.get(lang)
        if not isinstance(entries, list):
            continue
        printings = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            code = str(entry.get("set_number") or "").strip()
            set_name = str(entry.get("set_name") or "").strip()
            rarities = entry.get("rarities") or []
            if not isinstance(rarities, list):
                rarities = []
            printings.append(YamlYugiPrinting(code, set_name, [str(r) for r in rarities if r]))
        if printings:
            sets[lang] = printings

    arrows = raw.get("link_arrows") or []
    return YamlYugiCard(
        konami_id=_as_int(raw.get("konami_id")),
        password=_as_int(raw.get("password")),
        fake_password=_as_int(raw.get("fake_password")),
        yugipedia_page_id=_as_int(raw.get("yugipedia_page_id")),
        names=names,
        texts=texts,
        pendulum_effects=pend,
        unofficial=unofficial,
        sets=sets,
        card_type=raw.get("card_type"),
        monster_type_line=raw.get("monster_type_line"),
        attribute=raw.get("attribute"),
        level=_as_int(raw.get("level")),
        rank=_as_int(raw.get("rank")),
        atk=_as_int(raw.get("atk")),
        def_=_as_int(raw.get("def")),
        link_arrows=[a for a in arrows if isinstance(a, str)],
        pendulum_scale=_as_int(raw.get("pendulum_scale")),
        spell_trap_property=raw.get("property"),
        series=[s for s in (raw.get("series") or []) if isinstance(s, str)],
    )


def _load_raw(path: str) -> Any:
    with open(path, "rb") as f:
        raw = f.read()
    if orjson is not None:
        return orjson.loads(raw)
    return json.loads(raw.decode("utf-8"))


def validate_cards_file(path: str, min_cards: int = MIN_VALID_CARDS) -> None:
    """Schema validation used before a download replaces the cached copy."""
    data = _load_raw(path)
    validate_cards_payload(data, min_cards=min_cards)


def validate_cards_payload(data: Any, min_cards: int = MIN_VALID_CARDS) -> None:
    if not isinstance(data, list):
        raise ValueError("YAML Yugi cards.json must be a JSON list")
    if len(data) < min_cards:
        raise ValueError(f"YAML Yugi cards.json contains only {len(data)} cards (expected >= {min_cards})")
    sample = [c for c in data[:: max(1, len(data) // 200)] if isinstance(c, dict)]
    if not sample:
        raise ValueError("YAML Yugi cards.json contains no card objects")
    required = ("name", "sets", "card_type")
    for key in required:
        missing = sum(1 for c in sample if key not in c)
        if missing > len(sample) * 0.05:
            raise ValueError(f"YAML Yugi schema changed: '{key}' missing in {missing}/{len(sample)} sampled cards")
    with_ids = sum(1 for c in sample if c.get("password") is not None or c.get("konami_id") is not None)
    if with_ids < len(sample) * 0.9:
        raise ValueError("YAML Yugi schema changed: most cards have neither password nor konami_id")


def load_cards(path: str, languages: Optional[Iterable[str]] = None, min_cards: int = MIN_VALID_CARDS) -> List[YamlYugiCard]:
    """Load, validate and compact a YAML Yugi ``cards.json`` file."""
    langs = list(languages or SUPPORTED_LANGUAGES.values())
    data = _load_raw(path)
    validate_cards_payload(data, min_cards=min_cards)
    return load_cards_from_payload(data, langs)


def load_cards_from_payload(data: List[Dict[str, Any]], languages: Optional[Iterable[str]] = None) -> List[YamlYugiCard]:
    langs = list(languages or SUPPORTED_LANGUAGES.values())
    cards: List[YamlYugiCard] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        card = _to_compact(raw, langs)
        if card is not None:
            cards.append(card)
    return cards


# --------------------------------------------------------------------------
# Compact cache
#
# Parsing the 110 MB bulk file needs several hundred MB of RAM and CPython
# rarely returns that memory to the OS. The long-running server therefore
# never parses the raw file itself: a short-lived child process reduces it to
# the fields and languages OpenYuGi uses, and the server loads that compact
# file (a few MB of JSON) instead.

COMPACT_VERSION = 1


def _card_to_dict(card: YamlYugiCard) -> Dict[str, Any]:
    data = dict(card.__dict__)
    data["sets"] = {
        lang: [[p.set_code, p.set_name, p.rarities] for p in printings] for lang, printings in card.sets.items()
    }
    return data


def _card_from_dict(data: Dict[str, Any]) -> YamlYugiCard:
    data = dict(data)
    data["sets"] = {
        lang: [YamlYugiPrinting(code, name, list(rarities or [])) for code, name, rarities in printings]
        for lang, printings in (data.get("sets") or {}).items()
    }
    return YamlYugiCard(**data)


def write_compact(raw_path: str, compact_path: str, source_sha256: Optional[str] = None) -> int:
    """Validate ``raw_path`` and write the compact cache. Returns the card count."""
    from src.services.multisource.downloader import atomic_write_bytes

    cards = load_cards(raw_path)
    payload = {
        "version": COMPACT_VERSION,
        "source_sha256": source_sha256,
        "languages": list(SUPPORTED_LANGUAGES.values()),
        "cards": [_card_to_dict(c) for c in cards],
    }
    if orjson is not None:
        blob = orjson.dumps(payload)
    else:
        blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    atomic_write_bytes(compact_path, blob)
    return len(cards)


def read_compact(compact_path: str) -> Tuple[List[YamlYugiCard], Optional[str]]:
    data = _load_raw(compact_path)
    if not isinstance(data, dict) or data.get("version") != COMPACT_VERSION:
        raise ValueError("Unsupported YAML Yugi compact cache version")
    cards = [_card_from_dict(c) for c in data.get("cards") or []]
    if len(cards) < MIN_VALID_CARDS:
        raise ValueError(f"YAML Yugi compact cache contains only {len(cards)} cards")
    return cards, data.get("source_sha256")


def build_compact_in_subprocess(raw_path: str, compact_path: str, source_sha256: Optional[str], timeout: float = 600) -> bool:
    """Run :func:`write_compact` in a child interpreter. Returns False if that is not possible."""
    import subprocess
    import sys

    if getattr(sys, "frozen", False):  # PyInstaller build: no separate interpreter available
        return False
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    # The child runs in the program folder: paths relative to the data folder would point elsewhere.
    raw_path, compact_path = os.path.abspath(raw_path), os.path.abspath(compact_path)
    cmd = [sys.executable, "-m", "src.services.multisource.yaml_yugi", raw_path, compact_path, source_sha256 or ""]
    try:
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("YAML Yugi compaction subprocess failed to run: %s", exc)
        return False
    if proc.returncode != 0:
        raise ValueError(f"YAML Yugi compaction failed: {proc.stderr.strip()[-500:]}")
    return True


def validate_cards_file_isolated(path: str) -> None:
    """Validate a downloaded bulk file in a child interpreter (keeps server RSS low)."""
    import subprocess
    import sys

    if getattr(sys, "frozen", False):
        validate_cards_file(path)
        return
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    cmd = [sys.executable, "-m", "src.services.multisource.yaml_yugi", "--validate", os.path.abspath(path)]
    try:
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        validate_cards_file(path)
        return
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "validation failed")


if __name__ == "__main__":  # pragma: no cover - exercised through the subprocess helpers
    import sys

    if sys.argv[1] == "--validate":
        validate_cards_file(sys.argv[2])
        print("ok")
    else:
        count = write_compact(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None)
        print(count)
