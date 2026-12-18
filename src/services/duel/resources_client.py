"""Duel resource management from the application: status, install/update, verify, rollback.

All actions run the AGPL resource tool as a separate process
(``python -m duel_service.resources``); the application only reads its JSON state.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from typing import Any, Dict, List

from .engine_cards import card_index, current_bundle, default_duel_root, read_manifest, read_state
from .engine_client import REPO_ROOT

logger = logging.getLogger(__name__)

_lock = asyncio.Lock()
_running: Dict[str, Any] = {"action": None, "started": None, "output": []}


def status() -> Dict[str, Any]:
    root = default_duel_root()
    st = read_state(root)
    bundle = current_bundle(root)
    man = read_manifest(bundle)
    comps = man.get("components", {})

    def ver(key):
        c = comps.get(key) or {}
        res = (c.get("resolved") or "").split(" ")
        return {"repo": c.get("repo"), "commit": res[0] if res and res[0] else c.get("commit"),
                "date": res[1] if len(res) > 1 else None, "license": c.get("license"), "error": c.get("error")}
    out: Dict[str, Any] = {
        "installed": bool(bundle), "root": root, "bundle_id": man.get("id"), "protocol": man.get("protocol"),
        "engine": ver("core"), "scripts": ver("scripts"),
        "database": {**ver("cdb"), "files": (comps.get("cdb") or {}).get("files")},
        "strings": ver("strings"), "checks": man.get("checks"), "last_update": st.get("last_update"),
        "last_error": st.get("last_error"), "previous": st.get("previous", []),
        "last_rollback": st.get("last_rollback"),
        "running": _running["action"], "output": _running["output"][-30:],
    }
    if bundle:
        try:
            out["coverage"] = card_index(bundle).stats()
        except Exception as exc:  # unreadable database
            out["coverage"] = {"error": str(exc)}
        checks = man.get("checks") or {}
        out["compatible"] = bool(checks.get("ok")) and str(checks.get("engine_api", "")).startswith("11.")
    return out


async def run_tool(action: str, *args: str, timeout: int = 3600) -> Dict[str, Any]:
    """Run ``python -m duel_service.resources <action>``; only one action at a time."""
    if _lock.locked():
        return {"ok": False, "error": f"'{_running['action']}' is already running"}
    async with _lock:
        _running.update(action=action, started=time.time(), output=[])
        env = dict(os.environ, PYTHONPATH=REPO_ROOT, OPENYUGI_DUEL_DIR=default_duel_root())
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "duel_service.resources", action, *args, cwd=REPO_ROOT, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            lines: List[str] = []

            async def pump():
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", "replace").rstrip()
                    lines.append(text)
                    _running["output"] = lines[-200:]
            try:
                await asyncio.wait_for(pump(), timeout)
                code = await proc.wait()
            except asyncio.TimeoutError:
                proc.kill()
                return {"ok": False, "error": "timed out", "output": lines[-30:]}
            return {"ok": code == 0, "code": code, "output": lines[-60:]}
        finally:
            _running.update(action=None, started=None)


async def install(latest: bool = False) -> Dict[str, Any]:
    return await run_tool("install", *(["--latest"] if latest else []))


async def verify() -> Dict[str, Any]:
    return await run_tool("verify", timeout=300)


async def rollback() -> Dict[str, Any]:
    return await run_tool("rollback", timeout=60)


def auto_update_due(days: int) -> bool:
    if days <= 0:
        return False
    last = read_state().get("last_update")
    if not last:
        return False  # first installation is always manual
    from datetime import datetime, timezone
    try:
        dt = datetime.fromisoformat(last)
    except ValueError:
        return True
    return (datetime.now(timezone.utc) - dt).total_seconds() > days * 86400


async def auto_update_loop(get_days, interval: int = 3600) -> None:
    """Opt-in periodic update to the newest upstream resources (validated, last-known-good kept)."""
    while True:
        await asyncio.sleep(interval)
        try:
            if auto_update_due(int(get_days() or 0)):
                logger.info("Automatic duel resource update started")
                res = await install(latest=True)
                logger.info("Automatic duel resource update finished: %s", "ok" if res.get("ok") else res)
        except Exception:
            logger.exception("automatic duel resource update failed")


def manifest_json() -> str:
    return json.dumps(read_manifest(current_bundle()), indent=1)
