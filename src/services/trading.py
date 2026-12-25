"""Trading cards between friends (fork; docs/Social.md, stage 4). An inventory feature, not a payment system.

* An account marks owned copies as for trade (``offers``): exact printing (set code, rarity, picture), language,
  condition and edition, and how many.
* Friends see each other's offers, with reference values priced in the viewer's own way and whether a card is missing
  in the viewer's decks (``matches``).
* A proposal names what the proposer gives (from its offers) and what it takes (from the other's offers), and where its
  received cards go. Proposing is the proposer's confirmation; accepting is the other's, with where its cards go.
* Accepting runs the trade: under the trade file's lock the proposal becomes ``executing`` (a second acceptance finds
  it so), then each side is one operation in that account's journal (idempotent by its request id, undoable like any
  collection change): its given copies leave its collection, the received ones arrive. Each side checks there that the
  copies are still there: the first accepted proposal wins, any other one that needed the same copies is refused. If the
  second side cannot be done, the first is undone and the proposal is ``failed``. An interrupted trade is finished at
  the next start (``finish_interrupted``).
"""

from __future__ import annotations

import os
import secrets
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.core.actor_context import Actor, acting_as
from src.core.audit import audit
from src.core.file_locks import lock_across_processes
from src.services.social import FOLDER, SocialError, _read_json, _write_json, social

FIELDS = ("collection", "card_id", "set_code", "rarity", "image_id", "variant_id", "language", "condition", "first_edition")
MAX_OFFERS = 1000
MAX_ITEMS = 100  # per side of a proposal


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _matches(entry_owner: Tuple[Any, Any, Any], item: Dict[str, Any]) -> bool:
    variant, entry, card = entry_owner
    return (card.card_id == int(item["card_id"]) and variant.set_code == item["set_code"] and variant.rarity == item["rarity"]
            and (item.get("image_id") is None or variant.image_id == item["image_id"]) and entry.language == item["language"]
            and entry.condition == item["condition"] and bool(entry.first_edition) == bool(item["first_edition"]))


def _stacks(collection: Any, item: Dict[str, Any]) -> List[Tuple[Any, Any, Any]]:
    return [(variant, entry, card) for card in collection.cards for variant in card.variants for entry in variant.entries
            if _matches((variant, entry, card), item)]


def available(collection: Any, item: Dict[str, Any]) -> int:
    return sum(entry.quantity for _variant, entry, _card in _stacks(collection, item))


