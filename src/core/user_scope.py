"""Whose data an operation works on (multi-user, fork; docs/MultiUser.md).

Every account has a data folder of its own. The account taken over from the single-user installation keeps the
original layout, ``data/`` itself: nothing of an existing installation moves. Every other account has
``data/users/<account id>/`` with the same layout below it. Shared data (card databases, pictures, prices, indexes, the
duel engine) stays in ``data/`` for everybody and is never reached through this module.

The account comes from the actor of the operation (``actor_context``): the middleware sets it for every request, and it
follows into threads. Code without an account (the command line, jobs started by the server itself) works on the
taken-over account's data, as the single-user version did; a job for every account names each one (``acting_as``).

A folder is named by the account's immutable id only, checked to be 32 hexadecimal characters, so no name a person
types can ever lead outside ``data/users/``.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import weakref
from contextlib import contextmanager
from collections import OrderedDict
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Set

from src.core.actor_context import Actor, acting_as, get_current_actor

DATA_ROOT = "data"
USERS_DIR = os.path.join(DATA_ROOT, "users")
_ID = re.compile(r"^[0-9a-f]{32}$")
_owner_lookup: Optional[Callable[[], Optional[str]]] = None
_every: "weakref.WeakSet[UserScoped]" = weakref.WeakSet()


def _number(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


# Accounts whose services stay in memory (docs/Memory.md): beyond so many, the one used longest ago goes; one that
# nobody used for IDLE_SECONDS goes too. The taken-over account's services always stay.
ACCOUNTS_KEPT = max(2, int(_number("OPENYUGI_ACCOUNTS_IN_MEMORY", 16)))
IDLE_SECONDS = max(60.0, _number("OPENYUGI_ACCOUNT_IDLE_MINUTES", 30) * 60)
_accounts = threading.Condition()  # guards the four below; never held while a service's lock is taken
_used: "OrderedDict[str, float]" = OrderedDict()  # account folder -> when it was last used, the longest ago first
_serving: Dict[str, int] = {}  # account folder -> requests that run for it
_releasing: Set[str] = set()
_busy_checks: List[Callable[[str], bool]] = []
_release_hooks: List[Callable[[Any], None]] = []
_clock: Callable[[], float] = time.monotonic


def set_owner_lookup(lookup: Callable[[], Optional[str]]) -> None:
    """How to find the taken-over account (``users.owner_of_old_keys``); set by ``src.services.users``."""
    global _owner_lookup
    _owner_lookup = lookup


def owner_id() -> Optional[str]:
    return _owner_lookup() if _owner_lookup else None


def current_user_id() -> Optional[str]:
    """The account of the operation; without one, the taken-over account."""
    return get_current_actor().user_id or owner_id()


def user_root(user_id: Optional[str]) -> str:
    """The data folder of an account. Refuses an id that is not one."""
    if user_id is None or user_id == owner_id():
        return DATA_ROOT
    if not isinstance(user_id, str) or not _ID.match(user_id):
        raise ValueError("Not an account id")
    return os.path.join(USERS_DIR, user_id)


def current_root() -> str:
    return user_root(current_user_id())


def _built_as(root: str, factory: Callable[[str], Any]) -> Any:
    """Make an account's instance in that account's context, whatever request asks first: a constructor that registers
    something through another ``UserScoped`` then reaches the same account."""
    user_id = None if root == DATA_ROOT else os.path.basename(root)
    with acting_as(Actor(kind="system", name="system", source="system", user_id=user_id)):
        return factory(root)


class UserScoped:
    """Stands for one service per account: every attribute and call goes to the instance of the current account.

    ``factory(root)`` makes the instance of the account whose data folder is ``root``. ``shared`` names attributes that
    every instance shares with the first one (listener lists, for example), so that code registering a listener once
    at the start reaches every account. Which accounts' instances are kept is decided for all services together
    (:func:`release`), never for one alone: the instances of an account refer to each other (its operations to its
    persistence), and one made again beside an old one would be a second service for the same files.
    """

    def __init__(self, factory: Callable[[str], Any], shared: Iterable[str] = ()) -> None:
        object.__setattr__(self, "_factory", factory)
        object.__setattr__(self, "_shared", tuple(shared))
        object.__setattr__(self, "_lock", threading.RLock())
        object.__setattr__(self, "_base", None)
        object.__setattr__(self, "_instances", OrderedDict())
        _every.add(self)

    def _base_instance(self) -> Any:
        base = object.__getattribute__(self, "_base")
        if base is None:
            with object.__getattribute__(self, "_lock"):
                base = object.__getattribute__(self, "_base")
                if base is None:
                    base = _built_as(DATA_ROOT, object.__getattribute__(self, "_factory"))
                    object.__setattr__(self, "_base", base)
        return base

    def for_root(self, root: str) -> Any:
        """The instance of the account whose data folder is ``root``."""
        base = self._base_instance()
        if root == DATA_ROOT:
            return base
        instances: "OrderedDict[str, Any]" = object.__getattribute__(self, "_instances")
        with object.__getattribute__(self, "_lock"):
            found = instances.get(root)
            if found is None:
                found = _built_as(root, object.__getattribute__(self, "_factory"))
                for name in object.__getattribute__(self, "_shared"):
                    setattr(found, name, getattr(base, name))
                instances[root] = found
        _touch(root)
        return found

    def current(self) -> Any:
        return self.for_root(current_root())

    def __getattr__(self, name: str) -> Any:
        return getattr(self.current(), name)

    @property  # type: ignore[misc]
    def __dict__(self) -> Dict[str, Any]:  # what tools that read an object's attributes (pytest's monkeypatch) see
        return vars(self.current())

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.current(), name, value)

    def __delattr__(self, name: str) -> None:
        delattr(self.current(), name)

    def __repr__(self) -> str:
        return f"<UserScoped {self.current()!r}>"


def forget_instances() -> None:
    """Every ``UserScoped`` makes its instances again (tests that change the working directory or the accounts)."""
    for scoped in list(_every):
        with object.__getattribute__(scoped, "_lock"):
            object.__setattr__(scoped, "_base", None)
            object.__getattribute__(scoped, "_instances").clear()
    with _accounts:
        _used.clear()


def forget_root(root: str, before: Callable[[Any], None] = lambda instance: None) -> None:
    """Every ``UserScoped`` makes this account's instances again (after its files were restored or it was deleted); the
    other accounts' stay. ``before`` is told each instance that goes, for example to stop its worker."""
    with _accounts:
        _used.pop(root, None)
    for scoped in list(_every):
        with object.__getattribute__(scoped, "_lock"):
            if root == DATA_ROOT:
                gone = object.__getattribute__(scoped, "_base")
                object.__setattr__(scoped, "_base", None)
            else:
                gone = object.__getattribute__(scoped, "_instances").pop(root, None)
        if gone is not None:
            try:
                before(gone)
            except Exception:  # one service that cannot stop must not keep the others from being made again
                logging.getLogger(__name__).exception("An instance of an account could not be stopped")


