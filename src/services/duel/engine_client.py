"""Client for the isolated duel worker processes (``duel_service.worker``).

OpenYuGi never loads the native engine itself. Each duel runs in its own worker
process that speaks the versioned JSON-lines protocol ``openyugi-duel/1`` on its
stdin/stdout. A crash, hang or memory blow-up inside the native engine therefore
only ends that worker; the web server keeps running.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import time
from typing import Any, Dict, Optional, Set

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "openyugi-duel/1"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

DEFAULT_LIMITS = {
    "address_space_mb": int(os.environ.get("OPENYUGI_DUEL_MEM_MB", "1024")),
    "cpu_seconds": int(os.environ.get("OPENYUGI_DUEL_CPU_SECONDS", "3600")),
    "request_timeout": float(os.environ.get("OPENYUGI_DUEL_TIMEOUT", "20")),
    "start_timeout": 30.0,
}


class WorkerError(RuntimeError):
    def __init__(self, code: str, message: str, data: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.data = data or {}


def _limit_child(address_space_mb: int, cpu_seconds: int, nice: int = 5):
    def apply() -> None:  # runs in the child between fork and exec
        import resource
        try:
            os.setpgrp()
        except OSError:
            pass
        try:
            os.nice(nice)
        except OSError:
            pass
        limits = [
            (resource.RLIMIT_CORE, 0),
            (resource.RLIMIT_NOFILE, 256),
            (resource.RLIMIT_CPU, cpu_seconds),
        ]
        if address_space_mb > 0:
            limits.append((resource.RLIMIT_AS, address_space_mb * 1024 * 1024))
        for res, val in limits:
            try:
                resource.setrlimit(res, (val, val))
            except (ValueError, OSError):
                pass
    return apply


class DuelWorker:
    """One worker process hosting one duel."""

    _live: Set["DuelWorker"] = set()

    def __init__(self, bundle_dir: str, script_set: str = "official", limits: Optional[Dict[str, Any]] = None):
        self.bundle_dir = bundle_dir
        self.script_set = script_set
        self.limits = {**DEFAULT_LIMITS, **(limits or {})}
        self.proc: Optional[asyncio.subprocess.Process] = None
        self.hello: Dict[str, Any] = {}
        self._next_id = 1
        self._lock = asyncio.Lock()
        self.dead_reason: Optional[str] = None
        self.started_at = 0.0
        self._stderr_tail: list = []

    @property
    def pid(self) -> Optional[int]:
        return self.proc.pid if self.proc else None

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None and self.dead_reason is None

    def rss_kb(self) -> Optional[int]:
        if not self.pid:
            return None
        try:
            with open(f"/proc/{self.pid}/status") as fh:
                for line in fh:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1])
        except OSError:
            return None
        return None

    async def start(self) -> Dict[str, Any]:
        env = dict(os.environ)
        env["PYTHONPATH"] = REPO_ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONUNBUFFERED"] = "1"
        self.started_at = time.time()
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "duel_service.worker", "--bundle", self.bundle_dir, "--script-set", self.script_set,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            cwd=REPO_ROOT, env=env, limit=8 * 1024 * 1024,
            preexec_fn=_limit_child(self.limits["address_space_mb"], self.limits["cpu_seconds"], int(self.limits.get("nice", 5))),
        )
        DuelWorker._live.add(self)
        asyncio.get_running_loop().create_task(self._drain_stderr())
        try:
            ready = await self._read(self.limits["start_timeout"])
        except WorkerError:
            await self.kill("start failed")
            raise
        if not ready.get("ok"):
            await self.kill("engine unavailable")
            err = ready.get("error") or {}
            raise WorkerError(err.get("code", "engine_unavailable"), err.get("message", "duel engine unavailable"))
        if ready.get("protocol") != PROTOCOL_VERSION:
            await self.kill("protocol mismatch")
            raise WorkerError("protocol_mismatch", f"worker speaks {ready.get('protocol')}, need {PROTOCOL_VERSION}")
        self.hello = await self.request("hello")
        return self.hello

    async def _drain_stderr(self) -> None:
        proc = self.proc
        if not proc or not proc.stderr:
            return
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip()
                self._stderr_tail = (self._stderr_tail + [text])[-30:]
                logger.debug("duel worker %s: %s", proc.pid, text)
        except Exception:
            pass

    async def _read(self, timeout: float) -> Dict[str, Any]:
        assert self.proc and self.proc.stdout
        try:
            line = await asyncio.wait_for(self.proc.stdout.readline(), timeout)
        except asyncio.TimeoutError:
            raise WorkerError("timeout", f"duel engine did not answer within {timeout:.0f} s") from None
        if not line:
            code = await self._exit_code()
            raise WorkerError("worker_died", f"duel engine process ended (exit {code})",
                              {"stderr": self._stderr_tail[-5:]})
        try:
            return json.loads(line)
        except ValueError:
            raise WorkerError("protocol", "invalid reply from duel engine") from None

    async def _exit_code(self) -> Optional[int]:
        if not self.proc:
            return None
        try:
            return await asyncio.wait_for(self.proc.wait(), 2)
        except asyncio.TimeoutError:
            return None

    async def request(self, op: str, timeout: Optional[float] = None, **payload: Any) -> Dict[str, Any]:
        if not self.alive:
            raise WorkerError("worker_dead", f"duel engine is not running ({self.dead_reason or 'stopped'})")
        async with self._lock:
            rid = self._next_id
            self._next_id += 1
            msg = json.dumps({"id": rid, "op": op, **payload}, separators=(",", ":")) + "\n"
            try:
                self.proc.stdin.write(msg.encode())
                await self.proc.stdin.drain()
                reply = await self._read(timeout or self.limits["request_timeout"])
            except (BrokenPipeError, ConnectionResetError):
                await self.kill("pipe closed")
                raise WorkerError("worker_died", "duel engine process ended") from None
            except WorkerError as exc:
                await self.kill(exc.code)
                raise
            if reply.get("id") != rid:
                await self.kill("protocol desync")
                raise WorkerError("protocol", "reply id mismatch")
            if not reply.get("ok"):
                err = reply.get("error") or {}
                raise WorkerError(err.get("code", "error"), err.get("message", "duel engine error"), err)
            return reply

    async def close(self) -> None:
        if self.proc and self.proc.returncode is None and self.dead_reason is None:
            try:
                # Serialise with in-flight requests so no caller ever reads the shutdown reply.
                await asyncio.wait_for(self._lock.acquire(), 5)
                try:
                    self.proc.stdin.write(b'{"id":-1,"op":"shutdown"}\n')
                    await self.proc.stdin.drain()
                    await asyncio.wait_for(self.proc.wait(), 3)
                finally:
                    self._lock.release()
            except Exception:
                pass
        await self.kill("closed")

    async def kill(self, reason: str) -> None:
        self.dead_reason = self.dead_reason or reason
        proc = self.proc
        if proc and proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                pass
        DuelWorker._live.discard(self)

    @classmethod
    def live_workers(cls) -> Set["DuelWorker"]:
        return {w for w in cls._live if w.alive}

    @classmethod
    async def shutdown_all(cls) -> None:
        for w in list(cls._live):
            await w.kill("server shutdown")

    @classmethod
    def kill_all_sync(cls) -> None:
        for w in list(cls._live):
            if w.proc and w.proc.returncode is None:
                try:
                    os.killpg(w.proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
