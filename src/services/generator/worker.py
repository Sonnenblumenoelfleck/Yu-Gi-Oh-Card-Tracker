"""Deck generator worker process.

    python -m src.services.generator.worker   (request JSON on stdin)

Writes progress lines ``{"progress": stage, "fraction": f, "message": m}`` and finally one
``{"result": ...}`` (or ``{"error": ...}``) line to stdout. SIGTERM / SIGINT request a
cooperative cancellation; the parent kills the process if it does not stop in time.
The parent applies an address-space limit and a lower CPU priority before exec.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
import traceback

_cancel = False


def _on_signal(signum, frame):  # pragma: no cover - signal handler
    global _cancel
    _cancel = True


def _parent_death_signal() -> None:
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(1, signal.SIGTERM)       # PR_SET_PDEATHSIG
    except Exception:
        pass


def _peak_rss_mb():
    """Peak resident memory of *this* program (VmHWM is reset at exec, unlike ru_maxrss after fork)."""
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmHWM:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    return None


def main() -> int:
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    _parent_death_signal()
    out = sys.stdout

    def emit(obj) -> None:
        out.write(json.dumps(obj, separators=(",", ":")) + "\n")
        out.flush()

    try:
        req = json.loads(sys.stdin.read() or "{}")
        from src.services.advisor.index import AdvisorIndex
        from src.services.generator import engine
        t0 = time.perf_counter()
        ix = AdvisorIndex.load(req["index_path"])
        load_s = time.perf_counter() - t0

        def progress(stage, frac, msg=""):
            emit({"progress": stage, "fraction": round(float(frac), 3), "message": msg})

        def cancel() -> bool:
            return _cancel

        op = req.get("op", "generate")
        if op == "analyze":
            res = engine.analyze(ix, req, progress, cancel)["analysis"]
        elif op == "upgrade":
            res = engine.upgrade(ix, req, req["deck"], cancel)
        else:
            res = engine.generate(ix, req, progress, cancel)
        if isinstance(res, dict):
            res.setdefault("timings", {})
            if isinstance(res["timings"], dict):
                res["timings"]["index_load_s"] = round(load_s, 3)
            res["peak_rss_mb"] = _peak_rss_mb()
        emit({"cancelled": True} if _cancel else {"result": res})
        return 0
    except Exception as exc:  # report, never hang
        emit({"error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-2000:]})
        return 1


if __name__ == "__main__":
    sys.exit(main())
