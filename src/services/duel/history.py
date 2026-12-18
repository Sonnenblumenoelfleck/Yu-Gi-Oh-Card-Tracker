"""Completed duel summaries and replay records (server-side, admin-only)."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from typing import Any, Dict, List, Optional

_LOCK = threading.Lock()


def history_dir() -> str:
    return os.environ.get("OPENYUGI_DUEL_HISTORY_DIR") or os.path.join(os.getcwd(), "data", "duels")


def _path(name: str) -> str:
    return os.path.join(history_dir(), name)


def record_duel(summary: Dict[str, Any], replay: Optional[Dict[str, Any]] = None) -> None:
    """Append a summary line; store the replay (contains full deck lists) separately."""
    os.makedirs(history_dir(), exist_ok=True)
    with _LOCK:
        with open(_path("history.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(summary, separators=(",", ":"), sort_keys=True) + "\n")
        if replay is not None and re.match(r"^[A-Za-z0-9_\-]+$", summary.get("id", "")):
            os.makedirs(_path("replays"), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=_path("replays"), prefix=".tmp-")
            with os.fdopen(fd, "w") as fh:
                json.dump(replay, fh)
            os.replace(tmp, _path(os.path.join("replays", f"{summary['id']}.json")))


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
