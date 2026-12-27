"""Requests and answers of the Deck Generator (``/api/v1/generator``). See docs/DeckGenerator.md."""

from __future__ import annotations

from typing import Annotated, Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.api.models_advisor import AdvisorCard, AdvisorWarning, Choice, Evidence, HandMetrics, HistoryPool


class Mechanics(BaseModel):
    model_config = {"extra": "forbid"}

    states: Dict[str, Literal["allowed", "required", "forbidden"]] = Field(default_factory=dict, description="Per monster class")
    extra_deck: Literal["auto", "none", "max"] = "auto"
    extra_max: int = Field(15, ge=0, le=15)
    focus: List[str] = Field(default_factory=list, max_length=9)


class GeneratorAsk(BaseModel):
    """What the decks may use and how they are built. Unset: the owner's defaults."""

    model_config = {"extra": "forbid"}

    collections: Optional[List[str]] = Field(None, max_length=100, description="Collection files; empty: all")
    ownership: Optional[Literal["owned", "owned_suggest", "any"]] = None
    budget: Optional[float] = Field(None, ge=0, description="For unowned copies, in euro")
    banlist: Optional[str] = Field(None, max_length=100, description="A ban list, or a family such as `TCG`; empty: none")
    history: Optional[HistoryPool] = Field(None, description="A historical card pool (docs/DeckGenerator.md)")
    mechanics: Optional[Mechanics] = None
    main_size: Optional[int] = Field(None, ge=40, le=60)
    auto_size: Optional[bool] = None
    side_size: Optional[int] = Field(None, ge=0, le=15)
    goal: Optional[str] = Field(None, max_length=40)
    archetype: Optional[str] = Field(None, max_length=100)
    mechanic: Optional[str] = Field(None, max_length=40)
    count: Optional[int] = Field(None, ge=1, le=10)
    diversity: Optional[Literal["quality", "balanced", "max", "variants"]] = None
    effort: Optional[Literal["fast", "balanced", "advanced", "expert"]] = None
    time_budget: Optional[int] = Field(None, ge=10, le=1800)
    simultaneous: Optional[bool] = Field(None, description="Every proposal at the same time from the same copies")
    reserve_decks: Optional[List[str]] = Field(None, max_length=50, description="Deck files whose cards are kept back")
    engine_validation: Optional[bool] = None
    seed: Optional[int] = Field(None, ge=0, le=2 ** 31)
    avoid: Optional[List[int]] = Field(None, max_length=60, description="Cards a different proposal should not be built around")
    gauntlet: Optional[List[Annotated[str, Field(max_length=200)]]] = Field(
        None, max_length=5, description="Own deck files the proposals play simulated duels against (effort expert)")


class GeneratorDeck(BaseModel):
    main: List[int] = Field(..., max_length=60)
    extra: List[int] = Field(default_factory=list, max_length=15)
    side: List[int] = Field(default_factory=list, max_length=15)


class UpgradeAsk(GeneratorAsk):
    deck: GeneratorDeck
    deck_id: str = Field("deck", max_length=60)


class CheckAsk(GeneratorAsk):
    deck: GeneratorDeck


class CardReason(BaseModel):
    card_id: int
    copies: int
    zone: str
    roles: List[str] = []
    centrality: float = 0
    reason: str = ""
    evidence: List[Evidence] = []
    warnings: List[AdvisorWarning] = []


class Combo(BaseModel):
    cards: List[int]
    status: str = ""
    strength: float = 0


class SummoningRoute(BaseModel):
    card_id: int
    materials: List[int] = []


class Narrative(BaseModel):
    core: List[int] = []
    starters: List[int] = []
    extenders: List[int] = []
    search_targets: List[int] = []
    bosses: List[int] = []
    defensive: List[int] = []
    removal: List[int] = []
    flexible: List[int] = []
    situational: List[int] = []
    combos: List[Combo] = []
    summoning_routes: List[SummoningRoute] = []
    resource_loops: List[List[int]] = []
    restrictions: List[AdvisorWarning] = Field(default_factory=list, description="Warnings about restrictions, as on the cards")


class Explanation(BaseModel):
    cards: List[CardReason] = []
    narrative: Optional[Narrative] = None