def _touch(root: str) -> None:
    with _accounts:
        _used[root] = _clock()
        _used.move_to_end(root)


def busy_when(check: Callable[[str], bool]) -> None:
    """``check(root)`` says whether an account's services have work that must not stop (pictures not read yet): such
    an account is not released."""
    _busy_checks.append(check)


def on_release(hook: Callable[[Any], None]) -> None:
    """``hook(instance)`` is told every instance of an account that is released, for example to stop its worker."""
    _release_hooks.append(hook)


def _run_release_hooks(instance: Any) -> None:
    for hook in list(_release_hooks):
        hook(instance)


def _root_of(user_id: Optional[str]) -> str:
    try:
        return user_root(user_id)
    except ValueError:
        return DATA_ROOT


def begin(user_id: Optional[str], wait: bool = True) -> Optional[str]:
    """A request starts for this account (the middleware): its services are not released while it runs. One that comes
    while they are being released waits until that has ended (``wait``), and then gets new ones; with ``wait=False``
    it returns None instead of waiting, so that the caller can wait in a thread. Returns what :func:`end` is given."""
    root = _root_of(user_id)
    if root == DATA_ROOT:
        return root
    with _accounts:
        while root in _releasing:
            if not wait:
                return None
            _accounts.wait()
        _serving[root] = _serving.get(root, 0) + 1
    return root


