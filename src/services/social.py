"""Friends, blocking, notifications and duel invitations between the accounts of one server (fork; docs/Social.md).

Relations are between two accounts, so they live in the server's ``data/social/relations.json``, named by account ids
only. Notifications are written by another account's action and read by their owner only
(``data/social/notifications/<id>.json``). Every method takes the acting account's id: the routes pass the signed-in
account, never one from the request.

A request to a name that does not exist, to an account that takes no requests, or to one that blocked the sender gets
the same answer, so that nobody learns which accounts there are.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.core import user_scope
from src.core.audit import audit
from src.core.file_locks import lock_across_processes

FOLDER = os.path.join(user_scope.DATA_ROOT, "social")
MAX_NOTIFICATIONS = 200
MAX_OPEN_REQUESTS = 50  # sent by one account and not answered yet
SENT = "If that account takes friend requests, it has yours now."


class SocialError(ValueError):
    def __init__(self, message: str, code: str = "refused", status: int = 409) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.{secrets.token_hex(4)}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


class Social:
    def __init__(self, folder: str = FOLDER) -> None:
        self.folder = folder
        self.path = os.path.join(folder, "relations.json")
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ storage
    def _data(self) -> Dict[str, Any]:
        data = _read_json(self.path, {})
        for key, empty in (("requests", []), ("friends", []), ("blocks", []), ("privacy", {})):
            data.setdefault(key, empty)
        return data

    def _change(self, work) -> Any:
        with self._lock, lock_across_processes(self.path):
            data = self._data()
            result = work(data)
            _write_json(self.path, data)
            return result

    # ------------------------------------------------------------------ who is who
    @staticmethod
    def _user(user_id: str) -> Optional[Any]:
        from src.services.users import user_store

        user = user_store.get(user_id)
        return user if user is not None and user.active else None

    def _named(self, user_id: str) -> Dict[str, Any]:
        user = self._user(user_id)
        return {"id": user_id, "username": user.username if user else None, "display_name": (user.display_name or None) if user else None}

    @staticmethod
    def _by_name(username: str) -> Optional[Any]:
        from src.services.users import user_store

        user = user_store.by_username(username or "")
        return user if user is not None and user.active else None

    # ------------------------------------------------------------------ reading
    @staticmethod
    def _are_friends(data: Dict[str, Any], a: str, b: str) -> bool:
        return any({a, b} == {x, y} for x, y, *_ in data["friends"])

    @staticmethod
    def _blocked(data: Dict[str, Any], by: str, whom: str) -> bool:
        return any(x == by and y == whom for x, y, *_ in data["blocks"])

    def friends_of(self, me: str) -> List[str]:
        data = self._data()
        return sorted(y if x == me else x for x, y, *_ in data["friends"] if me in (x, y))

    def are_friends(self, a: str, b: str) -> bool:
        return self._are_friends(self._data(), a, b)

    def blocked_either(self, a: str, b: str) -> bool:
        data = self._data()
        return self._blocked(data, a, b) or self._blocked(data, b, a)

    def overview(self, me: str) -> Dict[str, Any]:
        data = self._data()
        friends = [{**self._named(other), "since": since} for x, y, since in data["friends"] if me in (x, y)
                   for other in [y if x == me else x]]
        incoming = [{"id": r["id"], "from": self._named(r["from"]), "at": r["at"]} for r in data["requests"]
                    if r["to"] == me and r["state"] == "open" and not self._blocked(data, me, r["from"])]
        outgoing = [{"id": r["id"], "to": self._named(r["to"]), "at": r["at"]} for r in data["requests"] if r["from"] == me and r["state"] == "open"]
        blocked = [{**self._named(whom), "since": at} for by, whom, at in data["blocks"] if by == me]
        return {"friends": [f for f in friends if f["username"]], "incoming": [r for r in incoming if r["from"]["username"]],
                "outgoing": outgoing, "blocked": blocked, "privacy": self.privacy(me, data)}

    def privacy(self, me: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {"requests": "everybody", **(data or self._data())["privacy"].get(me, {})}

    # ------------------------------------------------------------------ changing
    def set_privacy(self, me: str, requests: str) -> Dict[str, Any]:
        if requests not in ("everybody", "nobody"):
            raise SocialError("Friend requests from: everybody or nobody", "invalid", 422)

        def work(data):
            data["privacy"].setdefault(me, {})["requests"] = requests
            return self.privacy(me, data)
        result = self._change(work)
        audit.record("social", f"privacy/{me}", "update", before=None, after=result, summary=f"Friend requests from {requests}")
        return result

    def request(self, me: str, username: str) -> Dict[str, Any]:
        """A friend request; the same answer whether the name exists, takes requests or blocked the sender."""
        target = self._by_name(username)

        def work(data):
            if target is None or target.id == me:
                return None
            if self._blocked(data, target.id, me) or self.privacy(target.id, data)["requests"] == "nobody":
                return None
            if self._blocked(data, me, target.id):
                raise SocialError("You blocked this account; unblock it first.", "blocked")
            if self._are_friends(data, me, target.id):
                raise SocialError("You are friends already.", "friends")
            if any(r["from"] == me and r["to"] == target.id and r["state"] == "open" for r in data["requests"]):
                return None  # already sent: the same answer
            if sum(1 for r in data["requests"] if r["from"] == me and r["state"] == "open") >= MAX_OPEN_REQUESTS:
                raise SocialError(f"You have {MAX_OPEN_REQUESTS} requests without an answer; withdraw some first.", "too_many", 429)
            mirrored = next((r for r in data["requests"] if r["from"] == target.id and r["to"] == me and r["state"] == "open"), None)
            if mirrored:  # both asked: friends
                mirrored["state"] = "accepted"
                data["friends"].append([target.id, me, _now()])
                return ("friends", mirrored["id"])
            found = {"id": secrets.token_hex(8), "from": me, "to": target.id, "at": _now(), "state": "open"}
            data["requests"].append(found)
            return ("sent", found["id"])
        done = self._change(work)
        if done:
            kind = "friend_request" if done[0] == "sent" else "friend_accepted"
            self.notify(target.id, kind, {"from": me})
            audit.record("social", f"request/{done[1]}", "create", before=None, after={"to": target.id}, summary="Friend request sent")
        return {"message": SENT}

    def answer(self, me: str, request_id: str, accept: bool) -> Dict[str, Any]:
        def work(data):
            found = next((r for r in data["requests"] if r["id"] == request_id and r["to"] == me and r["state"] == "open"), None)
            if found is None:
                raise SocialError("There is no such request.", "not_found", 404)
            found["state"] = "accepted" if accept else "declined"
            if accept and not self._are_friends(data, me, found["from"]):
                data["friends"].append([found["from"], me, _now()])
            return found["from"]
        sender = self._change(work)
        if accept:
            self.notify(sender, "friend_accepted", {"from": me})
        audit.record("social", f"request/{request_id}", "accept" if accept else "decline", before=None, after={"from": sender},
                     summary="Friend request accepted" if accept else "Friend request declined")
        return self.overview(me)

    def withdraw(self, me: str, request_id: str) -> Dict[str, Any]:
        def work(data):
            found = next((r for r in data["requests"] if r["id"] == request_id and r["from"] == me and r["state"] == "open"), None)
            if found is None:
                raise SocialError("There is no such request.", "not_found", 404)
            found["state"] = "withdrawn"
        self._change(work)
        return self.overview(me)

    def remove_friend(self, me: str, other: str) -> Dict[str, Any]:
        def work(data):
            before = len(data["friends"])
            data["friends"] = [f for f in data["friends"] if {f[0], f[1]} != {me, other}]
            if len(data["friends"]) == before:
                raise SocialError("You are not friends.", "not_found", 404)
        self._change(work)
        _ended_between(me, other)
        audit.record("social", f"friend/{other}", "delete", before=None, after=None, summary="Friend removed")
        return self.overview(me)

    def block(self, me: str, username: str) -> Dict[str, Any]:
        target = self._by_name(username)
        if target is None or target.id == me:
            raise SocialError("There is no such account.", "not_found", 404)
        self._withdraw_invitations(me, target.id)

        def work(data):
            if not self._blocked(data, me, target.id):
                data["blocks"].append([me, target.id, _now()])
            data["friends"] = [f for f in data["friends"] if {f[0], f[1]} != {me, target.id}]
            for r in data["requests"]:
                if r["state"] == "open" and {r["from"], r["to"]} == {me, target.id}:
                    r["state"] = "declined" if r["to"] == me else "withdrawn"
        self._change(work)
        _ended_between(me, target.id)
        audit.record("social", f"block/{target.id}", "create", before=None, after=None, summary="Account blocked")
        return self.overview(me)

    def unblock(self, me: str, other: str) -> Dict[str, Any]:
        def work(data):
            data["blocks"] = [b for b in data["blocks"] if not (b[0] == me and b[1] == other)]
        self._change(work)
        audit.record("social", f"block/{other}", "delete", before=None, after=None, summary="Account unblocked")
        return self.overview(me)

    # ------------------------------------------------------------------ notifications
    def _notes_path(self, user_id: str) -> str:
        if not user_scope._ID.match(user_id or ""):
            raise SocialError("There is no such account.", "not_found", 404)
        return os.path.join(self.folder, "notifications", f"{user_id}.json")

    def notify(self, user_id: str, kind: str, data: Dict[str, Any]) -> None:
        path = self._notes_path(user_id)
        with self._lock, lock_across_processes(path):
            notes = _read_json(path, [])
            notes.append({"id": secrets.token_hex(8), "kind": kind, "at": _now(), "read": False, "data": data})
            _write_json(path, notes[-MAX_NOTIFICATIONS:])
        try:
            from src.web import live

            live.channel.publish("social", "notification", {"kind": kind}, owner=user_id)
        except Exception:  # without the live channel (a test of the service alone)
            pass

    def notifications(self, me: str) -> List[Dict[str, Any]]:
        notes = _read_json(self._notes_path(me), [])
        out = []
        visible = None
        for note in reversed(notes):
            data = dict(note["data"])
            if "from" in data:
                if self._blocked(self._data(), me, data["from"]):
                    continue  # nothing of a blocked account
                data["from"] = self._named(data["from"])
                if data["from"]["username"] is None:
                    continue  # the account is gone or deactivated
            if note["kind"] == "shared":
                if visible is None:
                    from src.services.sharing import sharing

                    visible = {s["id"] for s in sharing.with_me(me)}
                if data.get("share") not in visible:
                    continue  # taken back: not even its name stays
            out.append({**note, "data": data})
        return out

    def mark_read(self, me: str, ids: Optional[List[str]] = None) -> int:
        path = self._notes_path(me)
        with self._lock, lock_across_processes(path):
            notes = _read_json(path, [])
            changed = 0
            for note in notes:
                if not note["read"] and (ids is None or note["id"] in ids):
                    note["read"], changed = True, changed + 1
            if changed:
                _write_json(path, notes)
            return changed

    def _withdraw_invitations(self, me: str, other: str) -> None:
        """Blocking: the duel invitations ``me`` sent to ``other`` go from its notifications, and a room they named that
        nobody joined yet gets a new guest token, so that a copied link no longer opens it."""
        path = self._notes_path(other)
        rooms = set()
        with self._lock, lock_across_processes(path):
            notes = _read_json(path, [])
            kept = []
            for note in notes:
                if note["data"].get("from") == me and note["kind"] in ("duel_invitation", "shared"):
                    if note["kind"] == "duel_invitation":
                        rooms.add(note["data"].get("room"))
                    continue
                kept.append(note)
            if len(kept) != len(notes):
                _write_json(path, kept)
        if rooms:
            from src.services.duel.manager import duel_manager

            for code in rooms:
                room = duel_manager.room(code)
                if room is not None and room.host_user_id == me and not room.joined:
                    room.guest_token = secrets.token_urlsafe(24)

    def invite_to_duel(self, me: str, friend: str, room_code: str) -> None:
        """A direct invitation to the engine duel room ``room_code`` that ``me`` hosts, for a friend only."""
        from src.services.duel.manager import duel_manager

        if not self.are_friends(me, friend) or self.blocked_either(me, friend):
            raise SocialError("Only friends can be invited.", "not_friends", 403)
        room = duel_manager.room(room_code)
        if room is None or room.host_user_id != me:
            raise SocialError("There is no such room of yours.", "not_found", 404)
        self.notify(friend, "duel_invitation", {"from": me, "room": room.code, "token": room.guest_token})
        audit.record("social", f"duel-invitation/{room.code}", "create", before=None, after={"to": friend}, summary="Invited to a duel")

    # ------------------------------------------------------------------ deleted accounts
    def forget(self, user_id: str) -> None:
        """A deleted account: its requests, friendships, blocks, privacy and notifications go."""
        def work(data):
            data["requests"] = [r for r in data["requests"] if user_id not in (r["from"], r["to"])]
            data["friends"] = [f for f in data["friends"] if user_id not in (f[0], f[1])]
            data["blocks"] = [b for b in data["blocks"] if user_id not in (b[0], b[1])]
            data["privacy"].pop(user_id, None)
        self._change(work)
        try:
            os.remove(self._notes_path(user_id))
        except (FileNotFoundError, SocialError):
            pass


def _ended_between(a: str, b: str) -> None:
    """A friendship ended or an account was blocked: what was shared between the two because of it ends too."""
    try:
        from src.services.sharing import sharing

        sharing.ended_between(a, b)
    except ImportError:  # the shares come with stage 2
        pass


social = Social()

__all__ = ["SENT", "Social", "SocialError", "social"]
