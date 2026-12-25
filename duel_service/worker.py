# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Standalone duel worker: one process hosts one native duel.

Protocol ``openyugi-duel/1`` (documented in docs/DuelProtocol.md): newline-delimited
JSON requests on stdin, one JSON reply per request on stdout. Nothing else is
written to stdout; native/Lua output is redirected to stderr.

    python -m duel_service.worker --bundle <bundle dir> [--script-set official|goat]
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import signal
import sys
import time
import traceback
from typing import Any, Dict, Optional

from .analysis import explore_lines, opening_hands
from .strategy.planner import plan
from .duel import DuelError, DuelRunner, replay
from .native import CardDatabase, EngineError, ScriptStore, library_version, load_library
from .resources import PROTOCOL_VERSION, bundle_paths, load_system_strings

MAX_REQUEST_BYTES = 1 << 20


def _set_parent_death_signal() -> None:
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except OSError:
        pass


class Worker:
    def __init__(self, bundle: str, script_set: str):
        self.bundle = os.path.realpath(bundle)
        self.script_set = script_set
        paths = bundle_paths(self.bundle, script_set)
        t0 = time.perf_counter()
        self.lib = load_library(paths["lib"])
        self.cards = CardDatabase(paths["cdbs"])
        self.scripts = ScriptStore(paths["scripts"])
        self.strings = load_system_strings(paths["strings"])
        self.load_ms = round((time.perf_counter() - t0) * 1000, 1)
        try:
            with open(os.path.join(self.bundle, "manifest.json")) as fh:
                self.manifest = json.load(fh)
        except (OSError, ValueError):
            self.manifest = {}
        self.runner: Optional[DuelRunner] = None
        self._mark_in_use()

    def _mark_in_use(self) -> None:
        d = os.path.join(self.bundle, ".inuse")
        try:
            os.makedirs(d, exist_ok=True)
            open(os.path.join(d, str(os.getpid())), "w").close()
        except OSError:
            pass

    def release(self) -> None:
        try:
            os.unlink(os.path.join(self.bundle, ".inuse", str(os.getpid())))
        except OSError:
            pass
        if self.runner:
            self.runner.close()
            self.runner = None

    def _step(self, events) -> Dict[str, Any]:
        r = self.runner
        return {"events": events, "state": r.snapshot(), "prompt": r.prompt, "result": r.result,
                "diagnostics": r.diagnostics[-20:], "engine_ms": round(r.engine_ms, 2)}

    def handle(self, req: Dict[str, Any]) -> Dict[str, Any]:
        op = req.get("op")
        if op == "hello":
            return {"protocol": PROTOCOL_VERSION, "engine_api": "%d.%d" % library_version(self.lib),
                    "bundle": self.manifest.get("id"), "components": self.manifest.get("components", {}),
                    "script_set": self.script_set, "pid": os.getpid(), "load_ms": self.load_ms}
        if op == "start":
            if self.runner is not None:
                raise DuelError("already_started", "this worker already hosts a duel")
            self.runner = DuelRunner(self.lib, self.cards, self.scripts, req.get("config") or {}, self.strings)
            return self._step(self.runner.advance())
        if op == "respond":
            if self.runner is None:
                raise DuelError("not_started", "no duel")
            events = self.runner.respond(int(req.get("seq", -1)), req.get("choice") or {})
            return self._step(events)
        if op == "snapshot":
            if self.runner is None:
                raise DuelError("not_started", "no duel")
            return self._step([])
        if op == "record":
            if self.runner is None:
                raise DuelError("not_started", "no duel")
            return {"record": self.runner.replay_record()}
        if op == "replay":
            return replay(self.lib, self.cards, self.scripts, req.get("record") or {}, self.strings)
        if op == "card_info":
            out = {}
            for code in (req.get("codes") or [])[:500]:
                rec = self.cards.get(int(code))
                if rec:
                    out[str(code)] = {"name": rec.name, "type": rec.type, "alias": rec.alias, "desc": rec.desc}
            return {"cards": out}
        if op == "opening_hands":
            if self.runner is not None:
                raise DuelError("already_started", "this worker hosts a duel")
            return opening_hands(self.lib, self.cards, self.scripts, self.strings, req.get("deck") or {},
                                 req.get("seeds") or [], req.get("flags"), int(req.get("hand", 5)))
        if op == "explore_lines":
            if self.runner is not None:
                raise DuelError("already_started", "this worker hosts a duel")
            return explore_lines(self.lib, self.cards, self.scripts, self.strings, req.get("deck") or {},
                                 req.get("seeds") or [], beam=int(req.get("beam", 3)), depth=int(req.get("depth", 6)),
                                 max_branch=int(req.get("max_branch", 10)), opponent=str(req.get("opponent", "passive")),
                                 interrupts=int(req.get("interrupts", 1)), interaction=req.get("interaction") or (),
                                 payoff=req.get("payoff") or (), flags=req.get("flags"), hand=int(req.get("hand", 5)),
                                 time_limit=float(req.get("time_limit", 60)), weights=req.get("weights") or None,
                                 roles=req.get("roles") or None)
        if op == "plan":
            if self.runner is not None:
                raise DuelError("already_started", "this worker hosts a duel")
            req = dict(req)
            if not isinstance(req.get("knowledge"), dict) or not isinstance(req.get("budget"), dict):
                raise DuelError("bad_request", "knowledge and budget are required")
            return plan(self.lib, self.cards, self.scripts, self.strings, req)
        if op == "ping":
            return {"pong": True}
        raise DuelError("unknown_op", f"unknown operation {op!r}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--script-set", default="official", choices=["official", "goat"])
    args = ap.parse_args(argv)
    _set_parent_death_signal()
    # Reserve the real stdout for protocol replies; route fd 1 to stderr.
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    out = os.fdopen(proto_fd, "w", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr

    def send(obj: Dict[str, Any]) -> None:
        out.write(json.dumps(obj, separators=(",", ":")) + "\n")
        out.flush()

    try:
        worker = Worker(args.bundle, args.script_set)
    except (EngineError, OSError) as exc:
        send({"id": 0, "ok": False, "fatal": True, "error": {"code": "engine_unavailable", "message": str(exc)}})
        return 3
    send({"id": 0, "ok": True, "ready": True, "protocol": PROTOCOL_VERSION})
    try:
        for line in sys.stdin.buffer:
            if len(line) > MAX_REQUEST_BYTES:
                send({"id": None, "ok": False, "error": {"code": "too_large", "message": "request too large"}})
                continue
            try:
                req = json.loads(line)
                if not isinstance(req, dict):
                    raise ValueError("request must be an object")
            except ValueError as exc:
                send({"id": None, "ok": False, "error": {"code": "bad_request", "message": str(exc)}})
                continue
            rid = req.get("id")
            if req.get("op") == "shutdown":
                send({"id": rid, "ok": True})
                break
            try:
                send({"id": rid, "ok": True, **worker.handle(req)})
            except DuelError as exc:
                send({"id": rid, "ok": False, "error": {"code": exc.code, "message": str(exc), **exc.extra}})
            except Exception as exc:  # unexpected: report and keep the process alive for diagnostics
                traceback.print_exc()
                send({"id": rid, "ok": False, "error": {"code": "internal", "message": f"{type(exc).__name__}: {exc}"}})
    finally:
        worker.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
