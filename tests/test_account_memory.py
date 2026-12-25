"""Services of accounts nobody uses leave memory, all of an account's together (multi-user, fork; docs/Memory.md)."""

import json
import threading
import time

import pytest

from src.api import common
from src.core import persistence as persistence_module
from src.core import user_scope
from src.core.changelog_manager import changelog_manager
from src.core.persistence import persistence
from src.services import account_memory, scanning
from src.services.operations import operations
from tests.api_coverage_helpers import CARDS
from tests.web_helpers import WEB, server  # noqa: F401  (fixture)

A, B, C = (user_scope.user_root(c * 32) for c in "abc")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def fresh(tmp_path, monkeypatch, request):
    monkeypatch.chdir(tmp_path)
    user_scope.forget_instances()
    request.addfinalizer(user_scope.forget_instances)
    clock = Clock()
    monkeypatch.setattr(user_scope, "_clock", clock)
    return clock


def made(root):
    return {name: scoped.for_root(root) for name, scoped in (("persistence", persistence), ("operations", operations),
                                                              ("changelog", changelog_manager))}


def test_an_account_is_released_by_every_service_together_and_made_again_from_its_files(fresh):
    first = made(A)
    other = made(B)
    assert user_scope.accounts_in_memory() == [A, B]
    assert user_scope.release(A)
    assert user_scope.accounts_in_memory() == [B]
    for scoped in (persistence, operations, changelog_manager):
        assert A not in user_scope.instances_of(scoped)
    again = made(A)
    assert all(again[name] is not first[name] for name in first)
    assert all(made(B)[name] is other[name] for name in other)  # the other account kept its own
    # The new operations work on the new persistence of the same account, never on one that was released.
    assert again["operations"].store is again["persistence"]
    assert again["operations"].changelog is again["changelog"]


def test_more_accounts_than_kept_never_leave_two_services_for_one_account(fresh, monkeypatch):
    """Before: every service dropped its oldest instance by itself, so an account's operations could keep a
    persistence that a newer instance had replaced. Now an account goes as a whole, at the end of a request."""
    monkeypatch.setattr(user_scope, "ACCOUNTS_KEPT", 2)
    roots = [user_scope.user_root(f"{n:032x}") for n in range(1, 7)]
    for _ in range(3):
        for root in roots:
            with user_scope.serving(root.rsplit("/", 1)[-1]):
                ops = operations.for_root(root)
                assert ops.store is persistence.for_root(root)
                fresh.now += 1
    assert len(user_scope.accounts_in_memory()) <= 2


def test_only_accounts_nobody_used_for_the_idle_time_go(fresh):
    made(A)
    fresh.now += 100
    made(B)
    fresh.now += user_scope.IDLE_SECONDS - 50  # A: idle longer than the time, B: not yet
    assert user_scope.release_idle() == [A]
    assert user_scope.accounts_in_memory() == [B]


def test_an_account_with_a_request_running_stays_and_the_next_one_waits_for_a_release(fresh):
    made(A)
    root = user_scope.begin("a" * 32)
    fresh.now += user_scope.IDLE_SECONDS * 2
    assert user_scope.release_idle() == []  # a request runs for it
    user_scope.end(root)
    # A request that comes while the account is being released waits until it has ended, then gets new services.
    entered, release_may_go = threading.Event(), threading.Event()

    def slow_hook(instance):
        entered.set()
        release_may_go.wait(5)

    user_scope.on_release(slow_hook)
    try:
        releasing = threading.Thread(target=user_scope.release, args=(A,))
        releasing.start()
        assert entered.wait(5)
        assert user_scope.begin("a" * 32, wait=False) is None  # the middleware waits in a thread then
        waited = []
        waiting = threading.Thread(target=lambda: waited.append(user_scope.begin("a" * 32)))
        waiting.start()
        time.sleep(0.2)
        assert not waited
        release_may_go.set()
        releasing.join(5)
        waiting.join(5)
        assert waited == [A]
        user_scope.end(A)
    finally:
        user_scope._release_hooks.remove(slow_hook)


