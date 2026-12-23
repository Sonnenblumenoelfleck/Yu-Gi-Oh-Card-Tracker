"""Run one job of the update scheduler in a child process, so that its memory goes back to the system when it ends.

Price collection, building the day's values or reading marketplace lists need several hundred MB while they run.
In the server process that memory stays reserved afterwards (Python and glibc keep freed heap pages), so a few
update rounds left a 2 vCPU / 4 GB container with several GB in use. A child process that exits returns all of it.

    python -m src.services.job_child <job key> <correlation id>

The child builds the same services as the app (``src.services.updates``, no NiceGUI), runs the job's own ``run`` and
writes JSON lines to stdout: ``{"progress": ...}``, finally ``{"result": ...}`` or ``{"error": ..., ...}``.

* Stopping keeps the scheduler's rule: SIGTERM cancels the job like the app's stop does, so it ends at its next
  ``check`` and never between a write and its history entry.
* A source's back-off is passed on (``SourceError`` with ``retry_at``), so the scheduler waits as before.
* Only jobs that work with files go here. The catalog jobs change the server's loaded card database and stay in it.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
from typing import Any, Awaitable, Callable, Dict, Optional

CHILD_ENV = "OPENYUGI_JOB_CHILD"
# Jobs that only read and write files (their results reach the server through file stamps).
CHILD_JOBS = ("prices_cardmarket", "prices_tcgplayer", "products_tcgplayer", "links_tcgtracking", "values", "thin_prices")
STOP_GRACE = 25.0  # seconds a child gets after SIGTERM before it is killed (the scheduler waits 30)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def enabled() -> bool:
    """Off with OPENYUGI_JOBS_IN_PROCESS=1 (for debugging), and inside a child itself."""
    return os.environ.get("OPENYUGI_JOBS_IN_PROCESS", "").lower() not in ("1", "true", "yes") \
        and not os.environ.get(CHILD_ENV)


def _say(**message: Any) -> None:
    sys.stdout.write(json.dumps(message, default=str) + "\n")
    sys.stdout.flush()


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    key = argv[0]
    correlation = argv[1] if len(argv) > 1 else None
    os.environ[CHILD_ENV] = "1"
    from src.core.actor_context import Actor, acting_as
    from src.core.audit import audit
    from src.services import memory_budget, updates
    from src.services.sources import SourceError, iso

    memory_budget.configure_allocator()
    job = updates.update_scheduler.jobs[key]

    async def go() -> Dict[str, Any]:
        task = asyncio.current_task()
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
        actor = Actor(kind="system", name="automatic updates", source="system")
        with acting_as(actor), audit.batch(job.title, source="system", correlation_id=correlation):
            return await job.run(lambda text: _say(progress=text)) or {}

    try:
        _say(result=asyncio.run(go()))
        return 0
    except asyncio.CancelledError:
        _say(stopped=True)
        return 3
    except SourceError as exc:
        from src.services.sources import SOURCES

        text = str(exc)
        title = SOURCES[exc.source].title + ": " if exc.source in SOURCES else exc.source + ": "
        _say(error=text, source=exc.source, message=text[len(title):] if text.startswith(title) else text,
             retry_at=iso(exc.retry_at) if exc.retry_at else None)
        return 2
    except Exception as exc:  # the parent turns it into the job's failure
        import traceback

        _say(error=f"{type(exc).__name__}: {exc}"[:500], trace=traceback.format_exc()[-2000:])
        return 1
    finally:
        try:
            audit.stop_retry_worker()
        except Exception:
            pass


def in_child(key: str, local_run: Callable[..., Awaitable[Optional[Dict[str, Any]]]]) -> Callable[..., Awaitable[Any]]:
    """The job's ``run`` for the scheduler: the same work, in a child process (unless switched off)."""

    async def run(progress: Callable[[str], None]) -> Optional[Dict[str, Any]]:
        if not enabled():
            return await local_run(progress)
        from src.services.child_env import child_env
        from src.services.sources import SourceError, parse_iso

        import uuid

        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "src.services.job_child", key, str(uuid.uuid4()),
            cwd=os.getcwd(),  # the data folder is relative to the server's working directory, not the program's
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=child_env(PYTHONPATH=REPO_ROOT),
            limit=16 * 1024 * 1024)
        last: Dict[str, Any] = {}
        errors = asyncio.ensure_future(proc.stderr.read())
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if "progress" in message:
                    progress(str(message["progress"]))
                else:
                    last = message
            await proc.wait()
        except asyncio.CancelledError:  # the app stops: the child ends at its next safe point
            if proc.returncode is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    await asyncio.wait_for(proc.wait(), STOP_GRACE)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
            raise
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        stderr = (await errors).decode("utf-8", "replace")[-1500:]
        if "result" in last:
            return last["result"]
        if last.get("source"):
            retry = parse_iso(last.get("retry_at")) if last.get("retry_at") else None
            raise SourceError(last["source"], last.get("message") or last.get("error") or "failed", retry)
        if last.get("stopped"):
            raise asyncio.CancelledError()
        raise RuntimeError(last.get("error") or f"the job's process ended with code {proc.returncode}: {stderr[-300:]}")

    return run


def isolate(jobs: list) -> list:
    """The scheduler's jobs, those in CHILD_JOBS running in a child process."""
    from dataclasses import replace

    return [replace(job, run=in_child(job.key, job.run)) if job.key in CHILD_JOBS else job for job in jobs]


if __name__ == "__main__":
    sys.exit(main())