class Trading:
    def __init__(self, folder: str = FOLDER) -> None:
        self.path = os.path.join(folder, "trades.json")
        self._lock = threading.RLock()

    def _data(self) -> Dict[str, Any]:
        data = _read_json(self.path, {})
        data.setdefault("offers", {})
        data.setdefault("proposals", [])
        return data

    def _change(self, work) -> Any:
        with self._lock, lock_across_processes(self.path):
            data = self._data()
            result = work(data)
            _write_json(self.path, data)
            return result

    # ------------------------------------------------------------------ offers
    @staticmethod
    def _collection_of(owner: str, file: str) -> Any:
        with acting_as(Actor(kind="system", name="trading", source="system", user_id=owner)):
            from src.core.persistence import persistence

            if file not in persistence.list_collections():
                raise SocialError("There is no such collection of yours.", "not_found", 404)
            return persistence.load_collection(file)

    def set_offers(self, owner: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The account's whole list of copies for trade; each must be owned, as many as are owned."""
        if len(items) > MAX_OFFERS:
            raise SocialError(f"At most {MAX_OFFERS} offers.", "too_many", 422)
        cleaned, loaded = [], {}
        for item in items:
            item = {key: item.get(key) for key in FIELDS} | {"quantity": int(item.get("quantity") or 0)}
            if item["quantity"] < 1:
                raise SocialError("Offer at least one copy.", "invalid", 422)
            collection = loaded.get(item["collection"]) or self._collection_of(owner, item["collection"])
            loaded[item["collection"]] = collection
            if available(collection, item) < item["quantity"]:
                raise SocialError("You offer more copies than you have.", "too_many_copies", 409)
            cleaned.append({"id": secrets.token_hex(6), **item})

        def work(data):
            data["offers"][owner] = cleaned
            return cleaned
        result = self._change(work)
        audit.record("social", f"offers/{owner}", "update", before=None, after={"offers": len(result)}, summary="Cards for trade changed")
        return result

    def offers_of(self, owner: str) -> List[Dict[str, Any]]:
        return list(self._data()["offers"].get(owner, []))

    def _can_see(self, me: str, other: str) -> bool:
        """Friends, neither blocked, both active (a deactivated account trades with nobody)."""
        return (other != me and social._user(other) is not None and social._user(me) is not None
                and social.are_friends(me, other) and not social.blocked_either(me, other))

    def friend_offers(self, me: str, friend: str) -> List[Dict[str, Any]]:
        """A friend's offers, with reference values in my own pricing and whether my decks miss the card."""
        if not self._can_see(me, friend):
            raise SocialError("There is no such friend.", "not_found", 404)
        missing = _missing_cards(me)
        out = []
        for offer in self.offers_of(friend):
            out.append({**{k: offer[k] for k in offer if k != "collection"}, "value": _value(me, offer), "wanted": offer["card_id"] in missing})
        return out

    def matches(self, me: str) -> List[Dict[str, Any]]:
        """For every friend: their offers that my decks miss, and my offers that theirs miss (card ids only cross over)."""
        mine, missing = self.offers_of(me), _missing_cards(me)
        found = []
        for friend in social.friends_of(me):
            if social.blocked_either(me, friend):
                continue
            theirs = [o for o in self.offers_of(friend) if o["card_id"] in missing]
            they_miss = _missing_cards(friend)
            for_them = [o for o in mine if o["card_id"] in they_miss]
            if theirs or for_them:
                found.append({"friend": social._named(friend), "they_offer": [{**{k: o[k] for k in o if k != "collection"}, "value": _value(me, o)} for o in theirs],
                              "you_offer": [{**o, "value": _value(me, o)} for o in for_them]})
        return found

    # ------------------------------------------------------------------ proposals
    def propose(self, me: str, to: str, give: List[Dict[str, Any]], take: List[Dict[str, Any]], collection: str) -> Dict[str, Any]:
        if not self._can_see(me, to):
            raise SocialError("There is no such friend.", "not_found", 404)
        if not give and not take or len(give) > MAX_ITEMS or len(take) > MAX_ITEMS:
            raise SocialError(f"A proposal gives or takes something, at most {MAX_ITEMS} offers on each side.", "invalid", 422)
        self._collection_of(me, collection)
        mine = {o["id"]: o for o in self.offers_of(me)}
        theirs = {o["id"]: o for o in self.offers_of(to)}

        def side(chosen, offers):
            out = []
            for one in chosen:
                offer = offers.get(one.get("offer"))
                quantity = int(one.get("quantity") or 0)
                if offer is None or not 0 < quantity <= offer["quantity"]:
                    raise SocialError("Choose offers that are there, and at most as many copies as are offered.", "invalid", 422)
                out.append({**{k: offer[k] for k in FIELDS}, "offer": offer["id"], "quantity": quantity})
            return out
        proposal = {"id": secrets.token_hex(8), "from": me, "to": to, "give": side(give, mine), "take": side(take, theirs),
                    "from_collection": collection, "to_collection": None, "state": "open", "at": _now(), "done": {}}

        def work(data):
            data["proposals"].append(proposal)
            return proposal
        self._change(work)
        social.notify(to, "trade_proposal", {"from": me, "proposal": proposal["id"]})
        audit.record("social", f"trade/{proposal['id']}", "create", before=None, after={"to": to, "give": len(proposal["give"]), "take": len(proposal["take"])},
                     summary="Trade proposed")
        return self.public(proposal, me)

    def public(self, proposal: Dict[str, Any], me: str) -> Dict[str, Any]:
        """A proposal as one of its two accounts sees it; the other's collection names stay out."""
        mine = proposal["from"] == me
        hide = lambda items: [{k: v for k, v in item.items() if k != "collection"} for item in items]  # noqa: E731
        you_give = proposal["give"] if mine else proposal["take"]  # the own copies, with the own collection's name
        you_get = hide(proposal["take"] if mine else proposal["give"])
        return {"id": proposal["id"], "from": social._named(proposal["from"]), "to": social._named(proposal["to"]), "state": proposal["state"],
                "at": proposal["at"], "you_give": you_give, "you_get": you_get, "problem": proposal.get("problem")}

    def proposals(self, me: str) -> List[Dict[str, Any]]:
        return [self.public(p, me) for p in reversed(self._data()["proposals"]) if me in (p["from"], p["to"])]

    def cancel(self, me: str, proposal_id: str) -> Dict[str, Any]:
        return self._close(me, proposal_id, "from", "cancelled")

    def decline(self, me: str, proposal_id: str) -> Dict[str, Any]:
        return self._close(me, proposal_id, "to", "declined")

    def _close(self, me: str, proposal_id: str, side: str, state: str) -> Dict[str, Any]:
        def work(data):
            found = next((p for p in data["proposals"] if p["id"] == proposal_id and p[side] == me), None)
            if found is None:
                raise SocialError("There is no such proposal.", "not_found", 404)
            if found["state"] != "open":
                raise SocialError(f"The proposal is {found['state']} already.", "not_open")
            found["state"] = state
            return found
        found = self._change(work)
        other = found["to"] if side == "from" else found["from"]
        social.notify(other, f"trade_{state}", {"from": me, "proposal": proposal_id})
        return self.public(found, me)

    def accept(self, me: str, proposal_id: str, collection: str) -> Dict[str, Any]:
        """The second confirmation: the trade runs now, once."""
        self._collection_of(me, collection)

        def work(data):
            found = next((p for p in data["proposals"] if p["id"] == proposal_id and p["to"] == me), None)
            if found is None:
                raise SocialError("There is no such proposal.", "not_found", 404)
            if found["state"] != "open":
                raise SocialError(f"The proposal is {found['state']} already.", "not_open")
            if not self._can_see(me, found["from"]):
                raise SocialError("There is no such friend.", "not_found", 404)
            found["state"], found["to_collection"], found["accepted_at"] = "executing", collection, _now()
            return dict(found)
        proposal = self._change(work)
        return self.public(self._execute(proposal), me)

    # ------------------------------------------------------------------ running a trade
    def _execute(self, proposal: Dict[str, Any]) -> Dict[str, Any]:
        sides = ((proposal["from"], proposal["from_collection"], proposal["give"], proposal["take"]),
                 (proposal["to"], proposal["to_collection"], proposal["take"], proposal["give"]))
        done: Dict[str, str] = dict(proposal.get("done") or {})
        problem = None
        for account, file, gives, gets in sides:
            if account in done:
                continue
            try:
                done[account] = _run_side(account, file, gives, gets, proposal["id"])
                self._update(proposal["id"], done=done)
            except Exception as error:  # the copies are gone, the collection was deleted, the disk is full
                problem = str(error) or type(error).__name__
                break
        if problem is None:
            final = self._update(proposal["id"], state="done", done=done)
            self._reduce_offers(final)
            for account in (proposal["from"], proposal["to"]):
                social.notify(account, "trade_done", {"from": proposal["to"] if account == proposal["from"] else proposal["from"], "proposal": proposal["id"]})
            audit.record("social", f"trade/{proposal['id']}", "done", before=None, after={"operations": done}, summary="Trade done")
            return final
        for account, operation in done.items():  # what was done of it is undone
            try:
                _undo_side(account, operation)
            except Exception:
                problem += " (the part already done could not be undone; it is listed in the history)"
        final = self._update(proposal["id"], state="failed", problem=problem, done={})
        for account in (proposal["from"], proposal["to"]):
            social.notify(account, "trade_failed", {"from": proposal["to"] if account == proposal["from"] else proposal["from"], "proposal": proposal["id"]})
        audit.record("social", f"trade/{proposal['id']}", "failed", before=None, after={"problem": problem}, summary="Trade could not be done")
        return final

    def _update(self, proposal_id: str, **changes: Any) -> Dict[str, Any]:
        def work(data):
            found = next(p for p in data["proposals"] if p["id"] == proposal_id)
            found.update(changes)
            return dict(found)
        return self._change(work)

    def _reduce_offers(self, proposal: Dict[str, Any]) -> None:
        def work(data):
            for owner, items in ((proposal["from"], proposal["give"]), (proposal["to"], proposal["take"])):
                offers = data["offers"].get(owner, [])
                for item in items:
                    for offer in offers:
                        if offer["id"] == item["offer"]:
                            offer["quantity"] -= item["quantity"]
                data["offers"][owner] = [o for o in offers if o["quantity"] > 0]
        self._change(work)

    def finish_interrupted(self) -> List[str]:
        """At the start: trades that were cut off while running are finished, or undone."""
        running = [p for p in self._data()["proposals"] if p["state"] == "executing"]
        for proposal in running:
            self._execute(proposal)
        return [p["id"] for p in running]

    def forget(self, user_id: str) -> None:
        """A deleted account: its offers go, its open proposals are cancelled."""
        def work(data):
            data["offers"].pop(user_id, None)
            for p in data["proposals"]:
                if user_id in (p["from"], p["to"]) and p["state"] == "open":
                    p["state"] = "cancelled"
        self._change(work)


def _run_side(account: str, file: str, gives: List[Dict[str, Any]], gets: List[Dict[str, Any]], proposal_id: str) -> str:
    """One side of a trade as one operation in the account's journal: its copies leave, the other's arrive."""
    from src.services.collection_editor import CollectionEditor
    from src.services.ledger.service import ConflictError
    from src.services.operations import Parts, operations
    from src.services.ygo_api import ygo_service

    with acting_as(Actor(kind="system", name="trade", source="system", user_id=account)):
        def prepare(collection: Any) -> Parts:
            for item in gives:
                if available(collection, item) < item["quantity"]:
                    raise ConflictError(f"{item['set_code']} ({item['rarity']}, {item['language']}, {item['condition']}) is no longer there in that number")
                left = item["quantity"]
                for variant, entry, card in _stacks(collection, item):
                    take = min(left, entry.quantity)
                    api_card = ygo_service.lookup_card_by_id_or_image(card.card_id) or _stand_in(card.card_id)
                    CollectionEditor.apply_change(collection, api_card, variant.set_code, variant.rarity, entry.language, -take, entry.condition,
                                                  entry.first_edition, image_id=variant.image_id, variant_id=variant.variant_id, mode="ADD",
                                                  storage_location=entry.storage_location, storage_position=entry.storage_position)
                    left -= take
                    if left <= 0:
                        break
            for item in gets:
                api_card = ygo_service.lookup_card_by_id_or_image(int(item["card_id"])) or _stand_in(int(item["card_id"]))
                CollectionEditor.apply_change(collection, api_card, item["set_code"], item["rarity"], item["language"], item["quantity"], item["condition"],
                                              bool(item["first_edition"]), image_id=item.get("image_id"), variant_id=item.get("variant_id"), mode="ADD")
            return Parts(result={"trade": proposal_id}, summary=f"Trade: {sum(i['quantity'] for i in gives)} copies given, {sum(i['quantity'] for i in gets)} received")

        done = operations.run("trade", prepare, collection=file, request_id=f"trade-{proposal_id}-{account}", payload=proposal_id,
                              uses_ledger=False, subject=f"trade#{proposal_id}")
        return done.operation_id


def _undo_side(account: str, operation_id: str) -> None:
    from src.services.operations import operations

    with acting_as(Actor(kind="system", name="trade", source="system", user_id=account)):
        operations.undo(operation_id, request_id=f"undo-{operation_id}")


def _stand_in(card_id: int) -> Any:
    from src.core.models import ApiCard

    return ApiCard(id=card_id, name=f"Card {card_id}", type="", frameType="", desc="")


def _missing_cards(account: str) -> set:
    """Card ids of which the account's decks need more copies than all its collections hold (empty without decks)."""
    try:
        with acting_as(Actor(kind="system", name="trading", source="system", user_id=account)):
            from collections import Counter

            from src.core.persistence import persistence

            needed: Counter = Counter()
            for group, filename in _all_decks(persistence):
                deck = persistence.load_deck(filename, group)
                wanted = Counter(list(deck.main) + list(deck.extra) + list(deck.side))
                for card_id, count in wanted.items():
                    needed[card_id] = max(needed[card_id], count)
            if not needed:
                return set()
            owned: Counter = Counter()
            for file in persistence.list_collections():
                for card in persistence.load_collection(file).cards:
                    owned[card.card_id] += sum(entry.quantity for variant in card.variants for entry in variant.entries)
            return {card_id for card_id, count in needed.items() if owned[card_id] < count}
    except Exception:  # a deck or collection that cannot be read: no wishes rather than wrong ones
        return set()


def _all_decks(persistence: Any) -> List[Tuple[str, str]]:
    found = []
    for group in persistence.list_deck_groups() if hasattr(persistence, "list_deck_groups") else ["main"]:
        for filename in persistence.list_decks(group):
            found.append((group, filename))
    return found


def _value(viewer: str, item: Dict[str, Any]) -> Optional[float]:
    """The reference value of one copy, priced the viewer's way (own prices, pricing mode)."""
    try:
        from src.services.market_values import CardRef
        from src.services.updates import price_book

        with acting_as(Actor(kind="system", name="trading", source="system", user_id=viewer)):
            (value,) = price_book.values([CardRef(int(item["card_id"]), item["set_code"], item["rarity"], item.get("image_id"), item.get("variant_id") or "")])
            return value.price.value
    except Exception:
        return None


trading = Trading()

__all__ = ["Trading", "available", "trading"]
