"""Friends, blocking, privacy, notifications and duel invitations (fork; docs/Social.md, src/services/social.py).

Every route acts for the signed-in account; no route takes an account to act for from the request."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, HTTPException, status
from pydantic import BaseModel, Field

from src.api.auth import Principal, get_principal
from src.api.common import _io_bound, make_router
from src.services.social import SocialError, social

router = make_router("social")


class Someone(BaseModel):
    id: str
    username: Optional[str] = None
    display_name: Optional[str] = None


class Friend(Someone):
    since: str


class Incoming(BaseModel):
    id: str
    from_: Someone = Field(..., alias="from")
    at: str

    model_config = {"populate_by_name": True}


class Outgoing(BaseModel):
    id: str
    to: Someone
    at: str


class Blocked(Someone):
    since: str


class Privacy(BaseModel):
    requests: Literal["everybody", "nobody"] = Field(..., description="Who may send friend requests")


class SocialOverview(BaseModel):
    friends: List[Friend]
    incoming: List[Incoming]
    outgoing: List[Outgoing]
    blocked: List[Blocked]
    privacy: Privacy


class ByName(BaseModel):
    model_config = {"extra": "forbid"}
    username: str = Field(..., min_length=1, max_length=64)


class Sent(BaseModel):
    message: str


class Notification(BaseModel):
    id: str
    kind: str
    at: str
    read: bool
    data: Dict[str, Any]


class ReadAsk(BaseModel):
    model_config = {"extra": "forbid"}
    ids: Optional[List[str]] = Field(None, max_length=500, description="None: every notification")


class Marked(BaseModel):
    marked: int


class DuelInvitation(BaseModel):
    model_config = {"extra": "forbid"}
    friend: str = Field(..., min_length=32, max_length=32, description="The friend's account id")
    room: str = Field(..., min_length=4, max_length=20, description="The code of an engine duel room you host")


def _me(principal: Principal) -> str:
    if not principal.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only an account has friends")
    return principal.user_id


async def _run(work):
    try:
        return await _io_bound(work)
    except SocialError as error:
        raise HTTPException(error.status, detail=str(error)) from None


@router.get("/social", response_model=SocialOverview)
async def overview(principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """Friends, requests both ways, blocked accounts and the privacy setting."""
    me = _me(principal)
    return await _run(lambda: social.overview(me))


@router.post("/social/friend-requests", response_model=Sent)
async def send_request(body: ByName, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """A friend request by exact user name. The answer is the same whether the account exists and takes requests or not."""
    me = _me(principal)
    return await _run(lambda: social.request(me, body.username))


@router.post("/social/friend-requests/{request_id}/accept", response_model=SocialOverview)
async def accept_request(request_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    me = _me(principal)
    return await _run(lambda: social.answer(me, request_id, True))


@router.post("/social/friend-requests/{request_id}/decline", response_model=SocialOverview)
async def decline_request(request_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    me = _me(principal)
    return await _run(lambda: social.answer(me, request_id, False))


@router.delete("/social/friend-requests/{request_id}", response_model=SocialOverview)
async def withdraw_request(request_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    me = _me(principal)
    return await _run(lambda: social.withdraw(me, request_id))


@router.delete("/social/friends/{friend_id}", response_model=SocialOverview)
async def remove_friend(friend_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """What was shared between the two because they were friends ends as well."""
    me = _me(principal)
    return await _run(lambda: social.remove_friend(me, friend_id))


@router.post("/social/blocks", response_model=SocialOverview)
async def block(body: ByName, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """The account can send nothing more and sees nothing of yours; friendship, requests and shares between you end."""
    me = _me(principal)
    return await _run(lambda: social.block(me, body.username))


@router.delete("/social/blocks/{user_id}", response_model=SocialOverview)
async def unblock(user_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    me = _me(principal)
    return await _run(lambda: social.unblock(me, user_id))


@router.put("/social/privacy", response_model=Privacy)
async def set_privacy(body: Privacy, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    me = _me(principal)
    return await _run(lambda: social.set_privacy(me, body.requests))


@router.get("/social/notifications", response_model=List[Notification])
async def notifications(principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    """Newest first: friend requests, accepted requests, duel invitations, shares, trade proposals."""
    me = _me(principal)
    return await _run(lambda: social.notifications(me))


@router.post("/social/notifications/read", response_model=Marked)
async def mark_read(body: ReadAsk, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    me = _me(principal)
    return {"marked": await _run(lambda: social.mark_read(me, body.ids))}


@router.post("/social/duel-invitations", status_code=204)
async def invite_to_duel(body: DuelInvitation, principal: Principal = Depends(get_principal)) -> None:
    """Invite a friend to an engine duel room you host: the friend gets a notification with the room's link."""
    me = _me(principal)
    await _run(lambda: social.invite_to_duel(me, body.friend, body.room))


