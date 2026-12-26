"""Requests and answers of engine duels (``/api/v1/engine-duels``). The board is upstream's playtest board (``Duel``)."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from src.api.models_advisor import Choice
from src.api.models_playtest import Duel


class FormatChoice(Choice):
    status: str = "supported"
    note: str = ""


class AiChoice(BaseModel):
    key: str
    label: str
    note: str = ""


class HistoricalOffer(BaseModel):
    """A historical format is ``historical:<region>:<YYYY-MM-DD>`` (docs/HistoricalFormats.md)."""

    regions: List[Choice]
    first_day: str
    pattern: str


class EngineSetup(BaseModel):
    installed: bool = Field(..., description="Whether the duel engine, its scripts and card database are installed")
    bundle: Optional[str] = None
    formats: List[FormatChoice]
    unsupported: List[Choice]
    modes: List[Choice]
    ai_kinds: List[AiChoice] = []
    historical: Optional[HistoricalOffer] = None


class DeckCheckAsk(BaseModel):
    model_config = {"extra": "forbid"}

    format: str = Field("tcg", max_length=40)
    decks: List[str] = Field(..., min_length=1, max_length=2, description="Deck ids (`Folder/Deck.ydk`)")
    collection: Optional[str] = Field(None, max_length=300, description="Only owned cards of this collection")


class CheckedDeckCards(BaseModel):
    name: str
    main: List[int]
    extra: List[int]


class DeckCheck(BaseModel):
    name: str
    ok: bool
    errors: List[str] = []
    warnings: List[str] = []
    deck: Optional[CheckedDeckCards] = None


class DeckChecks(BaseModel):
    decks: List[DeckCheck]


class StartAsk(BaseModel):
    model_config = {"extra": "forbid"}

    mode: Literal["auto", "solo", "ai"]
    format: str = Field("tcg", max_length=40)
    deck: str = Field(..., max_length=300)
    deck2: str = Field(..., max_length=300)
    first: Literal["me", "opponent", "random"] = "me"
    seed: Optional[str] = Field(None, max_length=30)
    ai_kind: str = Field("basic", max_length=20)
    collection: Optional[str] = Field(None, max_length=300)


class Started(BaseModel):
    id: str
    token: str = Field(..., description="The seat's secret: whoever has it plays this seat")
    seat: int
    mode: str


class EngineChoice(BaseModel):
    """An answer to the engine (duel_service/responses.py): which parts it has depends on the decision."""

    model_config = {"extra": "forbid"}

    action: Optional[str] = Field(None, max_length=20)
    index: Optional[int] = Field(None, ge=0)
    yes: Optional[bool] = None
    indices: Optional[List[int]] = Field(None, max_length=60)
    cancel: Optional[bool] = None
    pass_: Optional[bool] = Field(None, alias="pass")
    finish: Optional[bool] = None
    places: Optional[List[List[int]]] = Field(None, max_length=7)
    position: Optional[int] = None
    order: Optional[List[int]] = Field(None, max_length=60)
    default: Optional[bool] = None
    counts: Optional[List[int]] = Field(None, max_length=60)
    value: Optional[int] = None
    code: Optional[int] = None


class PanelAction(BaseModel):
    label: str
    choice: EngineChoice = Field(..., description="Sent back unchanged as the choice")
    primary: bool = False
    danger: bool = False
    card: Optional[str] = Field(None, description="Id of the card on the board it belongs to")


class PickCard(BaseModel):
    index: int
    label: str
    card: Optional[str] = None


class Pick(BaseModel):
    cards: List[PickCard]
    min: int
    max: int
    rule: str


class CounterCard(BaseModel):
    label: str
    has: int


class Counters(BaseModel):
    count: int
    cards: List[CounterCard]


class Prompt(BaseModel):
    type: str
    seq: int
    title: str
    actions: List[PanelAction] = []
    pick: Optional[Pick] = Field(None, description="Choose several cards, then send {\"indices\": [...]}")
    counters: Optional[Counters] = Field(None, description="Send {\"counts\": [...]}, one per card")
    announce_card: bool = Field(False, description="Search a name (GET …/names), then send {\"code\": …}")


class SeatInfo(BaseModel):
    index: int
    kind: str
    name: str
    deck_name: str = ""
    connected: bool = True
    time_left: Optional[float] = None


class Timer(BaseModel):
    seat: int
    name: str
    seconds: int


class ChainLink(BaseModel):
    label: str
    mine: bool
    text: str = ""


class DuelResult(BaseModel):
    winner_seat: Optional[int] = None
    winner: Optional[str] = None
    reason: str = ""
    turns: Optional[int] = None


class Panel(BaseModel):
    status: str
    format: str
    turn: int
    my_turn: bool
    phase: str
    seat: int
    seats: List[SeatInfo]
    timers: List[Timer] = []
    disconnected: List[str] = []
    disconnect_grace: int = 0
    chain: List[ChainLink] = []
    result: Optional[DuelResult] = None
    error: Optional[str] = None
    waiting_for: Optional[str] = None
    prompt: Optional[Prompt] = None
    hot_seat: bool = False


class LogLine(BaseModel):
    text: str
    turn: str = ""
    actor: Optional[str] = None


class EngineDuelView(BaseModel):
    id: str
    mode: str
    seat: int
    shown_seat: int = Field(..., description="In a hot seat: the seat that must decide now")
    board: Duel
    panel: Panel
    log: List[LogLine]


class TokenAsk(BaseModel):
    model_config = {"extra": "forbid"}

    token: str = Field(..., min_length=8, max_length=100)


class ChoiceAsk(TokenAsk):
    seq: int
    choice: EngineChoice


class CardName(BaseModel):
    code: int
    name: str


class Names(BaseModel):
    names: List[CardName]


class HistoryParticipant(BaseModel):
    name: str
    deck: Optional[str] = None


class HistoryRow(BaseModel):
    id: str
    mode: Optional[str] = None
    format: Optional[str] = None
    started: Optional[float] = None
    ended: Optional[float] = None
    participants: List[HistoryParticipant] = []
    winner: Optional[str] = None
    reason: Optional[str] = None
    turns: Optional[int] = None
    duration_s: Optional[float] = None
    engine_version: Optional[str] = None
    scripts_version: Optional[str] = None
    database_version: Optional[str] = None


class History(BaseModel):
    duels: List[HistoryRow]


class ReplayCheck(BaseModel):
    ok: bool
    reason: Optional[str] = None
    matches: Optional[bool] = None
    applied: Optional[int] = None
    turns: Optional[int] = None
    ending: Optional[str] = None


# ------------------------------------------------------------------ multiplayer rooms
class RoomAsk(BaseModel):
    model_config = {"extra": "forbid"}

    format: Literal["tcg", "ocg", "casual", "goat"] = "tcg"
    time_bank: Literal[0, 180, 300, 600] = 0
    first: Literal["host", "guest", "random"] = "random"
    name: str = Field("Host", max_length=40)
    shared_decks: List[str] = Field(default_factory=list, max_length=50, description="Saved decks the guest may choose")


class RoomCreated(BaseModel):
    code: str
    token: str = Field(..., description="The host's token for this room")
    guest_token: str = Field(..., description="Goes into the invitation; whoever has it plays the guest")


class SharedDeck(BaseModel):
    id: str
    label: str


class LastDuel(BaseModel):
    winner: Optional[str] = None
    reason: str


class RoomState(BaseModel):
    code: str
    role: Literal["host", "guest"]
    format: str
    time_bank: int
    first: str
    host_name: str
    guest_name: str
    joined: bool
    my_deck: Optional[str] = None
    other_has_deck: bool
    ready: bool
    other_ready: bool
    shared_decks: List[SharedDeck] = Field(default_factory=list, description="Only for the guest")
    duel: Optional[str] = Field(None, description="The running duel; this side plays it with its room token")
    last: Optional[LastDuel] = None
    guest_token: Optional[str] = Field(None, description="Only for the host, for the invitation")


class RoomNameAsk(TokenAsk):
    name: str = Field(..., max_length=40)


class RoomDeckAsk(TokenAsk):
    deck: Optional[str] = Field(None, max_length=300, description="A saved deck (the guest: one the host shared)")
    ydk: Optional[str] = Field(None, max_length=12000, description="Or a pasted YDK list")


class ReadyAsk(TokenAsk):
    ready: bool


class ReadyAnswer(BaseModel):
    duel: Optional[str] = Field(None, description="Set when both were ready and the duel started")


class LicensePart(BaseModel):
    label: str
    url: Optional[str] = None
    license: Optional[str] = None


class DuelLicenses(BaseModel):
    source: str = Field(..., description="The complete source of this OpenYuGi, its duel service included")
    version: str
    upstream: str
    parts: List[LicensePart]
