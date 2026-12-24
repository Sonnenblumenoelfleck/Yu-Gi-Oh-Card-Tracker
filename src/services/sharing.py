"""Decks and collections shared between accounts, read-only (fork; docs/Social.md, stages 2 and 3).

A share names what (a deck or a collection of the owner), with whom (named accounts, or the owner's friends, as they are
at the moment of reading), and for a collection what besides cards and counts (prices paid, storage places, notes).
Every read checks it again: the share still exists, the reader is in its audience, neither blocked the other, and the
deck or collection is read in its owner's context, never from a path the reader names.
"""

from __future__ import annotations

import os
import secrets
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.core import user_scope
from src.core.actor_context import Actor, acting_as
from src.core.audit import audit
from src.core.file_locks import lock_across_processes
from src.services.social import FOLDER, SocialError, _read_json, _write_json, social

KINDS = ("deck", "collection")
EXTRAS = ("prices", "storage")  # what a collection share may show besides cards and counts: prices paid, storage places
MAX_SHARES = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Sharing:
    def __init__(self, folder: str = FOLDER) -> None:
        self.path = os.path.join(folder, "shares.json")
        self._lock = threading.RLock()

    def _all(self) -> List[Dict[str, Any]]:
        return _read_json(self.path, [])

    def _change(self, work) -> Any:
        with self._lock, lock_across_processes(self.path):
            shares = self._all()
            result = work(shares)
            _write_json(self.path, shares)
            return result

    # ------------------------------------------------------------------ the owner
    def share(self, owner: str, kind: str, target: str, users: Optional[List[str]] = None, friends: bool = False,
              extras: Optional[List[str]] = None) -> Dict[str, Any]:
        if kind not in KINDS:
            raise SocialError("A deck or a collection can be shared.", "invalid", 422)
        extras = sorted(set(extras or []))
        if kind == "deck" and extras or any(e not in EXTRAS for e in extras):
            raise SocialError(f"A collection may also show: {', '.join(EXTRAS)}; a deck shows its cards.", "invalid", 422)
        users = sorted(set(users or []))
        if not users and not friends:
            raise SocialError("Share with named accounts, with your friends, or both.", "invalid", 422)
        self._load(owner, kind, target)  # it must exist and be the owner's
        for user in users:
            if user == owner or social._user(user) is None or social.blocked_either(owner, user):
                raise SocialError("Share with accounts that exist and did not block you, or you them.", "invalid", 422)

        def work(shares):
            if sum(1 for s in shares if s["owner"] == owner) >= MAX_SHARES:
                raise SocialError(f"You have {MAX_SHARES} shares; take some back first.", "too_many", 429)
            found = {"id": secrets.token_hex(8), "owner": owner, "kind": kind, "target": target, "users": users, "friends": bool(friends),
                     "extras": extras, "at": _now()}
            shares.append(found)
            return found
        found = self._change(work)
        for user in self._audience(found):
            social.notify(user, "shared", {"from": owner, "kind": kind, "share": found["id"], "name": _label(kind, target)})
        audit.record("social", f"share/{found['id']}", "create", before=None,
                     after={"kind": kind, "target": target, "users": users, "friends": friends, "extras": extras}, summary=f"Shared a {kind}")
        return found

    def revoke(self, owner: str, share_id: str) -> None:
        def work(shares):
            before = len(shares)
            shares[:] = [s for s in shares if not (s["id"] == share_id and s["owner"] == owner)]
            if len(shares) == before:
                raise SocialError("There is no such share of yours.", "not_found", 404)
        self._change(work)
        audit.record("social", f"share/{share_id}", "delete", before=None, after=None, summary="Share taken back")

    def mine(self, owner: str) -> List[Dict[str, Any]]:
        return [{**s, "users": [social._named(u) for u in s["users"]]} for s in self._all() if s["owner"] == owner]

    # ------------------------------------------------------------------ the reader
    def _audience(self, share: Dict[str, Any]) -> List[str]:
        people = set(share["users"])
        if share["friends"]:
            people |= set(social.friends_of(share["owner"]))
        return sorted(p for p in people if p != share["owner"] and not social.blocked_either(share["owner"], p))

    def _visible(self, share: Dict[str, Any], me: str) -> bool:
        if share["owner"] == me or social.blocked_either(share["owner"], me) or social._user(share["owner"]) is None:
            return False
        return me in share["users"] or (share["friends"] and social.are_friends(share["owner"], me))

    def with_me(self, me: str) -> List[Dict[str, Any]]:
        return [{"id": s["id"], "kind": s["kind"], "name": _label(s["kind"], s["target"]), "owner": social._named(s["owner"]),
                 "extras": s["extras"], "at": s["at"]} for s in self._all() if self._visible(s, me)]

    def open(self, me: str, share_id: str) -> Dict[str, Any]:
        """A share's content as its reader may see it. The same answer for a share that is not there and one that is not
        the reader's to see."""
        share = next((s for s in self._all() if s["id"] == share_id), None)
        if share is None or not self._visible(share, me):
            raise SocialError("There is no such share.", "not_found", 404)
        content = self._load(share["owner"], share["kind"], share["target"])
        base = {"id": share["id"], "kind": share["kind"], "name": _label(share["kind"], share["target"]),
                "owner": social._named(share["owner"]), "extras": share["extras"]}
        if share["kind"] == "deck":
            return {**base, "deck": content}
        return {**base, "collection": _redacted(content, share["extras"])}

    # ------------------------------------------------------------------ reading in the owner's context
    @staticmethod
    def _load(owner: str, kind: str, target: str) -> Any:
        with acting_as(Actor(kind="system", name="sharing", source="system", user_id=owner)):
            if kind == "deck":
                from src.core.persistence import persistence

                group, _, name = target.rpartition("/")
                try:
                    deck = persistence.load_deck(name, group or "main")
                except Exception:  # not there, or not a deck file of the owner's folders
                    deck = None
                if deck is None:
                    raise SocialError("There is no such deck of yours.", "not_found", 404)
                return {"main": list(deck.main), "extra": list(deck.extra), "side": list(deck.side)}
            from src.core.persistence import persistence

            if target not in persistence.list_collections():
                raise SocialError("There is no such collection of yours.", "not_found", 404)
            return persistence.load_collection(target)

    # ------------------------------------------------------------------ endings
    def ended_between(self, a: str, b: str) -> None:
        """A friendship ended or an account was blocked: named shares between the two end; friends' shares follow by
        themselves (the audience is worked out at each read)."""
        def work(shares):
            for share in shares:
                if share["owner"] in (a, b):
                    other = b if share["owner"] == a else a
                    if other in share["users"] and social.blocked_either(a, b):
                        share["users"] = [u for u in share["users"] if u != other]
            shares[:] = [s for s in shares if s["users"] or s["friends"]]
        self._change(work)

    def forget(self, user_id: str) -> None:
        """A deleted account: its shares go, and it leaves the audience of others'."""
        def work(shares):
            shares[:] = [s for s in shares if s["owner"] != user_id]
            for share in shares:
                share["users"] = [u for u in share["users"] if u != user_id]
            shares[:] = [s for s in shares if s["users"] or s["friends"]]
        self._change(work)


def _label(kind: str, target: str) -> str:
    name = target.rpartition("/")[2]
    for suffix in (".ydk", ".json"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name


def _redacted(collection: Any, extras: List[str]) -> Dict[str, Any]:
    """Cards and counts; prices paid and storage places only as far as the share allows."""
    rows = []
    for card in collection.cards:
        for variant in card.variants:
            for entry in variant.entries:
                row = {"card_id": card.card_id, "set_code": variant.set_code, "rarity": variant.rarity, "image_id": variant.image_id,
                       "quantity": entry.quantity, "condition": entry.condition, "language": entry.language, "first_edition": entry.first_edition}
                if "storage" in extras:
                    row["storage"], row["position"] = entry.storage_location, entry.storage_position
                if "prices" in extras:
                    row["purchase_price"], row["purchase_date"] = entry.purchase_price, entry.purchase_date
                rows.append(row)
    return {"name": collection.name, "copies": sum(r["quantity"] for r in rows), "rows": rows}


sharing = Sharing()

__all__ = ["EXTRAS", "KINDS", "Sharing", "sharing"]
