"""Multi-source card database supplementation (YGOPRODeck + YAML Yugi).

``CardDatabaseUpdater`` is installed as the post-merge hook of
:class:`~src.services.ygo_api.YugiohService`. Every time a language database
is refreshed from YGOPRODeck – from the settings page, the database editor,
the background scheduler, or the very first start – the genuine localized
printings and missing localized cards from YAML Yugi are merged in before the
new database file replaces the old one. A normal database update therefore
can never silently drop the supplemented data.

If YAML Yugi is unreachable the last-known-good cached copy is used. If no
copy exists at all, the YGOPRODeck update still proceeds; supplemented
entries already present in the local database are preserved by the regular
merge (local printings and cards unknown to the API are always kept).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional

from src.core.models import ApiCard
from src.services.multisource.downloader import DownloadError, SourceDownloader, atomic_write_json
from src.services.multisource.localized_merge import LocalizedDatabaseMerger, MergeReport
from src.services.multisource.state import SOURCE_YAML_YUGI, SOURCE_YGOPRODECK, SourceStateStore
from src.services.multisource.yaml_yugi import (
    SUPPORTED_LANGUAGES,
    YAML_YUGI_CARDS_URL,
    YamlYugiCard,
    build_compact_in_subprocess,
    read_compact,
    validate_cards_file_isolated,
    write_compact,
)

logger = logging.getLogger(__name__)

# Minimum share of English cards that must carry a Konami ID for the English
# database to be usable as identity reference for the other languages.
MIN_KONAMI_COVERAGE = 0.5


class CardDatabaseUpdater:
    def __init__(
        self,
        ygo_service,
        state: SourceStateStore,
        data_dir: str = "data",
        downloader: Optional[SourceDownloader] = None,
        config_getter=None,
    ):
        self.ygo_service = ygo_service
        self.state = state
        self.data_dir = data_dir
        self.downloader = downloader or SourceDownloader()
        self._config_getter = config_getter or (lambda key, default=None: default)
        self._yy_lock = threading.Lock()
        self._yy_cache: Optional[List[YamlYugiCard]] = None
        self._yy_cache_sha: Optional[str] = None
        self._yy_checked_at = 0.0
        self.last_reports: Dict[str, Dict[str, Any]] = self._load_reports()

    # ------------------------------------------------------------------ paths
    @property
    def yy_path(self) -> str:
        return os.path.join(self.data_dir, "sources", "yaml_yugi", "cards.json")

    @property
    def reports_path(self) -> str:
        return os.path.join(self.data_dir, "sources", "merge_reports.json")

    def _load_reports(self) -> Dict[str, Dict[str, Any]]:
        try:
            with open(self.reports_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def reload_reports(self) -> None:
        self.last_reports = self._load_reports()

    def _save_reports(self) -> None:
        try:
            atomic_write_json(self.reports_path, self.last_reports, indent=2)
        except OSError as exc:
            logger.error("Failed to persist merge reports: %s", exc)

    # ------------------------------------------------------------ YAML Yugi
    def yaml_yugi_enabled(self) -> bool:
        return bool(self._config_getter("source_yaml_yugi_enabled", True))

    def refresh_yaml_yugi(self, force: bool = False, max_age_seconds: float = 600) -> Optional[List[YamlYugiCard]]:
        """Return validated YAML Yugi cards, downloading a new copy if needed.

        A conditional request is made at most once per ``max_age_seconds`` so
        an "Update All Languages" run downloads (or revalidates) the file once.
        """
        with self._yy_lock:
            fresh = (time.monotonic() - self._yy_checked_at) < max_age_seconds
            if self._yy_cache is not None and fresh and not force:
                return self._yy_cache

            started = time.monotonic()
            self.state.mark_attempt(SOURCE_YAML_YUGI)
            warnings: List[str] = []
            try:
                result = self.downloader.fetch(YAML_YUGI_CARDS_URL, self.yy_path, validator=validate_cards_file_isolated)
            except DownloadError as exc:
                self.state.mark_result(SOURCE_YAML_YUGI, False, errors=[str(exc)], duration=time.monotonic() - started)
                logger.error("YAML Yugi unavailable and no cached copy exists: %s", exc)
                self._yy_checked_at = time.monotonic()
                return None
            if result.used_cached:
                warnings.append(f"Download failed, using last-known-good copy: {result.error}")

            sha = result.meta.sha256
            if self._yy_cache is None or sha != self._yy_cache_sha:
                try:
                    cards = self._load_compact(sha)
                except Exception as exc:  # corrupt cache file
                    self.state.mark_result(SOURCE_YAML_YUGI, False, errors=[f"Cached file unusable: {exc}"])
                    return None
                self._yy_cache = cards
                self._yy_cache_sha = sha
            self._yy_checked_at = time.monotonic()
            self.state.mark_result(
                SOURCE_YAML_YUGI,
                not result.used_cached,
                changed=result.changed,
                warnings=warnings,
                errors=[result.error] if result.used_cached and result.error else [],
                stats={
                    "source_cards": len(self._yy_cache or []),
                    "file_size": result.meta.size,
                    "downloaded_at": result.meta.downloaded_at,
                    "not_modified": result.not_modified,
                },
                duration=time.monotonic() - started,
                merge_stats=True,
            )
            return self._yy_cache

    @property
    def yy_compact_path(self) -> str:
        return os.path.join(self.data_dir, "sources", "yaml_yugi", "cards.compact.json")

    def _load_compact(self, sha: Optional[str]) -> List[YamlYugiCard]:
        """Load the compact cache, (re)building it from the raw file when outdated."""
        if os.path.exists(self.yy_compact_path):
            try:
                cards, cached_sha = read_compact(self.yy_compact_path)
                if sha is None or cached_sha == sha:
                    return cards
            except Exception as exc:
                logger.warning("Rebuilding unusable YAML Yugi compact cache: %s", exc)
        if not build_compact_in_subprocess(self.yy_path, self.yy_compact_path, sha):
            write_compact(self.yy_path, self.yy_compact_path, sha)  # in-process fallback (frozen builds)
        cards, _ = read_compact(self.yy_compact_path)
        return cards

    def release_cache(self) -> None:
        """Drop the in-memory YAML Yugi data after an update job (re-read on demand)."""
        with self._yy_lock:
            self._yy_cache = None
            self._yy_cache_sha = None
            self._yy_checked_at = 0.0

    # -------------------------------------------------------------- merging
    def _english_reference(self, language: str, cards: List[ApiCard]) -> Optional[List[ApiCard]]:
        if language == "en":
            return None  # the English database is its own reference
        cache = getattr(self.ygo_service, "_cards_cache", {})
        reference = cache.get("en")
        if reference is None:
            path = self.ygo_service._get_db_file("en")
            if os.path.exists(path):
                try:
                    from src.services.ygo_api import parse_cards_data

                    reference = parse_cards_data(self.ygo_service._read_db_file("en"))
                except Exception as exc:
                    logger.warning("English reference database unreadable: %s", exc)
                    reference = None
        if reference:
            with_konami = sum(1 for c in reference if c.konami_id is not None)
            if with_konami < len(reference) * MIN_KONAMI_COVERAGE:
                logger.warning(
                    "English reference has Konami IDs for only %d/%d cards; update the English "
                    "database first for best identity resolution.", with_konami, len(reference)
                )
        return reference

    def supplement(self, language: str, cards: List[ApiCard]) -> List[ApiCard]:
        """Post-merge hook: add YAML Yugi data to a freshly merged database."""
        language = (language or "en").lower()
        if language not in SUPPORTED_LANGUAGES or not self.yaml_yugi_enabled():
            return cards
        yy_cards = self.refresh_yaml_yugi()
        if not yy_cards:
            logger.warning("Skipping YAML Yugi supplement for '%s': no data available", language)
            return cards
        started = time.monotonic()
        reference = self._english_reference(language, cards)
        result = LocalizedDatabaseMerger(
            allow_unofficial_translations=bool(self._config_getter("allow_unofficial_translations", False))
        ).merge(language, cards, yy_cards, reference)
        self._record_report(language, result.report, time.monotonic() - started)
        return result.cards

    def _record_report(self, language: str, report: MergeReport, duration: float) -> None:
        data = report.to_dict()
        data["duration_seconds"] = round(duration, 2)
        data["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self.last_reports[language] = data
        self._save_reports()
        totals = {
            "added_cards_" + language: report.cards_added,
            "added_printings_" + language: report.printings_added,
            "unresolved_identifiers_" + language: report.unresolved_identifiers + report.identity_conflicts,
            "unresolved_printings_" + language: report.unresolved_printings,
        }
        self.state.update_stats(SOURCE_YAML_YUGI, totals)
        logger.info(
            "YAML Yugi merge %s: +%d cards, +%d printings, %d unresolved ids, %d unresolved printings",
            language, report.cards_added, report.printings_added,
            report.unresolved_identifiers + report.identity_conflicts, report.unresolved_printings,
        )

    # ----------------------------------------------------- full refreshes
    async def update_language(self, language: str) -> Dict[str, Any]:
        """Refresh one language from YGOPRODeck (+ supplements) with status tracking."""
        language = language.lower()
        started = time.monotonic()
        self.state.mark_attempt(SOURCE_YGOPRODECK)
        if language != "en" and self._needs_english_reference():
            logger.info("English reference database missing Konami IDs; refreshing English first")
            await self.update_language("en")
        try:
            count = await self.ygo_service.fetch_card_database(language)
        except Exception as exc:
            self.state.mark_result(
                SOURCE_YGOPRODECK, False, errors=[f"{language}: {exc}"], duration=time.monotonic() - started
            )
            raise
        cards = self.ygo_service._cards_cache.get(language, [])
        self.state.mark_result(
            SOURCE_YGOPRODECK,
            True,
            changed=True,
            stats={
                f"cards_{language}": count,
                f"printings_{language}": sum(len(c.card_sets) for c in cards),
            },
            duration=time.monotonic() - started,
            merge_stats=True,
        )
        return {"language": language, "cards": count, "report": self.last_reports.get(language)}

    def _needs_english_reference(self) -> bool:
        path = self.ygo_service._get_db_file("en")
        if not os.path.exists(path):
            return True
        cards = getattr(self.ygo_service, "_cards_cache", {}).get("en")
        if cards is None:
            try:
                raw = self.ygo_service._read_db_file("en")
            except Exception:
                return True
            total = len(raw)
            with_konami = sum(1 for c in raw if isinstance(c, dict) and c.get("konami_id") is not None)
        else:
            total = len(cards)
            with_konami = sum(1 for c in cards if c.konami_id is not None)
        return total == 0 or with_konami < total * MIN_KONAMI_COVERAGE
