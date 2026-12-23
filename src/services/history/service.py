"""Edition index lifecycle: lazy load, change detection and rebuilds in a child process."""
from __future__ import annotations

import asyncio
import gzip
import json
import os
import sys
import threading
import time
from typing import Any, Dict, Optional

from .editions import EDITION_VERSION, EditionIndex, default_path, fingerprint, input_paths
from src.services import memory_budget
from src.services.child_env import child_env

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def _limits() -> None:  # child process: memory cap, low priority
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (1536 * 2 ** 20, 1536 * 2 ** 20))
        os.nice(10)
    except Exception:
        pass


class EditionService:
    def __init__(self, data_dir: Optional[str] = None, out_path: Optional[str] = None):
        self.data_dir = data_dir or os.path.join(os.getcwd(), "data")
        self.path = out_path or default_path()
        self._index: Optional[EditionIndex] = None
        self._fp: Optional[str] = None
        self._lock = threading.Lock()
        self._build_lock: Optional[asyncio.Lock] = None
        self.building = False
        self.last: Dict[str, Any] = {}
        self.last_error: Optional[str] = None
        self._stat_sig: Optional[tuple] = None
        self._input_fp: Optional[str] = None

    # ------------------------------------------------------------------ status
    def _stat(self) -> tuple:
        sig = []
        for _k, p in sorted(input_paths(self.data_dir).items()):
            try:
                st = os.stat(p)
                sig.append((p, st.st_size, st.st_mtime_ns))
            except OSError:
                sig.append((p, None, None))
        return tuple(sig)

    def stale(self) -> bool:
        """True when the inputs changed since the index was built (stat first, hash only then)."""
        if not os.path.isfile(self.path):
            return True
        sig = self._stat()
        if sig == self._stat_sig and self._input_fp is not None:
            return self._input_fp != self.file_fingerprint()
        self._stat_sig = sig
        self._input_fp = fingerprint(self.data_dir)
        return self._input_fp != self.file_fingerprint()

    def file_fingerprint(self) -> Optional[str]:
        if self._index is not None:
            return self._index.meta.get("fingerprint")
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        key = (st.st_size, st.st_mtime_ns)
        if getattr(self, "_file_fp_cache", (None, None))[0] == key:
            return self._file_fp_cache[1]
        try:
            with gzip.open(self.path, "rt", encoding="utf-8") as fh:
                fp = json.load(fh)["meta"].get("fingerprint")
        except (OSError, ValueError, KeyError):
            return None
        self._file_fp_cache = (key, fp)       # avoid re-reading the file on every periodic check
        return fp

    def sources_present(self) -> bool:
        p = input_paths(self.data_dir)
        return os.path.isfile(p["ygojson"]) or os.path.isfile(p["cardsets"])

    def status(self) -> Dict[str, Any]:
        st: Dict[str, Any] = {"present": os.path.isfile(self.path), "building": self.building,
                              "last": self.last, "last_error": self.last_error, "version": EDITION_VERSION,
                              "sources_present": self.sources_present()}
        if self._index is not None:
            st["meta"] = {k: v for k, v in self._index.meta.items() if k != "unmatched_set_names"}
            st["unmatched_set_names"] = len(self._index.meta.get("unmatched_set_names") or {})
            st["stats"] = self._index.stats()
        return st

    # ------------------------------------------------------------------ load / build
    def index(self) -> Optional[EditionIndex]:
        with self._lock:
            if self._index is not None:
                return self._index
            if not os.path.isfile(self.path):
                return None
            try:
                self._index = EditionIndex.load(self.path)
                self._fp = self._index.meta.get("fingerprint")
            except (OSError, ValueError) as exc:
                self.last_error = f"edition index could not be loaded: {exc}"
            return self._index

    async def _run(self, args, timeout: float) -> Dict[str, Any]:
        async with memory_budget.heavy("edition index"):  # one expensive job at a time in Low Memory mode
            return await self._run_child(args, timeout)

    async def _run_child(self, args, timeout: float) -> Dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, *args, cwd=REPO_ROOT, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=child_env(PYTHONPATH=REPO_ROOT), preexec_fn=_limits if os.name == "posix" else None)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return {"ok": False, "error": "timeout"}
        try:
            return json.loads((out or b"").decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "error": (err or b"").decode()[-400:] or f"exit {proc.returncode}"}

    async def ensure(self, force: bool = False, refresh_sources: bool = False) -> Dict[str, Any]:
        if self._build_lock is None:
            self._build_lock = asyncio.Lock()
        async with self._build_lock:
            self.building = True
            t0 = time.time()
            try:
                res: Dict[str, Any] = {}
                if refresh_sources or not self.sources_present() or force:
                    res["sources"] = await self._run(["-m", "src.services.history.sources", "--data-dir",
                                                      self.data_dir] + (["--force"] if force else []), 600)
                if force or self.stale():
                    out = await self._run(["-m", "src.services.history.editions", "--data-dir", self.data_dir,
                                           "--out", self.path] + (["--force"] if force else []), 600)
                    res["build"] = out
                    if out.get("ok"):
                        with self._lock:
                            self._index = None
                        await asyncio.to_thread(self.index)
                        self.last_error = None
                    else:
                        self.last_error = out.get("error")   # the previous index stays in use
                else:
                    res["build"] = {"ok": True, "unchanged": True}
                res["seconds"] = round(time.time() - t0, 2)
                self.last = res
                return res
            finally:
                self.building = False


edition_service = EditionService()
