"""Conditional, validated and atomic downloads for bulk data sources.

Design goals:

* **Never destroy last-known-good data.** A download is written to a temporary
  file next to the target, validated, and only then atomically moved into
  place. On any failure the previous file stays untouched.
* **Be polite to upstream servers.** ``ETag``/``Last-Modified`` are persisted
  and sent back as ``If-None-Match``/``If-Modified-Since`` so unchanged files
  are not transferred again (HTTP 304).
* **Bounded resource usage.** Connect/read timeouts, a maximum size, and a
  small number of retries with exponential backoff.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, Optional

import requests

logger = logging.getLogger(__name__)

USER_AGENT = "OpenYuGi/1.0 (+https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker)"
DEFAULT_TIMEOUT = (15, 120)  # (connect, read) seconds
DEFAULT_MAX_BYTES = 512 * 1024 * 1024
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class DownloadError(Exception):
    """Raised when a source file could not be downloaded or failed validation."""


@dataclass
class DownloadMeta:
    url: str = ""
    etag: Optional[str] = None
    last_modified: Optional[str] = None
    sha256: Optional[str] = None
    size: int = 0
    downloaded_at: Optional[str] = None
    checked_at: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict) -> "DownloadMeta":
        known = {k: data.get(k) for k in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        known["size"] = int(known.get("size") or 0)
        return cls(**known)


@dataclass
class DownloadResult:
    path: str
    changed: bool
    not_modified: bool = False
    meta: DownloadMeta = field(default_factory=DownloadMeta)
    used_cached: bool = False
    error: Optional[str] = None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _meta_path(target_path: str) -> str:
    return target_path + ".meta.json"


def load_meta(target_path: str) -> Optional[DownloadMeta]:
    path = _meta_path(target_path)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return DownloadMeta.from_dict(json.load(f))
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("Ignoring unreadable download metadata %s: %s", path, exc)
        return None


def atomic_write_bytes(target_path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(target_path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".openyugi-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target_path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def atomic_write_json(target_path: str, data, indent: Optional[int] = None) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":"))
    atomic_write_bytes(target_path, text.encode("utf-8"))


def _file_sha256(path: str) -> Optional[str]:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _save_meta(target_path: str, meta: DownloadMeta) -> None:
    atomic_write_json(_meta_path(target_path), asdict(meta), indent=2)


class SourceDownloader:
    """Downloads one URL to one local file with validation and caching."""

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        timeout=DEFAULT_TIMEOUT,
        max_bytes: int = DEFAULT_MAX_BYTES,
        retries: int = 2,
        backoff_seconds: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.retries = max(0, int(retries))
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep

    def fetch(
        self,
        url: str,
        target_path: str,
        validator: Optional[Callable[[str], None]] = None,
        params: Optional[Dict[str, str]] = None,
        conditional: bool = True,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
    ) -> DownloadResult:
        """Fetch ``url`` into ``target_path``.

        ``validator`` receives the path of the *temporary* downloaded file and
        must raise an exception if the content is unusable. The target file is
        only replaced after successful validation.

        Raises :class:`DownloadError` when the download fails and no previous
        file exists. When a previous file exists, the failure is returned as
        ``DownloadResult(used_cached=True, error=...)`` so callers can continue
        with last-known-good data.
        """
        previous = load_meta(target_path) if os.path.exists(target_path) else None
        headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"}
        if previous is not None and previous.sha256 and _file_sha256(target_path) != previous.sha256:
            # Cached copy was modified or corrupted locally: never accept a 304 for it.
            logger.warning("Cached %s does not match its recorded checksum; downloading again", target_path)
            conditional = False
            previous = DownloadMeta(**{**asdict(previous), "sha256": None})  # report the repair as a change
        if conditional and previous is not None and previous.url == self._full_url(url, params):
            if previous.etag:
                headers["If-None-Match"] = previous.etag
            if previous.last_modified:
                headers["If-Modified-Since"] = previous.last_modified

        last_error: Optional[str] = None
        for attempt in range(self.retries + 1):
            try:
                return self._attempt(url, target_path, validator, params, headers, previous, progress)
            except _NonRetryable as exc:
                last_error = str(exc)
                break
            except (requests.RequestException, DownloadError, OSError) as exc:
                last_error = str(exc)
                logger.warning("Download attempt %d/%d for %s failed: %s", attempt + 1, self.retries + 1, url, exc)
                if attempt < self.retries:
                    self._sleep(self.backoff_seconds * (2 ** attempt))

        if os.path.exists(target_path):
            logger.warning("Using last-known-good copy of %s after failure: %s", target_path, last_error)
            return DownloadResult(
                path=target_path,
                changed=False,
                meta=previous or DownloadMeta(url=self._full_url(url, params)),
                used_cached=True,
                error=last_error,
            )
        raise DownloadError(last_error or f"Download of {url} failed")

    @staticmethod
    def _full_url(url: str, params: Optional[Dict[str, str]]) -> str:
        if not params:
            return url
        query = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        return f"{url}?{query}"

    def _attempt(self, url, target_path, validator, params, headers, previous, progress) -> DownloadResult:
        directory = os.path.dirname(os.path.abspath(target_path)) or "."
        os.makedirs(directory, exist_ok=True)
        with self.session.get(url, params=params, headers=headers, timeout=self.timeout, stream=True) as resp:
            status = resp.status_code
            if status == 304 and previous is not None and os.path.exists(target_path):
                previous.checked_at = utc_now_iso()
                _save_meta(target_path, previous)
                return DownloadResult(path=target_path, changed=False, not_modified=True, meta=previous)
            if status in RETRYABLE_STATUS:
                raise DownloadError(f"HTTP {status} from {url}")
            if status >= 400:
                raise _NonRetryable(f"HTTP {status} from {url}")

            total = resp.headers.get("Content-Length")
            total_int = int(total) if total and total.isdigit() else None
            if total_int is not None and total_int > self.max_bytes:
                raise _NonRetryable(f"{url} is larger than the configured limit ({total_int} bytes)")

            fd, tmp = tempfile.mkstemp(prefix=".openyugi-dl-", suffix=".tmp", dir=directory)
            digest = hashlib.sha256()
            size = 0
            try:
                with os.fdopen(fd, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        size += len(chunk)
                        if size > self.max_bytes:
                            raise _NonRetryable(f"{url} exceeded the configured size limit")
                        digest.update(chunk)
                        f.write(chunk)
                        if progress:
                            progress(size, total_int)
                    f.flush()
                    os.fsync(f.fileno())
                if size == 0:
                    raise DownloadError(f"Empty response from {url}")
                if validator is not None:
                    try:
                        validator(tmp)
                    except Exception as exc:  # validation failures are never retried
                        raise _NonRetryable(f"Validation failed for {url}: {exc}") from exc

                sha = digest.hexdigest()
                changed = previous is None or previous.sha256 != sha or not os.path.exists(target_path)
                os.replace(tmp, target_path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)

            now = utc_now_iso()
            meta = DownloadMeta(
                url=self._full_url(url, params),
                etag=resp.headers.get("ETag"),
                last_modified=resp.headers.get("Last-Modified"),
                sha256=sha,
                size=size,
                downloaded_at=now if changed else (previous.downloaded_at if previous else now),
                checked_at=now,
            )
            _save_meta(target_path, meta)
            return DownloadResult(path=target_path, changed=changed, meta=meta)


class _NonRetryable(DownloadError):
    """Errors where repeating the request cannot help (4xx, validation, size)."""
