"""Out-of-process execution of data update jobs.

Downloading and merging the card databases temporarily needs several hundred
MB of Python objects. CPython keeps most of that heap after the objects are
freed (fragmentation), so running updates inside the long-lived server would
leave it permanently ~1 GB large. The server therefore runs update jobs in this
short-lived worker process, which writes the results to ``data/`` (atomic
replacements, backups, source state, merge reports, Cardmarket mapping). The
server holds the update lock while the worker runs and reloads the files
afterwards.

Usage (cwd = the OpenYuGi working directory that contains ``data/``)::

    python -m src.services.update_worker card-db en de
    python -m src.services.update_worker prices [--force-mapping]

When started manually it takes the same file lock as the server and exits with
an error if an update is already running.

Progress is written to stdout as ``PROGRESS <0..1> <message>`` lines; the
final line is ``RESULT <json>``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys


class _HeldByParentLock:
    """The parent process already holds the update lock for this job."""

    locked = False

    @contextlib.contextmanager
    def acquire(self, holder: str, blocking: bool = False):
        yield True


def _progress(value: float, message: str) -> None:
    print(f"PROGRESS {value:.4f} {message}", flush=True)


async def _main(argv) -> dict:
    from src.services import data_services as ds

    import os

    ds.install()
    if os.environ.get("OPENYUGI_WORKER_PARENT_LOCK") == "1":
        # Spawned by the server, which holds the update lock for this job.
        ds.update_manager.lock = _HeldByParentLock()
    # else: started manually -> the regular in-process + file lock applies, so a
    # manual run can never overlap with an update of a running service.
    ds.update_manager.use_worker = False
    command = argv[0]
    if command == "card-db":
        languages = argv[1:] or None
        if languages and len(languages) == 1:
            return await ds.update_manager.update_card_database(languages[0], _progress)
        return await ds.update_manager.update_all_languages(_progress, languages=languages)
    if command == "prices":
        return await ds.update_manager.update_prices(_progress, force_mapping="--force-mapping" in argv)
    raise SystemExit(f"unknown command {command}")


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s - worker - %(levelname)s - %(message)s")
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        result = asyncio.run(_main(argv))
    except Exception as exc:  # reported to the parent, which raises it to the UI
        print("RESULT " + json.dumps({"ok": False, "error": str(exc), "worker_failed": True}, default=str), flush=True)
        return 1
    print("RESULT " + json.dumps(result, default=str), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
