# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Reproducible duel resource bundles: native engine, CardScripts, card databases, strings.

Layout (``<root>`` defaults to ``data/duel``)::

    <root>/bundles/<bundle-id>/manifest.json
                              /lib/libocgcore.so
                              /scripts/...           (CardScripts checkout)
                              /cdb/*.cdb             (BabelCDB databases)
                              /strings.conf          (Project Ignis Distribution)
                              /src/ygopro-core/...   (exact engine source = AGPL corresponding source)
    <root>/state.json  {"current": id, "previous": [ids], ...}

Bundles are immutable once installed. Running duels keep using the bundle they were
started with (``.inuse/<pid>`` markers protect it from pruning); installs and
rollbacks only change which bundle new duels use.

CLI::

    python -m duel_service.resources install   [--core SHA] [--scripts SHA] [--cdb SHA] [--strings SHA]
    python -m duel_service.resources status | verify | rollback | prune
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

from . import constants as K

PROTOCOL_VERSION = "openyugi-duel/1"

PINNED = {
    "core": {"repo": "https://github.com/edo9300/ygopro-core.git",
             "commit": "e7f3e9b461c09c1aca63a291883bb33ac21d6f58", "license": "AGPL-3.0-or-later"},
    "scripts": {"repo": "https://github.com/ProjectIgnis/CardScripts.git",
                "commit": "9b20eeed2380adace71e19c728b4cbe97fb09d97", "license": "AGPL-3.0-or-later"},
    "cdb": {"repo": "https://github.com/ProjectIgnis/BabelCDB.git",
            "commit": "bfbb635d6e2136f2726d7136a6f804a32ca4a518",
            "license": "not stated by upstream (downloaded, never redistributed)"},
    "strings": {"repo": "https://github.com/ProjectIgnis/Distribution.git",
                "commit": "54a6e2395c532648ff762540e9615319fac4f51b", "license": "AGPL-3.0"},
}
# Databases used for duels: the full card pool plus released-set deltas. Pre-release,
# Rush, Skill and unofficial databases are intentionally excluded.
CDB_PATTERNS = (r"^cards\.cdb$", r"^release-[a-z0-9\-]+\.cdb$", r"^goat-entries\.cdb$")
SCRIPT_SETS = {
    "official": ["", "official"],
    "goat": ["goat", "", "official"],
}
KEEP_BUNDLES = 3


def default_root() -> str:
    return os.environ.get("OPENYUGI_DUEL_DIR") or os.path.join(os.getcwd(), "data", "duel")


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _run(cmd: List[str], cwd: Optional[str] = None, timeout: int = 1800) -> str:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])} failed: {(proc.stderr or proc.stdout)[-2000:]}")
    return proc.stdout


MIN_MESON = (1, 3, 0)


def _version_tuple(text: str):
    nums = re.findall(r"\d+", text or "")[:3]
    return tuple(int(n) for n in nums) if nums else (0,)


def build_tools(root: str, log=print) -> Dict[str, str]:
    """meson + ninja for the native build.

    Uses the system tools when recent enough; otherwise (e.g. Debian 12 ships meson 1.0.1,
    which rejects options used by ygopro-core) installs meson and ninja with pip into a
    private virtual environment ``<root>/.buildtools`` (no system packages are changed).
    """
    meson, ninja = shutil.which("meson"), shutil.which("ninja")
    if meson and ninja:
        try:
            if _version_tuple(_run([meson, "--version"], timeout=60)) >= MIN_MESON:
                return {"meson": meson, "ninja": ninja}
        except Exception:
            pass
    venv = os.path.join(root, ".buildtools")
    bin_dir = os.path.join(venv, "bin")
    if not os.path.isfile(os.path.join(bin_dir, "meson")):
        log(f"system meson missing or older than {'.'.join(map(str, MIN_MESON))}: installing meson/ninja into {venv}")
        _run([sys.executable, "-m", "venv", venv], timeout=600)
        _run([os.path.join(bin_dir, "python"), "-m", "pip", "install", "-q", "meson>=1.3,<2", "ninja"], timeout=1200)
    return {"meson": os.path.join(bin_dir, "meson"), "ninja": os.path.join(bin_dir, "ninja")}


def latest_commit(repo: str) -> str:
    """Current HEAD of the repository's default branch."""
    out = _run(["git", "ls-remote", repo, "HEAD"], timeout=120).split()
    if not out or not re.match(r"^[0-9a-f]{40}$", out[0]):
        raise RuntimeError(f"cannot resolve HEAD of {repo}")
    return out[0]


def _git_fetch(repo: str, commit: str, dest: str, submodules: bool = False) -> str:
    os.makedirs(dest, exist_ok=True)
    _run(["git", "init", "-q"], cwd=dest)
    _run(["git", "remote", "add", "origin", repo], cwd=dest)
    _run(["git", "fetch", "-q", "--depth", "1", "origin", commit], cwd=dest)
    _run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"], cwd=dest)
    if submodules:
        _run(["git", "submodule", "update", "-q", "--init", "--depth", "1", "--recursive"], cwd=dest)
    sha = _run(["git", "rev-parse", "HEAD"], cwd=dest).strip()
    when = _run(["git", "log", "-1", "--format=%cI"], cwd=dest).strip()
    shutil.rmtree(os.path.join(dest, ".git"), ignore_errors=True)
    return f"{sha} {when}"


class ResourceManager:
    def __init__(self, root: Optional[str] = None):
        self.root = os.path.abspath(root or default_root())
        self.bundles_dir = os.path.join(self.root, "bundles")
        self.state_path = os.path.join(self.root, "state.json")

    # ------------------------------------------------------------ state
    def state(self) -> Dict[str, Any]:
        try:
            with open(self.state_path) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {"current": None, "previous": []}

    def _save_state(self, st: Dict[str, Any]) -> None:
        _atomic_json(self.state_path, st)

    def bundle_dir(self, bundle_id: str) -> str:
        if not re.match(r"^[A-Za-z0-9_.\-]+$", bundle_id or ""):
            raise ValueError("invalid bundle id")
        return os.path.join(self.bundles_dir, bundle_id)

    def manifest(self, bundle_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        bundle_id = bundle_id or self.state().get("current")
        if not bundle_id:
            return None
        try:
            with open(os.path.join(self.bundle_dir(bundle_id), "manifest.json")) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def current_bundle(self) -> Optional[str]:
        bid = self.state().get("current")
        if bid and os.path.isfile(os.path.join(self.bundle_dir(bid), "manifest.json")):
            return self.bundle_dir(bid)
        return None

    def list_bundles(self) -> List[str]:
        if not os.path.isdir(self.bundles_dir):
            return []
        return sorted(d for d in os.listdir(self.bundles_dir)
                      if not d.startswith(".") and os.path.isfile(os.path.join(self.bundles_dir, d, "manifest.json")))

    # ------------------------------------------------------------ install
    def install(self, core: Optional[str] = None, scripts: Optional[str] = None, cdb: Optional[str] = None,
                strings: Optional[str] = None, local_lib: Optional[str] = None, log=print) -> Dict[str, Any]:
        """Build a new bundle from pinned (or given) commits, verify it, then activate it."""
        os.makedirs(self.bundles_dir, exist_ok=True)
        staging = tempfile.mkdtemp(prefix=".staging-", dir=self.bundles_dir)
        st = self.state()
        try:
            pins = {k: dict(v) for k, v in PINNED.items()}
            for key, val in (("core", core), ("scripts", scripts), ("cdb", cdb), ("strings", strings)):
                if val:
                    pins[key]["commit"] = val
            manifest: Dict[str, Any] = {"protocol": PROTOCOL_VERSION, "created": _now(), "components": {}}

            log("fetching engine source")
            src = os.path.join(staging, "src", "ygopro-core")
            rev = _git_fetch(pins["core"]["repo"], pins["core"]["commit"], src, submodules=True)
            manifest["components"]["core"] = {**pins["core"], "resolved": rev}
            os.makedirs(os.path.join(staging, "lib"))
            if local_lib:
                shutil.copy2(local_lib, os.path.join(staging, "lib", "libocgcore.so"))
            else:
                tools = build_tools(self.root, log)
                log("building engine (meson + ninja)")
                build = os.path.join(staging, ".build")
                env_path = os.path.dirname(tools["ninja"]) + os.pathsep + os.environ.get("PATH", "")
                os.environ["PATH"] = env_path  # meson must find the matching ninja
                _run([tools["meson"], "setup", build, "--default-library=shared", "--buildtype=release"], cwd=src)
                _run([tools["ninja"], "-C", build], cwd=src, timeout=3600)
                shutil.copy2(os.path.join(build, "libocgcore.so"), os.path.join(staging, "lib", "libocgcore.so"))
                shutil.rmtree(build, ignore_errors=True)

            log("fetching card scripts")
            rev = _git_fetch(pins["scripts"]["repo"], pins["scripts"]["commit"], os.path.join(staging, "scripts"))
            manifest["components"]["scripts"] = {**pins["scripts"], "resolved": rev}

            log("fetching card databases")
            tmp_cdb = os.path.join(staging, ".cdb-src")
            rev = _git_fetch(pins["cdb"]["repo"], pins["cdb"]["commit"], tmp_cdb)
            os.makedirs(os.path.join(staging, "cdb"))
            files = []
            for name in sorted(os.listdir(tmp_cdb)):
                if any(re.match(p, name) for p in CDB_PATTERNS):
                    shutil.copy2(os.path.join(tmp_cdb, name), os.path.join(staging, "cdb", name))
                    files.append(name)
            shutil.rmtree(tmp_cdb, ignore_errors=True)
            manifest["components"]["cdb"] = {**pins["cdb"], "resolved": rev, "files": files}

            log("fetching system strings")
            tmp_str = os.path.join(staging, ".strings-src")
            try:
                rev = _git_fetch(pins["strings"]["repo"], pins["strings"]["commit"], tmp_str)
                shutil.copy2(os.path.join(tmp_str, "config", "strings.conf"), os.path.join(staging, "strings.conf"))
                manifest["components"]["strings"] = {**pins["strings"], "resolved": rev}
            except Exception as exc:  # strings are cosmetic; the duel works without them
                manifest["components"]["strings"] = {**pins["strings"], "error": str(exc)[:300]}
            finally:
                shutil.rmtree(tmp_str, ignore_errors=True)

            log("verifying bundle")
            manifest["checks"] = verify_bundle(staging)
            if not manifest["checks"]["ok"]:
                raise RuntimeError(f"bundle verification failed: {manifest['checks'].get('error')}")
            core_sha = manifest["components"]["core"]["resolved"].split()[0][:8]
            scripts_sha = manifest["components"]["scripts"]["resolved"].split()[0][:8]
            cdb_sha = manifest["components"]["cdb"]["resolved"].split()[0][:8]
            bundle_id = f"{time.strftime('%Y%m%d-%H%M%S')}-c{core_sha}-s{scripts_sha}-d{cdb_sha}"
            manifest["id"] = bundle_id
            _atomic_json(os.path.join(staging, "manifest.json"), manifest)
            os.rename(staging, self.bundle_dir(bundle_id))
            staging = None
            prev = [b for b in [st.get("current")] + st.get("previous", []) if b and b != bundle_id]
            st.update({"current": bundle_id, "previous": prev[:10], "last_update": _now(), "last_error": None})
            self._save_state(st)
            self.prune()
            log(f"installed {bundle_id}")
            return manifest
        except Exception as exc:
            st["last_error"] = {"at": _now(), "message": str(exc)[:2000]}
            self._save_state(st)
            raise
        finally:
            if staging:
                shutil.rmtree(staging, ignore_errors=True)

    def rollback(self) -> Optional[str]:
        st = self.state()
        prev = [b for b in st.get("previous", []) if os.path.isdir(self.bundle_dir(b))]
        if not prev:
            raise RuntimeError("no previous bundle to roll back to")
        target = prev.pop(0)
        st["previous"] = ([st["current"]] if st.get("current") else []) + prev
        st["current"] = target
        st["last_rollback"] = _now()
        self._save_state(st)
        return target

    def activate(self, bundle_id: str) -> None:
        if not os.path.isfile(os.path.join(self.bundle_dir(bundle_id), "manifest.json")):
            raise RuntimeError("unknown bundle")
        st = self.state()
        if st.get("current") != bundle_id:
            st["previous"] = [b for b in [st.get("current")] + st.get("previous", []) if b and b != bundle_id]
            st["current"] = bundle_id
            self._save_state(st)

    def in_use(self, bundle_id: str) -> List[int]:
        d = os.path.join(self.bundle_dir(bundle_id), ".inuse")
        pids = []
        if os.path.isdir(d):
            for name in os.listdir(d):
                try:
                    pid = int(name)
                except ValueError:
                    continue
                if os.path.exists(f"/proc/{pid}"):
                    pids.append(pid)
                else:
                    try:
                        os.unlink(os.path.join(d, name))
                    except OSError:
                        pass
        return pids

    def prune(self, keep: int = KEEP_BUNDLES) -> List[str]:
        st = self.state()
        protected = {st.get("current")} | set(st.get("previous", [])[: max(0, keep - 1)])
        removed = []
        for bid in self.list_bundles():
            if bid in protected or self.in_use(bid):
                continue
            shutil.rmtree(self.bundle_dir(bid), ignore_errors=True)
            removed.append(bid)
        if removed:
            st["previous"] = [b for b in st.get("previous", []) if b not in removed]
            self._save_state(st)
        return removed

    def status(self) -> Dict[str, Any]:
        st = self.state()
        man = self.manifest()
        return {"installed": man is not None, "state": st, "manifest": man, "bundles": self.list_bundles(),
                "root": self.root}


# ---------------------------------------------------------------- loading
def bundle_paths(bundle_dir: str, script_set: str = "official") -> Dict[str, Any]:
    scripts_root = os.path.join(bundle_dir, "scripts")
    subdirs = SCRIPT_SETS.get(script_set, SCRIPT_SETS["official"])
    dirs = [os.path.join(scripts_root, d) if d else scripts_root for d in subdirs]
    cdb_dir = os.path.join(bundle_dir, "cdb")
    cdbs = []
    if os.path.isdir(cdb_dir):
        names = sorted(os.listdir(cdb_dir))
        # cards.cdb first, deltas afterwards (later files win)
        names.sort(key=lambda n: (n != "cards.cdb", n))
        cdbs = [os.path.join(cdb_dir, n) for n in names if n.endswith(".cdb")]
        if script_set != "goat":
            cdbs = [p for p in cdbs if not os.path.basename(p).startswith("goat-")]
    return {"lib": os.path.join(bundle_dir, "lib", "libocgcore.so"), "scripts": dirs, "cdbs": cdbs,
            "strings": os.path.join(bundle_dir, "strings.conf")}


def load_system_strings(path: str) -> Dict[int, str]:
    out: Dict[int, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("!system "):
                    parts = line.rstrip("\n").split(" ", 2)
                    if len(parts) == 3 and parts[1].isdigit():
                        out[int(parts[1])] = parts[2]
    except OSError:
        pass
    return out


def needs_script(rec) -> bool:
    if rec.type & K.TYPE_TOKEN:
        return False
    if rec.type & K.TYPE_MONSTER and rec.type & K.TYPE_NORMAL and not rec.type & K.TYPE_PENDULUM:
        return False
    return True


def script_code(rec) -> int:
    if rec.alias and abs(rec.alias - rec.code) < 10:
        return rec.alias
    return rec.code


def coverage(bundle_dir: str, script_set: str = "official") -> Dict[str, Any]:
    """Count playable cards: card data present and, where required, a script."""
    from .native import CardDatabase, ScriptStore
    paths = bundle_paths(bundle_dir, script_set)
    db = CardDatabase(paths["cdbs"])
    store = ScriptStore(paths["scripts"])
    total = playable = 0
    missing: List[int] = []
    try:
        for rec in db.iter_all():
            if rec.type & K.TYPE_SKILL or rec.ot & 0x200:   # skills / Rush cards are out of scope
                continue
            total += 1
            if not needs_script(rec) or store.find(f"c{script_code(rec)}.lua"):
                playable += 1
            else:
                missing.append(rec.code)
    finally:
        db.close()
    return {"cards": total, "playable": playable, "missing_scripts": len(missing), "missing_sample": missing[:50]}


SMOKE_POT_OF_GREED = 55144522


def verify_bundle(bundle_dir: str) -> Dict[str, Any]:
    """Load the engine and run a deterministic smoke duel (Pot of Greed must draw 2)."""
    from .duel import DuelRunner
    from .native import CardDatabase, ScriptStore, library_version, load_library
    result: Dict[str, Any] = {"ok": False, "at": _now()}
    try:
        t0 = time.perf_counter()
        paths = bundle_paths(bundle_dir)
        lib = load_library(paths["lib"])
        result["engine_api"] = "%d.%d" % library_version(lib)
        db = CardDatabase(paths["cdbs"])
        store = ScriptStore(paths["scripts"])
        deck = [SMOKE_POT_OF_GREED] * 40
        cfg = {"seed": [1, 2, 3, 4], "flags": K.DUEL_MODE_MR5, "lp": 8000, "hand": 5, "draw": 1,
               "decks": [{"main": deck, "extra": []}, {"main": [89631139] * 40, "extra": []}]}
        runner = DuelRunner(lib, db, store, cfg)
        try:
            runner.advance()
            # Turn 1, player 0 main phase: activate Pot of Greed if it is in hand
            p = runner.prompt
            drew = None
            if p and p["type"] == "idle":
                for i, a in enumerate(p["activatable"]):
                    if a["code"] == SMOKE_POT_OF_GREED:
                        before = len(runner.snapshot()["players"][0]["hand"])
                        runner.respond(p["seq"], {"action": "activate", "index": i})
                        # answer zone / chain / yes-no prompts until control returns to an idle prompt
                        guard = 0
                        while runner.prompt and runner.prompt["type"] != "idle" and guard < 20:
                            q = runner.prompt
                            if q["type"] in ("select_place", "select_disfield"):
                                runner.respond(q["seq"], {"places": q["places"][: max(1, q["count"])]})
                            elif q["type"] == "select_chain":
                                runner.respond(q["seq"], {"pass": True} if not q["forced"] else {"index": 0})
                            elif q["type"] in ("effect_yn", "yes_no"):
                                runner.respond(q["seq"], {"yes": True})
                            else:
                                break
                            guard += 1
                        drew = len(runner.snapshot()["players"][0]["hand"]) - before
                        break
            result["pot_of_greed_hand_delta"] = drew
            result["script_errors"] = runner.diagnostics[:5]
        finally:
            runner.close()
            db.close()
        result["smoke_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        result["coverage"] = coverage(bundle_dir)
        # Pot of Greed in hand: hand goes 6 -> 5 (activated) -> 7 (+2) => delta +1
        if drew is None:
            result["error"] = "Pot of Greed was not activatable in the smoke duel"
        elif drew != 1:
            result["error"] = f"Pot of Greed hand delta {drew} != 1"
        elif result["script_errors"]:
            result["error"] = "script errors during smoke duel"
        else:
            result["ok"] = True
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m duel_service.resources")
    ap.add_argument("command", choices=["install", "status", "verify", "rollback", "prune", "coverage"])
    ap.add_argument("--root")
    ap.add_argument("--core")
    ap.add_argument("--scripts")
    ap.add_argument("--cdb")
    ap.add_argument("--strings")
    ap.add_argument("--local-lib", help="use an already built libocgcore.so (development)")
    ap.add_argument("--latest", action="store_true",
                    help="use the newest upstream commits instead of the pinned, tested ones (validated before use)")
    args = ap.parse_args(argv)
    rm = ResourceManager(args.root)
    if args.command == "install":
        if args.latest:
            args.core = args.core or latest_commit(PINNED["core"]["repo"])
            args.scripts = args.scripts or latest_commit(PINNED["scripts"]["repo"])
            args.cdb = args.cdb or latest_commit(PINNED["cdb"]["repo"])
            args.strings = args.strings or latest_commit(PINNED["strings"]["repo"])
        man = rm.install(args.core, args.scripts, args.cdb, args.strings, local_lib=args.local_lib)
        print(json.dumps({"id": man["id"], "checks": man["checks"]}, indent=1))
    elif args.command == "status":
        print(json.dumps(rm.status(), indent=1))
    elif args.command == "verify":
        bd = rm.current_bundle()
        if not bd:
            print("no bundle installed", file=sys.stderr)
            return 2
        res = verify_bundle(bd)
        print(json.dumps(res, indent=1))
        return 0 if res["ok"] else 1
    elif args.command == "coverage":
        bd = rm.current_bundle()
        print(json.dumps(coverage(bd) if bd else {}, indent=1))
    elif args.command == "rollback":
        print(rm.rollback())
    elif args.command == "prune":
        print(rm.prune())
    return 0


if __name__ == "__main__":
    sys.exit(main())