def end(root: str) -> bool:
    """The request of :func:`begin` ended. Returns whether accounts beyond :data:`ACCOUNTS_KEPT` are in memory: then
    the caller runs :func:`release_beyond_limit` (in a thread, where no service's lock is held)."""
    if root == DATA_ROOT:
        with _accounts:
            return len(_used) > ACCOUNTS_KEPT
    with _accounts:
        _serving[root] -= 1
        if not _serving[root]:
            del _serving[root]
        return len(_used) > ACCOUNTS_KEPT


@contextmanager
def serving(user_id: Optional[str]) -> Iterator[None]:
    """:func:`begin` and :func:`end` around a block (code that is not a request, tests)."""
    root = begin(user_id)
    try:
        yield
    finally:
        if end(root):
            release_beyond_limit()


def _busy(root: str) -> bool:
    for check in list(_busy_checks):
        try:
            if check(root):
                return True
        except Exception:  # a check that fails keeps the account: releasing it is never necessary for correctness
            logging.getLogger(__name__).exception("Whether an account is busy could not be found out")
            return True
    return False


def release(root: str, *, idle_for: float = 0.0) -> bool:
    """Every service drops this account's instances together, if no request runs for it, it was not used for
    ``idle_for`` seconds and nothing of it is busy; the next use makes them again from its files. Returns whether it
    was released. Used for memory only: every change is saved when it is made, so nothing is lost."""
    if root == DATA_ROOT:
        return False
    if _busy(root):
        return False
    with _accounts:
        last = _used.get(root)
        if _serving.get(root) or root in _releasing or (last is not None and _clock() - last < idle_for):
            return False
        _releasing.add(root)
        _used.pop(root, None)
    try:
        forget_root(root, before=_run_release_hooks)
    finally:
        with _accounts:
            _releasing.discard(root)
            _accounts.notify_all()
    return True


def release_beyond_limit() -> List[str]:
    """Accounts beyond :data:`ACCOUNTS_KEPT`, the one used longest ago first, while they can be released."""
    released: List[str] = []
    with _accounts:
        candidates = [root for root in _used if not _serving.get(root)]
        excess = len(_used) - ACCOUNTS_KEPT
    for root in candidates:
        if excess <= 0:
            break
        if release(root):
            released.append(root)
            excess -= 1
    return released


def release_idle(idle_seconds: Optional[float] = None) -> List[str]:
    """Accounts nobody used for ``idle_seconds`` (:data:`IDLE_SECONDS`), then those beyond the limit."""
    idle = IDLE_SECONDS if idle_seconds is None else idle_seconds
    with _accounts:
        now = _clock()
        old = [root for root, last in _used.items() if now - last >= idle]
    released = [root for root in old if release(root, idle_for=idle)]
    return released + release_beyond_limit()


def accounts_in_memory() -> List[str]:
    """Account folders whose services are in memory, the one used longest ago first (diagnostics, tests)."""
    with _accounts:
        return list(_used)


def instances_of(scoped: Any) -> Dict[str, Any]:
    """Every instance a ``UserScoped`` made so far, by data folder (for tests and diagnostics)."""
    if not isinstance(scoped, UserScoped):
        return {}
    base = object.__getattribute__(scoped, "_base")
    found = dict(object.__getattribute__(scoped, "_instances"))
    if base is not None:
        found[DATA_ROOT] = base
    return found
