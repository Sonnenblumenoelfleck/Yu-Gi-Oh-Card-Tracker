"""Requests and answers of the Deck Advisor (``/api/v1/advisor``). See docs/DeckAdvisor.md."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

CARD_IDS = Field(default_factory=list, max_length=200)


class CardRef(BaseModel):
    card: int


# A text with cards in it: plain parts and references, shown in this order.
RichText = List[Union[str, CardRef]]


class HistoryPool(BaseModel):
    """A historical card pool (docs/DeckGenerator.md#historical-card-pool)."""

    mode: str = "all"
    region: str = "eu"
    eligibility: str = Field("logical", description="logical: the card existed; strict: this printing existed")
    edition_a: Optional[str] = None
    edition_b: Optional[str] = None
    date_a: Optional[str] = None
    date_b: Optional[str] = None
    editions: List[str] = []
    exclude_editions: List[str] = []
    era: Optional[str] = None
    era_only: bool = False
    allow_inferred: bool = True
    allow_unknown: bool = False


class Strategy(BaseModel):
    name: str
    cards: List[int] = []
    strength: float = 0
    basis: str = ""


class ProfileArchetype(BaseModel):
    name: str
    share: float
    cards: int
    main: bool = False


class Profile(BaseModel):
    archetypes: List[ProfileArchetype] = []
    strategies: List[Strategy] = []
    unknown_cards: List[int] = []
    seeded: bool = False
    main_total: int = 0
    extra_total: int = 0
    roles: Dict[str, int] = {}


class AdvisorCard(BaseModel):
    """A card that an answer names."""

    id: int
    name: str
    type: str = ""
    image_id: int
    text: str = Field("", description="The card text in the language of the catalog")


class AdvisorAsk(BaseModel):
    """The cards of a deck (need not be saved) and the advisor's choices. Unset choices: the owner's defaults."""

    model_config = {"extra": "forbid"}

    main: List[int] = CARD_IDS
    extra: List[int] = CARD_IDS
    side: List[int] = CARD_IDS
    deck: str = Field("", max_length=300, description="`group/name` of a saved deck: its cards set aside count; empty: none")
    collection: Optional[str] = Field(None, max_length=300, description="Collection file to count owned copies in; `*`: all; null: not counted")
    storage: Optional[str] = Field(None, max_length=200)
    banlist: Optional[str] = Field(None, max_length=100, description="A ban list, or a family such as `TCG`; empty or null: none")
    mode: Optional[str] = Field(None, max_length=40)
    weights: Optional[Dict[str, float]] = Field(None, description="Multipliers 0 to 2 per criterion")
    ownership: Optional[Literal["all", "owned", "not_owned", "sufficient"]] = None
    max_price: Optional[float] = Field(None, ge=0)
    budget: Optional[float] = Field(None, ge=0)
    include_unknown_price: bool = False
    prefer_owned: bool = False
    prefer_cheap: bool = False
    category: str = Field("", max_length=40)
    placement: Literal["all", "main", "extra", "side"] = "all"
    rarity: str = Field("", max_length=80, description="Only cards with a printing of this rarity")
    editions: List[str] = Field(default_factory=list, max_length=50, description="Set names: only cards printed in one of them")
    limit: Optional[int] = Field(None, ge=1, le=200)
    seed_archetype: Optional[str] = Field(None, max_length=100)
    history: Optional[HistoryPool] = Field(None, description="A historical card pool (docs/DeckGenerator.md); null: the one in the settings")
    dismissed: List[int] = Field(default_factory=list, max_length=500, description="Set aside for this question only")


class AdvisorCompareAsk(AdvisorAsk):
    after: Dict[Literal["main", "extra", "side"], List[int]] = Field(..., description="The deck after the change; zones not given stay")


class Evidence(BaseModel):
    criterion: str
    strength: float
    confidence: str
    text: RichText
    deck_cards: List[int] = []
    direction: str = ""


class AdvisorWarning(BaseModel):
    kind: str
    severity: float
    text: RichText
    deck_cards: List[int] = []
    temporal: str = ""


class Recommendation(BaseModel):
    card_id: int
    score: float = Field(..., description="0 to 100")
    criteria: Dict[str, float]
    evidence: List[Evidence]
    warnings: List[AdvisorWarning]
    category: str
    placement: str
    quality: str
    in_deck: int
    max_copies: int
    suggested_copies: int
    banlist: str = ""
    owned: int = 0
    buy: int = 0
    price: Optional[float] = Field(None, description="Lowest value of the card's printings in euro; null: unknown")
    price_metric: str = ""
    price_as_of: Optional[str] = None
    cost: Optional[float] = None


class AdvisorCost(BaseModel):
    known_total: float
    known_cards: int
    unknown_cards: int
    note: str


class AdvisorContext(BaseModel):
    history: Optional[str] = Field(None, description="The historical card pool in words; null: all cards")
    history_errors: List[str] = []
    owned_known: bool
    excluded: List[int] = []
    genesys: bool = False


class Recommendations(BaseModel):
    ok: bool
    error: Optional[str] = None
    recommendations: List[Recommendation] = []
    candidates: int = 0
    scored: int = 0
    hidden: Dict[str, int] = Field(default_factory=dict, description="Left out by each filter")
    cost: Optional[AdvisorCost] = None
    profile: Profile = Field(default_factory=Profile, description="Archetypes and strategies the deck shows")
    weights: Dict[str, float] = Field(default_factory=dict)
    context: AdvisorContext
    cards: Dict[str, AdvisorCard] = Field(default_factory=dict, description="Every card named, by id")
    elapsed_ms: float = 0
    cached: bool = False


class AnalysisNote(BaseModel):
    level: str
    text: RichText


class Archetype(BaseModel):
    name: str
    share: float
    cards: int


class Role(BaseModel):
    label: str
    copies: int
    cards: List[int]


class Problem(BaseModel):
    kind: str
    card: Optional[int] = None
    text: RichText


class Swap(BaseModel):
    remove: int
    remove_score: float
    add: int
    add_score: float
    copies: int
    text: RichText


class Analysis(BaseModel):
    ok: bool
    error: Optional[str] = None
    sizes: Dict[str, int] = {}
    notes: List[AnalysisNote] = []
    distribution: Dict[str, int] = {}
    archetypes: List[Archetype] = []
    roles: Dict[str, Role] = {}
    probabilities: Dict[str, Union[float, int, str]] = Field(default_factory=dict, description=(
        "Exact probabilities in percent for the heuristic role classification (starter_5, two_starters_5, …)"))
    problems: List[Problem] = []
    strategies: Optional[List[Strategy]] = None
    contributions: Dict[str, float] = Field(default_factory=dict, description="Card id -> share of the deck's synergy")
    swaps: List[Swap] = []
    context: Optional[AdvisorContext] = None
    cards: Dict[str, AdvisorCard] = {}


class Comparison(BaseModel):
    before: Dict[str, float]
    after: Dict[str, float]
    cards: Dict[str, AdvisorCard] = {}


class Choice(BaseModel):
    key: str
    label: str


class AdvisorDefaults(BaseModel):
    mode: str
    weights: Dict[str, float]
    ownership: str
    max_price: Optional[float] = None
    budget: Optional[float] = None
    limit: int
    history: Optional[HistoryPool] = None


class AdvisorChoices(BaseModel):
    enabled: bool
    modes: List[Choice]
    criteria: List[Choice]
    categories: List[Choice]
    ownership: List[Choice]
    defaults: AdvisorDefaults


class AdvisorStatus(BaseModel):
    enabled: bool
    present: bool = Field(..., description="Whether the card relationship index is there")
    building: bool
    stale: bool
    cards: int
    built: Optional[str] = Field(None, description="When the index was built")
    seconds: Optional[float] = Field(None, description="How long building it took")
    last_error: Optional[str] = None
    revision: int = Field(..., description="Collections revision the owned copies follow")


class SetAside(BaseModel):
    deck: str
    cards: List[int]
    named: Dict[str, AdvisorCard] = Field(default_factory=dict, description="The cards set aside, by id")


class Archetypes(BaseModel):
    archetypes: List[str]


class SetAsideChange(BaseModel):
    model_config = {"extra": "forbid"}

    deck: str = Field(..., min_length=1, max_length=300)
    cards: List[int] = Field(..., max_length=500)


class HandMetrics(BaseModel):
    """Opening hands measured with the rules engine (going first, the same seeds for every list)."""
    hands: int
    any_legal_play: Optional[float] = Field(None, description="Per cent of hands with a legal play")
    starter_legal_play: Optional[float] = Field(None, description="Per cent of hands where a starter can be used")
    no_legal_play: Optional[float] = Field(None, description="Per cent of hands with nothing but a Set")
    avg_legal_cards: Optional[float] = None
    never_playable: List[int] = Field(default_factory=list, description="Cards drawn often but never playable")
    undetermined: int = 0
    seconds: Optional[float] = None


class DeckLists(BaseModel):
    main: List[int] = Field(..., max_length=60)
    extra: List[int] = Field(default_factory=list, max_length=15)


class OpeningHandsAsk(DeckLists):
    model_config = {"extra": "forbid"}

    after: Optional[DeckLists] = Field(None, description="A changed list, measured on the same seeds")
    hands: int = Field(200, ge=20, le=400)


class OpeningHands(BaseModel):
    ok: bool
    error: Optional[str] = None
    hands: Optional[int] = None
    before: Optional[HandMetrics] = None
    after: Optional[HandMetrics] = None