def test_a_busy_account_stays_and_a_check_that_fails_keeps_it(fresh):
    made(A)
    busy = {A}
    user_scope.busy_when(lambda root: root in busy)
    user_scope.busy_when(lambda root: root == B and 1 / 0)
    try:
        made(B)
        fresh.now += user_scope.IDLE_SECONDS * 2
        assert user_scope.release_idle() == []
        busy.clear()
        assert user_scope.release_idle() == [A]
        assert user_scope.accounts_in_memory() == [B]
    finally:
        del user_scope._busy_checks[-2:]


def test_the_taken_over_account_is_never_released(fresh):
    base = persistence.for_root(user_scope.DATA_ROOT)
    fresh.now += user_scope.IDLE_SECONDS * 2
    assert not user_scope.release(user_scope.DATA_ROOT)
    assert persistence.for_root(user_scope.DATA_ROOT) is base


def test_a_scan_session_with_pictures_to_read_stays_and_a_released_one_stops(fresh, monkeypatch):
    session = scanning.scan_session.for_root(A)
    stopped = []
    monkeypatch.setattr(session, "stop", lambda: stopped.append(A))
    monkeypatch.setattr(session, "has_work", lambda: True)
    fresh.now += user_scope.IDLE_SECONDS * 2
    assert user_scope.release_idle() == []
    monkeypatch.setattr(session, "has_work", lambda: False)
    assert user_scope.release_idle() == [A]
    assert stopped == [A]
    assert scanning.scan_session.for_root(A) is not session


@pytest.fixture
def accounts(server, tmp_path, monkeypatch, request):  # noqa: F811
    monkeypatch.chdir(tmp_path)
    user_scope.forget_instances()
    request.addfinalizer(user_scope.forget_instances)
    monkeypatch.setattr(common, "persistence", persistence_module.persistence)

    async def catalog(language: str = "en"):
        return CARDS

    monkeypatch.setattr(common.ygo_service, "load_card_database", catalog)
    admin = server.browser()
    clients = []
    for n in range(4):
        name = f"user{n}"
        admin.post("/api/v1/users", json={"username": name, "password": f"{name}-password"}, headers=WEB)
        client = server.browser(signed_in=False)
        assert client.post("/api/v1/session", json={"username": name, "password": f"{name}-password"}, headers=WEB).status_code == 200
        clients.append(client)
    return clients


def test_over_http_released_accounts_keep_their_data_and_get_it_back(accounts, monkeypatch):
    monkeypatch.setattr(user_scope, "ACCOUNTS_KEPT", 2)
    for n, client in enumerate(accounts):
        assert client.post("/api/v1/collections", json={"name": f"Binder {n}"}, headers=WEB).status_code == 201
    assert len(user_scope.accounts_in_memory()) <= 2  # the others were released at the end of their requests
    for n, client in enumerate(accounts):
        listed = json.dumps(client.get("/api/v1/collections").json())
        assert f"Binder {n}" in listed and not any(f"Binder {m}" in listed for m in range(4) if m != n)
    released = account_memory.sweep()  # nobody is idle long enough: only what is beyond the limit
    assert len(user_scope.accounts_in_memory()) <= 2 and isinstance(released, list)


def test_other_accounts_using_one_service_never_replace_an_instance_another_service_holds(fresh, monkeypatch):
    """The case of the old per-service limit: an account's operations were kept while two other accounts' reads pushed
    its persistence out, and the next request got a second persistence for the same files."""
    monkeypatch.setattr(user_scope, "ACCOUNTS_KEPT", 2)
    ops = operations.for_root(A)
    persistence.for_root(B)
    persistence.for_root(C)
    assert ops.store is persistence.for_root(A)
    user_scope.release_beyond_limit()
    for root in (A, B, C):
        assert operations.for_root(root).store is persistence.for_root(root)
