"""Completed duel summaries and replay records, kept per account (multi-user, fork): a duel is in the history of the account
that started it (the host of a room). The taken-over account keeps ``data/duels``."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from typing import Any, Dict, List, Optional

_LOCK = threading.Lock()


_CURRENT = object()


def history_dir(user_id: Any = _CURRENT) -> str:
    """The duel history of an account (by default the current one)."""
    from src.core import user_scope

    root = user_scope.current_root() if user_id is _CURRENT else user_scope.user_root(user_id)
    base = os.environ.get("OPENYUGI_DUEL_HISTORY_DIR")
    if root == user_scope.DATA_ROOT:
        return base or os.path.join(os.getcwd(), "data", "duels")
    return os.path.join(base, "users", os.path.basename(root)) if base else os.path.join(os.path.abspath(root), "duels")


def _path(name: str, user_id: Any = _CURRENT) -> str:
    return os.path.join(history_dir(user_id), name)


def record_duel(summary: Dict[str, Any], replay: Optional[Dict[str, Any]] = None, owner: Any = _CURRENT) -> None:
    """Append a summary line; store the replay (contains full deck lists) separately. ``owner``: the account whose history
    it is (an account id, None for the taken-over account); by default the current one."""
    os.makedirs(history_dir(owner), exist_ok=True)
    _path_of = lambda name: _path(name, owner)  # noqa: E731
    with _LOCK:
        with open(_path_of("history.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(summary, separators=(",", ":"), sort_keys=True) + "\n")
        if replay is not None and re.match(r"^[A-Za-z0-9_\-]+$", summary.get("id", "")):
            os.makedirs(_path_of("replays"), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=_path_of("replays"), prefix=".tmp-")
            with os.fdopen(fd, "w") as fh:
                json.dump(replay, fh)
            os.replace(tmp, _path_of(os.path.join("replays", f"{summary['id']}.json")))


def list_duels(limit: int = 200) -> List[Dict[str, Any]]:
    try:
        with open(_path("history.jsonl"), encoding="utf-8") as fh:
            lines = fh.readlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def load_replay(duel_id: str) -> Optional[Dict[str, Any]]:
    if not re.match(r"^[A-Za-z0-9_\-]+$", duel_id or ""):
        return None
    try:
        with open(_path(os.path.join("replays", f"{duel_id}.json"))) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None