# ------------------------------------------------------------------ shares (stages 2 and 3)
class SocialShareAsk(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["deck", "collection"]
    target: str = Field(..., min_length=1, max_length=300, description="A deck as `group/Name.ydk` (`main/` for the root), or a collection file")
    usernames: List[str] = Field(default_factory=list, max_length=50, description="Accounts to share with, by user name")
    friends: bool = Field(False, description="Also every friend, as they are when they look")
    extras: List[Literal["prices", "storage"]] = Field(default_factory=list, description="A collection also shows prices paid, storage places")


class SocialShare(BaseModel):
    id: str
    kind: str
    target: str
    users: List[Someone]
    friends: bool
    extras: List[str]
    at: str


class SocialSharedWithMe(BaseModel):
    id: str
    kind: str
    name: str
    owner: Someone
    extras: List[str]
    at: str


class SocialSharedDeck(BaseModel):
    main: List[int]
    extra: List[int]
    side: List[int]


class SocialSharedRow(BaseModel):
    card_id: int
    set_code: Optional[str] = None
    rarity: Optional[str] = None
    image_id: Optional[int] = None
    quantity: int
    condition: Optional[str] = None
    language: Optional[str] = None
    first_edition: bool = False
    storage: Optional[str] = None
    position: Optional[str] = None
    purchase_price: Optional[float] = None
    purchase_date: Optional[str] = None


class SocialSharedCollection(BaseModel):
    name: str
    copies: int
    rows: List[SocialSharedRow]


class SocialShareContent(BaseModel):
    id: str
    kind: str
    name: str
    owner: Someone
    extras: List[str]
    deck: Optional[SocialSharedDeck] = None
    collection: Optional[SocialSharedCollection] = None


@router.get("/social/shares", response_model=List[SocialShare])
async def my_shares(principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    """What this account shares, and with whom."""
    from src.services.sharing import sharing

    me = _me(principal)
    return await _run(lambda: sharing.mine(me))


@router.post("/social/shares", response_model=SocialShare, status_code=201)
async def share(body: SocialShareAsk, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """Share a deck or a collection of this account, read-only, with named accounts and/or friends."""
    from src.services.sharing import sharing

    me = _me(principal)

    def work() -> Dict[str, Any]:
        users = []
        for name in body.usernames:
            found = social._by_name(name)
            if found is None:
                raise SocialError("Share with accounts that exist and did not block you, or you them.", "invalid", 422)
            users.append(found.id)
        made = sharing.share(me, body.kind, body.target, users, body.friends, list(body.extras))
        return {**made, "users": [social._named(u) for u in made["users"]]}
    return await _run(work)


@router.delete("/social/shares/{share_id}", status_code=204)
async def revoke_share(share_id: str, principal: Principal = Depends(get_principal)) -> None:
    from src.services.sharing import sharing

    me = _me(principal)
    await _run(lambda: sharing.revoke(me, share_id))


@router.get("/social/shared-with-me", response_model=List[SocialSharedWithMe])
async def shared_with_me(principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    from src.services.sharing import sharing

    me = _me(principal)
    return await _run(lambda: sharing.with_me(me))


@router.get("/social/shared-with-me/{share_id}", response_model=SocialShareContent)
async def open_share(share_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """A deck's cards (compare it with POST /decks/summary, which counts your copies and prices with your own pricing;
    copy it with POST /decks), or a collection's cards and counts as far as the share allows."""
    from src.services.sharing import sharing

    me = _me(principal)
    return await _run(lambda: sharing.open(me, share_id))


# ------------------------------------------------------------------ trading (stage 4)
class TradeItem(BaseModel):
    collection: Optional[str] = Field(None, description="Your collection the copies are in (only in your own items)")
    card_id: int
    set_code: str
    rarity: str
    image_id: Optional[int] = None
    variant_id: Optional[str] = None
    language: str
    condition: str
    first_edition: bool = False
    quantity: int = Field(..., ge=1)


class TradeOffer(TradeItem):
    id: str


class FriendTradeOffer(BaseModel):
    id: str
    card_id: int
    set_code: str
    rarity: str
    image_id: Optional[int] = None
    variant_id: Optional[str] = None
    language: str
    condition: str
    first_edition: bool = False
    quantity: int
    value: Optional[float] = Field(None, description="One copy, in your own pricing (EUR); a reference, not a price to pay")
    wanted: bool = Field(False, description="Your decks miss this card")


class TradeOffersAsk(BaseModel):
    model_config = {"extra": "forbid"}
    offers: List[TradeItem] = Field(..., max_length=1000)


class MyTradeOffer(TradeOffer):
    value: Optional[float] = Field(None, description="One copy, in your own pricing (EUR)")


class TradeMatch(BaseModel):
    friend: Someone
    they_offer: List[FriendTradeOffer]
    you_offer: List[MyTradeOffer]


class TradeProposalItem(TradeItem):
    offer: str = Field(..., description="The offer the copies come from")


class TradePick(BaseModel):
    model_config = {"extra": "forbid"}
    offer: str
    quantity: int = Field(..., ge=1)


class TradeProposalAsk(BaseModel):
    model_config = {"extra": "forbid"}
    to: str = Field(..., min_length=32, max_length=32, description="The friend's account id")
    give: List[TradePick] = Field(default_factory=list, max_length=100, description="From your offers")
    take: List[TradePick] = Field(default_factory=list, max_length=100, description="From the friend's offers")
    collection: str = Field(..., max_length=300, description="Your collection the received cards go to")


class TradeAcceptAsk(BaseModel):
    model_config = {"extra": "forbid"}
    collection: str = Field(..., max_length=300, description="Your collection the received cards go to")


class TradeProposal(BaseModel):
    id: str
    from_: Someone = Field(..., alias="from")
    to: Someone
    state: str = Field(..., description="open, executing, done, failed, declined, cancelled")
    at: str
    you_give: List[TradeProposalItem] = Field(..., description="Your copies, with your collection")
    you_get: List[TradeProposalItem] = Field(..., description="The friend's copies, without the friend's collection")
    problem: Optional[str] = None

    model_config = {"populate_by_name": True}


@router.get("/social/trades/offers", response_model=List[TradeOffer])
async def my_offers(principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.offers_of(me))


@router.put("/social/trades/offers", response_model=List[TradeOffer])
async def set_offers(body: TradeOffersAsk, principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    """Your whole list of copies for trade: each owned, as many as you have."""
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.set_offers(me, [item.model_dump() for item in body.offers]))


@router.get("/social/trades/friends/{friend_id}", response_model=List[FriendTradeOffer])
async def friend_offers(friend_id: str, principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.friend_offers(me, friend_id))


@router.get("/social/trades/matches", response_model=List[TradeMatch])
async def matches(principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    """For every friend: what they offer that your decks miss, and what you offer that theirs miss."""
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.matches(me))


@router.get("/social/trades/proposals", response_model=List[TradeProposal])
async def proposals(principal: Principal = Depends(get_principal)) -> List[Dict[str, Any]]:
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.proposals(me))


@router.post("/social/trades/proposals", response_model=TradeProposal, status_code=201)
async def propose(body: TradeProposalAsk, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """Propose a trade to a friend; proposing is your confirmation. Nothing changes until the friend accepts."""
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.propose(me, body.to, [p.model_dump() for p in body.give], [p.model_dump() for p in body.take], body.collection))


@router.post("/social/trades/proposals/{proposal_id}/accept", response_model=TradeProposal)
async def accept(proposal_id: str, body: TradeAcceptAsk, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """The second confirmation: both collections change now, once, each side undoable on its own."""
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.accept(me, proposal_id, body.collection))


@router.post("/social/trades/proposals/{proposal_id}/decline", response_model=TradeProposal)
async def decline(proposal_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.decline(me, proposal_id))


@router.delete("/social/trades/proposals/{proposal_id}", response_model=TradeProposal)
async def cancel(proposal_id: str, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    from src.services.trading import trading

    me = _me(principal)
    return await _run(lambda: trading.cancel(me, proposal_id))