class Quality(BaseModel):
    quality: float = 0
    synergy: float = 0
    consistency: float = 0
    cohesion: float = 0
    dead_cards: float = 0
    conflicts: float = 0
    interaction_density: float = 0
    resource_cards: int = 0
    roles: Dict[str, int] = {}
    probabilities: Dict[str, float] = Field(default_factory=dict, description="Percent, for the role classification")
    objective: Dict[str, float] = {}


class StaticRoute(BaseModel):
    cards: List[int]
    text: str
    verified: bool = False


class MissingCard(BaseModel):
    card_id: int
    missing: int
    price: Optional[float] = None


class Validation(BaseModel):
    ok: bool
    problems: List[str] = []


class DuelOpponent(BaseModel):
    name: Optional[str] = None
    wins: int = 0
    losses: int = 0
    draws: int = 0
    win_rate: Optional[float] = Field(None, description="Of the decided duels")
    interval: List[float] = Field(default_factory=list, description="95 % range of the win rate (Wilson)")
    turns_median: Optional[int] = None


class DuelsMeasured(BaseModel):
    """Whole duels between computer opponents (docs/StrategicAI.md): a measurement, with its uncertainty."""

    played: int = 0
    planned: int = 0
    stopped: bool = Field(False, description="Stopped by the time budget or a cancel: fewer duels than planned")
    wins: int = 0
    losses: int = 0
    draws: int = 0
    win_rate: Optional[float] = None
    interval: List[float] = []
    level: Optional[str] = Field(None, description="The computer opponents' level")
    opponents: List[DuelOpponent] = []
    seconds: Optional[float] = None


class ProposalEngine(BaseModel):
    """What the rules engine measured for a proposal (needs the duel engine); the opening hands' figures too."""

    model_config = {"extra": "allow"}

    lines: Optional[Dict[str, Any]] = Field(None, description="First turns: a bounded search (docs/DeckGenerator.md)")
    lines_error: Optional[str] = None
    duels: Optional[DuelsMeasured] = None
    duels_error: Optional[str] = None


class Proposal(BaseModel):
    id: str
    name: str
    strategy: str = ""
    strategy_key: str = ""
    strategy_kind: str = ""
    primary_archetype: Optional[str] = None
    secondary: List[str] = []
    goal: str = ""
    goal_key: str = ""
    main: List[int]
    extra: List[int] = []
    side: List[int] = []
    sizes: Dict[str, int] = {}
    mechanics: List[str] = []
    quality: Quality
    explanation: Explanation = Explanation()
    strengths: List[str] = []
    weaknesses: List[str] = []
    composition: Dict[str, int] = {}
    card_relevance: Dict[str, str] = {}
    engine_graph: Dict[str, float] = {}
    static_routes: List[StaticRoute] = []
    incomplete: List[str] = []
    unmet_requirements: List[str] = []
    missing: List[MissingCard] = []
    score: float = 0
    validation: Optional[Validation] = None
    engine: Optional[ProposalEngine] = None
    optimization: Optional[Dict[str, Any]] = Field(None, description="What an improvement round changed and why")


class StrategyFound(BaseModel):
    key: str
    name: str
    kind: str
    score: float = 0
    buildable: bool = False
    archetypes: List[str] = []
    mechanic: Optional[str] = None
    core: List[int] = []
    missing: List[int] = []
    reasons: List[str] = []
    metrics: Dict[str, float] = {}


class Requirement(BaseModel):
    ok: bool
    reason: str = ""
    cards: int = 0
    tuners: Optional[int] = None


class Pool(BaseModel):
    cards: int = 0
    eligible_cards: int = 0
    reduced_by: int = 0
    copies: int = 0
    main_copies: int = 0
    extra_cards: int = 0
    excluded_by_mechanics: int = 0
    excluded_other: Dict[str, int] = {}


class PoolAnalysis(BaseModel):
    pool: Pool = Pool()
    strategies: List[StrategyFound] = []
    requirements: Dict[str, Requirement] = {}
    rule_errors: List[str] = []
    enough_for_deck: bool = True
    feasible: int = 0
    ms: float = 0


class Usage(BaseModel):
    card_id: int
    owned: int
    used: int


class Allocation(BaseModel):
    decks: int
    usage: List[Usage] = []
    over_allocated: List[int] = []


class EffortUsed(BaseModel):
    name: str
    label: str
    time: int
    opening: int = 0
    rounds: int = 0
    lines: Optional[Dict[str, int]] = None


