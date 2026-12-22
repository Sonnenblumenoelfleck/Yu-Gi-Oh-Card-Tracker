"""Localized card data from YAML Yugi, kept current by the update scheduler.

YAML Yugi (https://github.com/DawnbrandBots/yaml-yugi) publishes every card with its names, texts and genuine
printings in German, French, Italian and Portuguese, including set codes YGOPRODeck lacks (LD10-DE019). Its data is
added to each language's card database after every download and refresh (``CardDatabaseUpdater.supplement`` as
the post-merge hook of ``ygo_service``).

Network: only the ``yaml_yugi`` job of the update scheduler downloads, through ``SourceClient`` (allowed host,
pauses, honest User-Agent, off switch, ETag). The file is about 110 MB; it is checked and reduced in a separate
process, so the server never parses it. The hook itself only reads the local copy and never asks the network.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional

from src.services.card_database_updater import CardDatabaseUpdater
from src.services.multisource.downloader import (
    DownloadError,
    DownloadMeta,
    DownloadResult,
    atomic_write_json,
    load_meta,
    utc_now_iso,
)
from src.services.multisource.state import SOURCE_YAML_YUGI, SourceStateStore
from src.services.multisource.yaml_yugi import YAML_YUGI_CARDS_URL, validate_cards_file_isolated
from src.services.offload import io_bound
from src.services.sources import SourceClient, SourceError
from src.services.update_scheduler import Job

logger = logging.getLogger(__name__)

DATA_DIR = "data"


class LocalCopy:
    """A downloader for the hook: the last good local copy, never the network."""

    def fetch(self, url: str, target_path: str, validator: Optional[Callable[[str], None]] = None,
              **_: Any) -> DownloadResult:
        meta = load_meta(target_path)
        if meta is None or not os.path.exists(target_path):
            raise DownloadError("YAML Yugi has not been downloaded yet (update scheduler, job yaml_yugi)")
        return DownloadResult(target_path, changed=False, not_modified=True, meta=meta)


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class LocalizedData:
    """Owns the updater, installs the hook, and runs the scheduler job."""

    def __init__(self, catalog: Callable[[], Any], client: SourceClient, data_dir: str = DATA_DIR,
                 validator: Callable[[str], None] = validate_cards_file_isolated):
        self.catalog = catalog  # ygo_service, looked up late: importing it loads the app's services
        self.client = client
        self.data_dir = data_dir
        self.state = SourceStateStore(os.path.join(data_dir, "sources", "state.json"))
        self.validator = validator
        self._updater: Optional[CardDatabaseUpdater] = None
        self._installed = False

    @property
    def ygo_service(self) -> Any:
        return self.catalog()

    @property
    def updater(self) -> CardDatabaseUpdater:
        if self._updater is None:
            self._updater = CardDatabaseUpdater(self.ygo_service, self.state, data_dir=self.data_dir, downloader=LocalCopy())
        return self._updater

    def install(self) -> None:
        """Let every catalog download and refresh add the localized printings (once)."""
        if not self._installed:
            self.ygo_service.set_post_merge_hook(self.updater.supplement)
            self._installed = True

    async def refresh(self, progress: Callable[[str], None] = lambda _: None) -> Dict[str, Any]:
        path = self.updater.yy_path
        meta = await io_bound(load_meta, path)
        headers = {}
        if meta is not None and os.path.exists(path):
            headers = {h: v for h, v in (("If-None-Match", meta.etag), ("If-Modified-Since", meta.last_modified)) if v}
        progress("asking YAML Yugi")
        response = await self.client.get(YAML_YUGI_CARDS_URL, headers=headers)
        changed = response.status != 304
        if changed:
            progress("checking the new file")
            try:
                meta = await io_bound(self._store, path, response)
            except (ValueError, OSError) as exc:
                raise SourceError("yaml_yugi", f"download refused: {exc}"[:300]) from exc
        elif meta is not None:
            meta.checked_at = utc_now_iso()
            await io_bound(atomic_write_json, path + ".meta.json", meta.__dict__, 2)
        await self.client.succeeded("yaml_yugi")
        applied: Dict[str, int] = {}
        if changed or not self._applied_once:
            self.updater.release_cache()
            for language in self.ygo_service.database_languages():
                progress(f"adding localized printings ({language})")
                applied[language] = await self.ygo_service.apply_supplements(language)
            self._applied_once = True
        self.state.mark_result(SOURCE_YAML_YUGI, True, changed=changed,
                               stats={"size": meta.size if meta else 0, "languages": applied})
        return {"changed": changed, "languages": applied}

    _applied_once = False

    def _store(self, path: str, response: Any) -> DownloadMeta:
        """Check the download in a separate process, then swap it in; the old copy stays if it is refused."""
        path = os.path.abspath(path)  # the check runs in another process with another working directory
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = path + ".download"
        with open(temporary, "wb") as handle:
            handle.write(response.body)
        try:
            self.validator(temporary)
        except Exception:
            os.remove(temporary)
            raise
        os.replace(temporary, path)
        header = {k.lower(): v for k, v in response.headers.items()}
        meta = DownloadMeta(url=YAML_YUGI_CARDS_URL, etag=header.get("etag"), last_modified=header.get("last-modified"),
                            sha256=_sha256(path), size=os.path.getsize(path), downloaded_at=utc_now_iso(),
                            checked_at=utc_now_iso())
        atomic_write_json(path + ".meta.json", meta.__dict__, 2)
        return meta

    def jobs(self) -> List[Job]:
        return [Job("yaml_yugi", "Localized names, texts and printings (YAML Yugi)", "yaml_yugi", timedelta(days=1),
                    self.refresh, setting="catalog")]
