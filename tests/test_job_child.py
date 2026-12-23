"""Update jobs in a child process: progress, results, a source's back-off, stopping, and a real child run."""

import asyncio
import json
import os
import sys
from datetime import datetime, timezone

import pytest

from src.services import job_child
from src.services.sources import SourceError


REAL_EXEC = asyncio.create_subprocess_exec


def fake_child(monkeypatch, script):
    real = REAL_EXEC

    async def spawn(*args, **kwargs):
        return await real(sys.executable, "-c", script, stdout=kwargs["stdout"], stderr=kwargs["stderr"])

    monkeypatch.setattr(job_child.asyncio, "create_subprocess_exec", spawn)


def run(job, progress=None):
    return asyncio.run(job(progress or (lambda _text: None)))


def test_progress_and_result_come_back(monkeypatch):
    fake_child(monkeypatch, "import json\nprint(json.dumps({'progress': 'half'}))\nprint(json.dumps({'result': {'n': 3}}))")
    seen = []
    assert run(job_child.in_child("values", None), seen.append) == {"n": 3} and seen == ["half"]


def test_a_sources_back_off_is_kept(monkeypatch):
    fake_child(monkeypatch, "import json\nprint(json.dumps({'error': 'x', 'source': 'tcgcsv', 'message': 'busy (HTTP 503)',"
                            " 'retry_at': '2026-12-24T10:00:00Z'}))")
    with pytest.raises(SourceError) as caught:
        run(job_child.in_child("prices_tcgplayer", None))
    assert caught.value.source == "tcgcsv" and caught.value.retry_at == datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    assert str(caught.value) == "TCGCSV: busy (HTTP 503)"  # the title is not doubled


def test_a_failure_becomes_the_jobs_failure(monkeypatch):
    fake_child(monkeypatch, "import json\nprint(json.dumps({'error': 'ValueError: broken'}))")
    with pytest.raises(RuntimeError, match="broken"):
        run(job_child.in_child("values", None))
    fake_child(monkeypatch, "import sys\nsys.exit(9)")
    with pytest.raises(RuntimeError, match="code 9"):
        run(job_child.in_child("values", None))


def test_stopping_the_app_stops_the_child_at_its_next_safe_point(monkeypatch):
    fake_child(monkeypatch, "import json, signal, sys, time\n"
                            "signal.signal(signal.SIGTERM, lambda *a: (print(json.dumps({'stopped': True}), flush=True), sys.exit(3)))\n"
                            "print(json.dumps({'progress': 'working'}), flush=True)\ntime.sleep(60)")
    seen = []

    async def go():
        task = asyncio.ensure_future(job_child.in_child("values", None)(seen.append))
        while not seen:
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    started = asyncio.get_event_loop_policy().new_event_loop()
    started.run_until_complete(go())
    started.close()
    assert seen == ["working"]


def test_switched_off_runs_in_the_process(monkeypatch):
    monkeypatch.setenv("OPENYUGI_JOBS_IN_PROCESS", "1")

    async def local(progress):
        progress("here")
        return {"local": True}

    seen = []
    assert run(job_child.in_child("values", local), seen.append) == {"local": True} and seen == ["here"]


def test_only_file_jobs_are_isolated():
    from src.services import updates

    isolated = {key for key, job in updates.update_scheduler.jobs.items() if job.run.__qualname__.startswith("in_child")}
    assert isolated == set(job_child.CHILD_JOBS) & set(updates.update_scheduler.jobs)
    assert "catalog" not in isolated and "set_lists" not in isolated  # they change the loaded card database


def test_a_real_child_runs_a_job_in_the_servers_data_folder(tmp_path, monkeypatch):
    """The child works where the server works (its data folder is relative to the working directory)."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENYUGI_AUTO_UPDATES", "on")
    result = run(job_child.in_child("thin_prices", None))
    assert isinstance(result, dict)
    assert not os.path.exists(os.path.join(job_child.REPO_ROOT, "data", "prices", "thinned_test_marker"))
    assert json.dumps(result)