class Report(BaseModel):
    history: str = ""
    history_errors: List[str] = []
    collection_revision: int = 0
    eligibility: str = ""
    eligible_cards: Optional[int] = None
    inferred_dates: Optional[int] = None
    owned_cards: int = 0
    owned_copies: int = 0
    reserved_copies: Optional[int] = None


class UpgradeLine(BaseModel):
    card_id: int
    copies: int
    buy: int = 0
    price: Optional[float] = None


class GeneratorResult(BaseModel):
    decks: List[Proposal] = []
    analysis: Optional[PoolAnalysis] = None
    notes: List[str] = []
    report: Optional[Report] = None
    allocation: Optional[Allocation] = None
    budget: Optional[EffortUsed] = None
    timings: Dict[str, float] = {}
    candidates_built: int = 0
    collection_revision: int = 0
    engine_validation: bool = False
    peak_rss_mb: Optional[float] = None
    add: List[UpgradeLine] = Field(default_factory=list, description="Missing-card suggestions: cards to add")
    remove: List[UpgradeLine] = Field(default_factory=list, description="Missing-card suggestions: cards to take out")
    spent: Optional[float] = None
    held_back: Optional[int] = None
    optimization_log: List[Dict[str, Any]] = Field(default_factory=list, description="Every improvement tried, kept or not")


class GeneratorJob(BaseModel):
    id: str
    op: str
    status: Literal["queued", "running", "done", "cancelled", "error"]
    stage: str = ""
    fraction: float = 0.0
    message: str = ""
    error: Optional[str] = None
    elapsed: float = 0.0
    result: Optional[GeneratorResult] = Field(None, description="When done: the proposals, or for an upgrade the cards to add and take out")
    cards: Dict[str, AdvisorCard] = Field(default_factory=dict, description="Every card the result names, by id")


class MechanicChoice(Choice):
    can_require: bool = False


class GeneratorDefaults(BaseModel):
    collections: List[str]
    ownership: str
    main_size: int
    goal: str
    effort: str
    count: int
    diversity: str
    time_budget: int
    engine_validation: bool
    history: Optional[HistoryPool] = None


class GeneratorChoices(BaseModel):
    goals: List[Choice]
    efforts: List[Choice]
    diversity: List[Choice]
    ownership: List[Choice]
    mechanics: List[MechanicChoice]
    focus: List[Choice]
    stages: List[str]
    defaults: GeneratorDefaults
    engine_installed: bool


class OwnershipCheck(BaseModel):
    collection_revision: int = 0
    fully_owned: bool = False
    short: Dict[str, int] = Field(default_factory=dict, description="Card id -> copies missing now")
    ineligible: List[int] = Field(default_factory=list, description="Cards outside the historical card pool now")
    checked: str = ""


class LinesAgainst(BaseModel):
    """First turns against one kind of opponent (one that never answers, or one with hand traps)."""
    hands: int
    undetermined: int = 0
    seconds: Optional[float] = None
    boss_rate: float
    extra_avg: float
    monsters_avg: float
    interaction_avg: float
    resources_avg: float
    searched_avg: float
    search_rate: float
    starter_executed_rate: float
    alt_endings_avg: float
    damage_avg: float
    nodes: Optional[int] = None


class CardUse(BaseModel):
    drawn: int
    used: int


class LinesSummary(BaseModel):
    measured: bool
    hands: Optional[int] = None
    beam: Optional[int] = None
    depth: Optional[int] = None
    scope: str
    passive: Optional[LinesAgainst] = None
    interrupt: Optional[LinesAgainst] = None
    recovery_boss_rate: Optional[float] = None
    recovery_ratio: Optional[float] = None
    card_usage: Dict[str, CardUse] = {}
    hand_scores: Dict[str, float] = {}
    routes_seen: List[str] = []
    verified_routes: int = Field(0, description="Ways to play it that the engine confirmed")
    goal: str
    engine_score: Optional[float] = None


class GeneratorHandsAsk(BaseModel):
    model_config = {"extra": "forbid"}

    main: List[int] = Field(..., max_length=60)
    extra: List[int] = Field(default_factory=list, max_length=15)
    goal: Optional[str] = Field(None, max_length=30)


class GeneratorHands(BaseModel):
    ok: bool
    error: Optional[str] = None
    hands: Optional[HandMetrics] = None
    lines: Optional[LinesSummary] = None
    lines_error: Optional[str] = None
