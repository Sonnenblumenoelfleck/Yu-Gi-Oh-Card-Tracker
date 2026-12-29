# Deck Generator, historical card pools and index synchronisation

The **Deck Generator** builds complete decks from your physical collection. It respects your
owned quantities, a historical card pool (e.g. everything released up to *5DS3*), and allowed,
required or forbidden mechanics. It returns several strategically different proposals and
explains how each one works.

Everything runs locally. There is no paid API, no external language model and no GPU.
Generation never changes collections or existing decks; a deck is only saved after you confirm.

It lives in *Decks → Generator* (`/generator`, also *Generate* on the list of decks); programs and assistants use
`/api/v1/generator` (choices, jobs, upgrades, check). A proposal is saved with upstream's `POST /api/v1/decks`, so it is
a deck like any other: in a folder, in the history, undone like any change. The Deck Advisor (single-card
recommendations) is the *Advisor* tab of a deck and shares the historical filters and the always-current collection data.

## Workflow

1. **Configure**
   * Collections (one, several or all).
   * Ownership:
     * *only cards I own* (default);
     * *owned decks plus missing-card suggestions*;
     * *any eligible cards*.
   * Budget for missing cards.
   * Cards reserved by existing decks.
   * Historical card pool: mode, region, eligibility mode, excluded editions.
   * Monster classifications and mechanics (allowed / required / forbidden), Extra Deck mode
     (automatic / maximum / none) and summoning focus.
   * Main Deck size (40–60 or automatic), Side Deck size, banlist.
   * Goal, archetype, mechanic focus, number of decks, diversity, optimisation effort, time limit
     and seed.
   * *Buildable at the same time* and engine validation.
2. **Analyse collection**
   * Eligible logical cards and physical copies.
   * Exclusions by history and by mechanics.
   * Discovered strategies, each with the reasons it is or is not buildable, and referenced cards
     you do not own.
   * Impossible requirements, explained before generation, e.g. "Required Xyz Monsters: none in
     the selected pool (introduced in the ZEXAL era)".
3. **Generate**
   * Runs in a background worker with stage-by-stage progress: card pool → strategies →
     construction → optimisation → validation → optional engine simulation → ranking.
   * Can be cancelled at any time.
4. **Review** each proposal:
   * name, primary and secondary archetypes, strategy, sizes and mechanics;
   * heuristic quality / synergy / consistency estimates;
   * exact and Monte Carlo opening-hand probabilities;
   * ownership, re-checked against the current collection revision;
   * missing copies, historical pool and banlist (with effective date);
   * strengths and weaknesses;
   * per-card quantity reasons and evidence;
   * "How this deck works": core, starters, search targets, extenders, bosses, Summoning routes,
     resource loops, defence, removal, restrictions, situational and flexible cards, and suggested
     combinations marked *unverified*.
5. **Use** a proposal: save as a new deck (after confirmation; never overwrites) and open it, compare, optimise
   further, generate an alternative, download it as a YDK file, re-check ownership, or get missing-card suggestions
   with their known cost. The storage pull-list, test hands and the advisor are on the saved deck's page. Starting an
   automated duel and testing opening hands with the duel engine return with the duel engine's page.

## Historical card pool

In the React app the pool is *Card pool* in the Advisor tab and in the Generator, shared by both, kept as the default for the next visit; its settings defaults are in *Settings → Deck tools*. Programs use `/api/v1/editions` (choices, the editions of a region, what a pool means) and `/api/v1/settings/deck-tools`.

### Release data

| Source | Contents | Use |
|---|---|---|
| YGOPRODeck `cardsets.php` | every TCG product with set code and TCG date | North American date; fallback for Europe |
| YGOJSON (code MIT; derived from Yugipedia, YGOPRODeck and YAML Yugi; its maintainer claims no licence on the generated data and asks for attribution, [#12](https://github.com/iconmaster5326/YGOJSON/issues/12); credited in Settings → About) | per product and locale: set-code prefix, release date, printed cards | European language dates (de/fr/it/es/pt/eu), Japanese/Asian dates, printings |
| YAML Yugi (already used since phase 1) | current printings in en/de/fr/it/pt | printings of products newer than the YGOJSON snapshot |
| OpenYuGi card database | card identities, alternate passwords, English printings | joins |

* **Download:** sources are fetched by `python -m src.services.history.sources`, at most once per
  week; the ~57 MB YGOJSON archive is streamed and reduced to a ~6 MB facts file, then deleted.
  Deck generation never makes network requests.
* **Index:** `python -m src.services.history.editions` (child process, ~2 s, ~1.9 MB) writes
  `data/advisor/editions.json.gz`. It is rebuilt only when one of its inputs changes.
* **Licensing:** the data is downloaded at runtime, kept locally and never committed or
  redistributed. Yugipedia-derived release facts originate from a CC BY-SA wiki; attribution is
  given here and in Settings.

Current coverage (European TCG):
* 3,538 products, 1,202 of them dated for Europe (744 by a verified European date).
* Cards: 13,655 with a verified European release date, 440 only inferred from the North American
  date, 2 unknown.
* North America: 14,095 cards verified. OCG: 13,709 verified (387 cards never released in Japan).
* The YGOJSON snapshot is from April 2026; newer products are dated from YGOPRODeck and marked
  inferred for Europe.

### Regions and dates

* **European TCG** (default):
  * verified: the earliest date of the product's European locales (de, fr, it, es, pt, eu);
  * otherwise: the English or North American date, labelled *inferred* (≈ in the selectors);
  * inferred dates are allowed by default and can be disallowed per filter;
  * English printings of a product count for Europe with the product's European date.
* **North American TCG:** the English / North American locale date, otherwise YGOPRODeck's TCG
  date.
* **OCG:** the Japanese / Asian-English locale date.

Editions are always ordered by date, never by set code. A card's release in a region is the
earliest date of any product that printed it in that region. If only *inferred* dates exist, the
earliest inferred date is used, and a verified later date is preferred over an earlier inferred
one.

### Filters

Available in the Deck Advisor and the Deck Generator:
* all editions;
* up to and including an edition;
* starting from an edition;
* between two editions;
* on or before a date;
* within a date range;
* only selected editions;
* exclude selected editions (combinable with every mode);
* era presets.

Edition selectors are searchable by set prefix, English or localized name and year, and show
the date (`5DS3 – Starter Deck: Duelist Toolbox – 2010`).

**Cut-offs are inclusive.** "Up to 5DS3" allows everything released in the region on or before
5DS3's release date (EU 2010-05-27). This includes every other product released on the same
day, because same-day products cannot be ordered reliably.

**Unknown dates** are never treated as eligible; they are counted in the analysis ("excluded by
the historical filter: unknown date"). The filter applies to Main, Extra and Side Deck, to
staples, Extra Deck choices, replacements, optimisation steps and missing-card suggestions,
because the pool itself is restricted before construction.

### Logical availability vs. strict printings

* **Original card availability** (default): a card is eligible if the *card* was released in the
  region within the period. Every physical copy of it counts, including modern reprints.
* **Strict historical printings:** only physical copies whose *printing* (set code + language,
  resolved through the edition index) belongs to the period count.

Example with a 2010 cut-off: you own 1 copy printed in 2008 and 2 printed in 2024. Logical mode
may use all three; strict mode uses one. The UI always shows the active mode.

Ambiguous set codes (one code used by several products, e.g. `LOB-EN` for the 2002 set and its
2023 25th-anniversary reprint) take the latest of the candidate dates in strict mode, so a copy
is never wrongly counted as historical.

### Era presets

Eras describe card *availability periods*, not tournament formats. Mechanic boundaries are
computed from the data (the first verified European release of a Synchro, Xyz, Pendulum or Link
Monster); two boundaries are fixed dates.

| Era | European TCG range (current data) | Boundary |
|---|---|---|
| Original Duel Monsters | … – 2005-07-31 | fixed |
| GX | 2005-08-01 – 2008-08-04 | fixed start, first Synchro |
| 5D's | 2008-08-05 – 2011-07-07 | first Synchro / first Xyz |
| ZEXAL | 2011-07-08 – 2014-07-09 | first Xyz / first Pendulum |
| ARC-V | 2014-07-10 – 2017-07-19 | first Pendulum / first Link |
| VRAINS | 2017-07-20 – 2020-03-31 | first Link / fixed |
| Modern | all | – |

* By default an era means "available by the end of the era"; *only cards first released in the
  era* restricts it further.
* Custom periods use your own dates.

### Card pool ≠ historical format

The card pool, the banlist, the Master Rule and the executable card scripts are independent:
* **Banlist:** the selected banlist is shown with its effective date. Only banlists stored
  locally can be chosen (current TCG/OCG, Goat 2005, Genesys, custom). A historical banlist
  that is not stored is never replaced silently by a current one.
* **Card text and engine:** cards may have received errata, and the installed duel engine runs
  current scripts and Master Rule 5.

A deck of cards released by 2010 is therefore not an authentic 2010 tournament deck, and
generated decks are not described as such.

## Monster classifications and mechanics

Each classification is an independent switch:
* **Allowed / forbidden:** Normal and Effect Monsters.
* **Allowed / required / forbidden:** Ritual, Fusion, Synchro, Xyz, Pendulum and Link.

Hybrids are handled consistently: a monster is excluded if *any* of its classifications is
forbidden. An Effect Synchro Pendulum monster is gone when Effect, Synchro or Pendulum is
forbidden.

The Extra Deck can be automatic, size-limited or disabled. A disabled Extra Deck turns required
Extra Deck mechanics into a reported conflict.

Summoning focus (Normal, Tribute, Special, Ritual, Fusion, Synchro, Xyz, Pendulum, Link) is a
*preference* that changes optimisation weights, kept separate from classification rules.

**Required means meaningfully usable**, not one monster in the Extra Deck:

| Requirement | Pool check before generation | Deck check |
|---|---|---|
| Synchro | ≥3 Tuner copies, ≥2 Synchro Monsters | ≥2 Synchro Monsters whose Level is reachable with the deck's Tuners and non-Tuners |
| Xyz | ≥6 copies of one Level, ≥2 Xyz Monsters | ≥2 Xyz Monsters with materials |
| Fusion | a Fusion enabler or contact Fusion | ≥1 Fusion Monster an enabler in the deck can summon |
| Ritual | a Ritual Spell and Ritual Monster | a Ritual Spell in the deck that can summon a Ritual Monster in the deck |
| Pendulum | ≥4 Pendulum Monster copies | ≥4 copies in the Main Deck |
| Link | ≥2 Link Monsters | ≥2 Link Monsters with materials |

Unmet requirements are shown on the deck and in the notes; they are never ignored silently.

## Ownership and inventory

* Physical quantities come from the **collection availability index**: per collection and
  printing, aggregated by logical card. Alternate artworks and passwords count towards one card,
  and selecting the same collection twice never counts it twice.
* Copy limits (3, or the banlist limit) apply to Main + Extra + Side combined.
* **Owned only:** no deck uses more copies than are owned (and eligible in strict mode).
* **Reservations:** cards in selected existing decks are subtracted first.
* **Simultaneously buildable:** decks are allocated one after another from the remaining
  inventory. The allocation table must show *over-allocated cards: 0*. If the inventory runs
  out, fewer decks are returned with an explanation.
* **Independent proposals** (default): every proposal uses the full inventory, since you build
  only one of them.
* **Missing cards:** in *owned + suggestions* mode, a separate optimisation adds unowned cards
  from the Deck Advisor's eligible recommendations within your budget. It reports missing
  copies, the known cost and the number of copies without a known price. Unknown prices stay
  unknown; the €0.02 fallback is never used. The owned deck and the upgrade are shown side by
  side; the owned result never needs purchases.
* **Re-check before use:** results record the collection revision they were built for. Before
  saving, and on *Check ownership*, quantities are re-checked against the current inventory, so a
  stale proposal is never presented as fully owned.

## How decks are built

### Strategy discovery

The eligible pool is analysed for:
* **named archetypes** (engine setcodes, CardScripts metadata, names);
* **Type and Attribute strategies** (e.g. Warrior, Dragon, FIRE), built from cards *without* an
  engine of their own; archetypes that form an engine in the pool belong to their own strategy;
* **Level / Rank** (Rank N Xyz);
* **mechanics:** Synchro (Tuners, Synchros and the non-Tuners that belong with them: a specific
  link, the same archetype, or an archetype-free body), Fusion and Ritual (enablers and the
  monsters they can summon), Link, Pendulum;
* **themes:** Tribute Summon, Normal Monster beatdown, burn, control / Traps, Graveyard. A theme
  needs a way to win: at least 10 monster copies among its members (hand traps don't count);
* **mixed engines:** two archetypes only when they genuinely share a strategy, i.e. at least two
  search / summon / requirement links between them (or one link plus three strong relations).
  Sharing a Type, Attribute or Level is not enough.

Strategies are ranked by:
* available core copies;
* internal relationships (from the Deck Advisor's relationship index) and the share of
  connected cards;
* starters, searchers, bosses and supporting cards;
* conflicts and dead cards inside the core;
* named cards the core references but you don't own.

If mechanics are required, a strategy must meet them **with its own eligible cards**; other
strategies are skipped with a note ("cannot meet required Synchro with its own cards").

### Strategy-first eligibility (no unrelated engines)

For every strategy each card of the pool gets one class:

| Class | Meaning | Used |
|---|---|---|
| core | the strategy's members | always |
| support | relates to ≥ 25 % of the members, or a member searches / summons / needs it, it searches / summons / needs a member, or it is narrow Extra Deck material for a member | yes |
| generic interaction | hand traps, removal, draw usable by any deck (no archetype, or a staple family such as Trap Holes) | yes |
| filler | no relation and no engine of its own | only when nothing else is left; reported |
| other engine | a card of another archetype with ≥ 3 cards in the pool (or locked to one) without specific support evidence | **never** |

* **Support for cards of another engine needs specific evidence:** a named or archetype-specific
  search / summon / requirement, narrow material requirements, or at least two members pointing at
  it. Type-based search targets ("a Winged Beast monster") and generic material requirements
  ("1+ non-Tuner monsters") are not enough. A lone card of some archetype is not another engine.
* **Requirements on narrow groups** (e.g. tributing a Winged Beast) make a card dead in a deck
  without such monsters.
* **No padding:** when a strategy cannot reach 40 cards with eligible cards, the deck is reported
  as incomplete, or with labelled filler. It never borrows an unrelated archetype.
* **Win condition:** a deck with fewer than 8 monsters and fewer than 6 burn cards gets a note and a
  halved score.

Every proposal shows its **composition** (copies per class) and **static engine routes**:
starter → searched / summoned card → payoff, up to three steps over search, summon and material
links, marked *unverified* until the engine reproduces one.

### Optimisation (hybrid, bounded)

Integer programming and genetic search were considered. The problem has a non-linear,
interaction-heavy objective, and most collections contain a few hundred to a few thousand
distinct cards, so a hybrid of seeded greedy construction and bounded local search gave the best
quality per second on 2 vCPUs.

1. **Pool matrices** over the eligible pool only (n distinct cards, at most 3,000), built from the
   existing index. Larger pools use **staged, engine-aware selection**:
   * the selected archetype's neighbourhood and the required mechanics first;
   * then complete engine neighbourhoods (members, the cards they name, the cards naming them, the
     archetype's Extra Deck monsters), so an engine is kept whole or not at all;
   * then the remaining slots by connectivity.

   The matrices:
   * `W[a,b]`: synergy;
   * `T[a,b]`: search / Summon targets and specific requirements (an archetype-specific discard
     or banish cost, "if you control a …");
   * `C[a,b]`: conflicts (Special Summon / activation locks scaled by duration, floodgates
     against the Graveyard);
   * roles, and Extra Deck material rows.
2. **Objective** (exact, vectorised):
   * synergy with diminishing returns and copy decay;
   * role coverage with goal-dependent targets;
   * exact hypergeometric starter consistency;
   * cohesion and strategy adherence;
   * penalties for dead cards, conflicts and unmet requirements;
   * Extra Deck material fit (Synchro Levels must be reachable; Fusion Monsters need an
     enabler);
   * optional terms: collection utilisation, nostalgia (older first release), cost of missing
     copies;
   * **engine graph of the complete deck:**
     * the share of starter copies with a route to a payoff, and how many payoffs are reachable;
     * alternative routes;
     * competition for the Normal Summon (too many starters that need it);
     * a filler penalty.

   Off-strategy cards count only partly for synergy and roles, which keeps proposals distinct.
3. **Construction:**
   * Start from the strategy core plus required-mechanic enablers.
   * Add one copy at a time. The marginal value of *every* candidate is computed against the
     current deck in one matrix operation, the best six are scored exactly, and the best is
     added.
   * The Extra Deck is chosen against the Main Deck's actual materials, then the Main Deck is
     re-optimised.
4. **Local search** swaps the weakest copy for the best candidate until there is no
   improvement, the effort's time budget is used up, or the job is cancelled. *Deep* adds
   seeded, annealing-style moves. Everything is reproducible for a given seed.
5. **Hard constraints** are enforced in every move and never traded off:
   * availability (ownership, eligibility, reservations, other decks' allocations);
   * banlist limits;
   * classification rules;
   * sizes.

   If the pool cannot fill the Main Deck, the deck is returned as **incomplete** with the reason;
   it is never filled with forbidden, unowned or unrelated cards.

### Diversity

Candidates from several strategies (2–4× the requested count, by effort) are ranked by quality,
then selected with a maximal-marginal-relevance rule on card-set overlap (Jaccard):

| Diversity | Overlap penalty | Max overlap |
|---|---|---|
| Highest quality | 0.2 | 0.85 |
| Balanced | 0.8 | 0.6 |
| Maximum diversity | 1.4 | 0.4 |
| Variants of one archetype | 0.3 | 0.85 (seeded core subsets of the same strategy) |

If the collection supports fewer meaningful decks, fewer are returned with an explanation.

### Goals

Balanced, maximum synergy, maximum consistency, combo, control, aggressive, burn, defensive,
competitive-oriented, casual, nostalgia, maximum collection utilisation, budget, selected
archetype, mixed archetype and selected mechanic. Each changes objective weights and role
targets; selected archetypes and mechanics also filter and order the strategies. No deck is
labelled "tournament competitive".

## Quality and validation

Each deck reports:
* **exact hypergeometric probabilities:** ≥1 starter in 5 and 6 cards, ≥1 searcher, ≥1
  interruption;
* **reproducible Monte Carlo** (20,000 hands, fixed seed): no starter or searcher, brick hand
  (two high-impact cards without a starter), starter plus follow-up, duplicate situational
  cards;
* interaction density, resource cards, cohesion, conflicts, dead cards;
* a heuristic quality score (0–100).

These depend on the heuristic role classification and are **not win probabilities**.

**Independent validation.** Every final proposal is re-checked by a validator that does not use
the optimiser: ownership, historical pool, classifications, banlist, sizes and copy limits.
A proposal that fails is withheld and logged.

### Budgets and engine analysis (optional; needs the duel engine)

| Budget | Static search | Engine | Improvement | Time limit |
|---|---|---|---|---|
| Fast | greedy | – | – | 10 s |
| Balanced | + local search | opening hands (100) for the best 3 | – | 30 s |
| Advanced | + annealing | opening hands; multi-step lines for the best 3 (12 hands, beam 3, 6 actions) | 1 round | 150 s |
| Expert | longer annealing | 200 opening hands; lines for the best 5 (30 hands, beam 4, 8 actions) | up to 3 rounds | 600 s |
| Custom | your time, hands, beam, depth, rounds, decks | | | 10–1800 s |

Everything runs in the background worker and can be cancelled. Longer budgets are only used when
selected; *Test opening hands* on a proposal runs 200 hands plus 20 explored first turns.

**Multi-step lines.**
* **How:** the duel worker explores the first player's turn with the real rules engine. It runs a
  beam search over the player's own Main Phase decisions; every branch is a deterministic replay of
  the decisions so far from the same seed, because duels cannot be cloned. Targets, zones and
  positions follow a fixed policy.
* **Measured per deck:**
  * boss monster reached (a payoff, an Extra Deck monster or ATK ≥ 2500 on the field);
  * starters executed;
  * cards searched;
  * Extra Deck summons and monsters on the board;
  * set and held interaction;
  * cards left in hand;
  * damage dealt;
  * different boss endings (alternative routes).
* **Recovery:** the same hands are replayed against an opponent holding hand traps (Ash Blossom,
  Effect Veiler, Ghost Ogre, Ghost Belle) that answers the first response window.
* **Engine score:** depends on the goal (combo, control, burn, defensive, aggressive, …).

Scope: first turn, going first, bounded beam. It shows legal lines the engine executed within the
budget; it is **not** proof of the strongest line and not a win rate. Basic AI win rates are never
used.

**Iterative optimisation (Advanced and above).**
1. The best proposals are rebuilt with the same strategy while avoiding cards that were drawn
   repeatedly but used by no measured best line, or that were never legally playable. Core cards
   are kept unless never playable.
2. Each variant is measured on the same seeds.
3. A variant replaces the proposal only if the goal-specific engine score improves by more than
   0.03 without a boss-rate drop beyond one standard error.

The proposal then shows:
* the original deck (*Show original deck*);
* changed cards and quantities with reasons;
* improvement metrics, confidence and limitations.

The search keeps the best result so far, uses reproducible seeds, respects the time limit and can
be cancelled.

## Independent evaluation against the previous version

**Setup.**
* **Versions:** this branch against the first published version (`3400447`), in a separate worktree.
* **Scenarios:**
  * historical 5DS3 + Synchro;
  * a Duel Monsters era pool;
  * Synchro (Synchron + Blackwing);
  * Fusion (HERO);
  * modern combo (Branded / Despia);
  * control (Gladiator Beast + traps);
  * burn (Volcanic);
  * no Extra Deck (Monarch);
  * a collection with four unrelated engines.
* **Seeds:** held-out generation seeds (9201+) not used during development.
* **Same requests for both versions.**
* **Measurement:** every deck of every version is measured by the *same* code:
  * the independent validator;
  * 100 engine-dealt opening hands;
  * multi-step engine lines on 48 hands against both opponents.

  The measurement seed differs from every seed the Advanced optimisation used, so optimised decks
  are measured on hands they were not tuned on.
* **Units:** values are means over decks ± standard error. "Engines mixed" counts decks that contain
  ≥ 4 copies of each of two archetype families that share no card and do not name each other.

| Metric (per deck, mean ± SE) | 3400447 | new, Balanced | new, Advanced |
|---|---|---|---|
| constraint violations | 0.00 ± 0.00 (n=17) | 0.00 ± 0.00 (n=16) | 0.00 ± 0.00 (n=17) |
| decks mixing ≥2 unrelated engines | 59% ± 12% (n=17) | 19% ± 10% (n=16) | 18% ± 10% (n=17) |
| legal opening play % (100 hands) | 97.53 ± 1.07 (n=17) | 97.44 ± 1.13 (n=16) | 95.76 ± 1.96 (n=17) |
| starter executed | 64% ± 8% (n=17) | 61% ± 8% (n=16) | 59% ± 8% (n=17) |
| boss monster reached | 25% ± 8% (n=17) | 25% ± 8% (n=16) | 26% ± 7% (n=17) |
| boss reached after interruption | 21% ± 7% (n=17) | 21% ± 7% (n=16) | 22% ± 7% (n=17) |
| Extra Deck summons | 0.23 ± 0.08 (n=17) | 0.26 ± 0.09 (n=16) | 0.26 ± 0.08 (n=17) |
| monsters on board | 1.29 ± 0.05 (n=17) | 1.26 ± 0.07 (n=16) | 1.21 ± 0.08 (n=17) |
| interaction held | 1.85 ± 0.24 (n=17) | 2.11 ± 0.22 (n=16) | 2.25 ± 0.24 (n=17) |
| cards left in hand | 3.33 ± 0.11 (n=17) | 3.38 ± 0.13 (n=16) | 3.26 ± 0.13 (n=17) |
| cards searched | 0.51 ± 0.11 (n=17) | 0.53 ± 0.12 (n=16) | 0.52 ± 0.11 (n=17) |
| different boss endings | 0.35 ± 0.13 (n=17) | 0.38 ± 0.14 (n=16) | 0.38 ± 0.13 (n=17) |
| cards unused in all measured lines | 1.59 ± 0.36 (n=17) | 1.25 ± 0.34 (n=16) | 1.12 ± 0.32 (n=17) |
| never playable cards | 1.24 ± 0.29 (n=17) | 0.94 ± 0.28 (n=16) | 1.00 ± 0.27 (n=17) |
| goal-specific engine score | 0.94 ± 0.14 (n=17) | 1.00 ± 0.15 (n=16) | 1.01 ± 0.14 (n=17) |
| diversity: mean pairwise card overlap (lower = more diverse) | 0.34 ± 0.04 (n=15 pairs) | 0.25 ± 0.03 (n=14 pairs) | 0.27 ± 0.04 (n=15 pairs) |
| generation time per scenario | 0.3 s, peak RSS 79.4 MB | 0.2 s, peak RSS 81.3 MB | 40.9 s |

| Scenario | Version | Decks | Engines mixed | Boss reached | After interruption | Starter executed | Engine score | Unused cards |
|---|---|---|---|---|---|---|---|---|
| historical 5DS3 cut-off, Synchro required, Xyz/Pendulum/Link forbidden | 3400447 | 3 | 3 | 8% | 8% | 65% | 0.50 | 1.67 |
|  | new, Balanced | 3 | 1 | 6% | 6% | 40% | 0.51 | 1.67 |
|  | new, Advanced | 3 | 1 | 17% | 17% | 46% | 0.73 | 1.67 |
| classic Duel Monsters era (to 2005-07-31) | 3400447 | 2 | 0 | 6% | 1% | 15% | 0.63 | 1.00 |
|  | new, Balanced | 1 | 0 | 0% | 0% | 19% | 0.39 | 2.00 |
|  | new, Advanced | 1 | 0 | 4% | 2% | 19% | 0.43 | 1.00 |
| Synchro (Synchron + Blackwing), Synchro required | 3400447 | 2 | 2 | 22% | 22% | 32% | 0.89 | 1.50 |
|  | new, Balanced | 2 | 1 | 28% | 30% | 34% | 1.00 | 1.50 |
|  | new, Advanced | 2 | 1 | 28% | 30% | 34% | 1.00 | 1.50 |
| Fusion (HERO) | 3400447 | 1 | 0 | 67% | 50% | 88% | 1.71 | 0.00 |
|  | new, Balanced | 1 | 0 | 58% | 38% | 85% | 1.60 | 0.00 |
|  | new, Advanced | 1 | 0 | 58% | 38% | 85% | 1.60 | 0.00 |
| modern combo (Branded / Despia), goal combo | 3400447 | 1 | 0 | 35% | 21% | 90% | 1.13 | 0.00 |
|  | new, Balanced | 1 | 0 | 19% | 12% | 83% | 0.80 | 0.00 |
|  | new, Advanced | 1 | 0 | 12% | 8% | 83% | 0.68 | 0.00 |
| control (Gladiator Beast + traps), goal control | 3400447 | 1 | 0 | 0% | 0% | 98% | 0.93 | 0.00 |
|  | new, Balanced | 1 | 0 | 0% | 0% | 100% | 0.98 | 0.00 |
|  | new, Advanced | 1 | 0 | 0% | 0% | 100% | 0.98 | 0.00 |
| burn (Volcanic), goal burn | 3400447 | 1 | 0 | 17% | 10% | 83% | 0.84 | 0.00 |
|  | new, Balanced | 1 | 0 | 8% | 2% | 81% | 0.78 | 1.00 |
|  | new, Advanced | 1 | 0 | 12% | 8% | 81% | 0.80 | 1.00 |
| no Extra Deck (Monarch) | 3400447 | 1 | 0 | 0% | 0% | 12% | 0.71 | 3.00 |
|  | new, Balanced | 1 | 0 | 0% | 0% | 25% | 0.68 | 4.00 |
|  | new, Advanced | 2 | 0 | 0% | 0% | 12% | 0.70 | 2.00 |
| four unrelated engines in one collection | 3400447 | 5 | 5 | 44% | 40% | 87% | 1.24 | 2.80 |
|  | new, Balanced | 5 | 1 | 49% | 43% | 80% | 1.44 | 1.00 |
|  | new, Advanced | 5 | 1 | 49% | 42% | 79% | 1.43 | 1.00 |


**Findings.**
* **Hard constraints:** no violations in any version.
* **Strategic coherence:** clearly better. Decks mixing unrelated engines drop from 59 % to 19 %. The
  remaining cases are a validated FIRE strategy (Salamangreat + Volcanic, linked by FIRE-specific
  searches and materials) and Synchro mechanic decks (Blackwing + Junk Synchron).
* **More diverse** (card overlap 0.34 → 0.25), with **fewer unused and never-playable cards**.
* **Engine-measured strength (boss reached, starters executed, recovery):** no significant overall
  difference. The heuristic objective improved strategic coherence, not measured first-turn power.
  * Per scenario, differences go both ways: four engines 44 → 49 %, Synchro 22 → 28 %, 5DS3 with
    Advanced 8 → 17 %; modern combo 35 → 19 %, burn 17 → 8 %.
  * Per-deck results rest on 48 hands (SE ≈ 7 percentage points), so most single-scenario
    differences are within noise.
  * The modern-combo drop has a concrete cause. The new staple choice includes Pot of Duality, which
    forbids Special Summons for the turn, and the static conflict model does not yet capture that
    restriction.
* **Advanced:** after the change to confirmed adoption it replaced 1 of 9 proposals. An earlier,
  laxer rule (adopt at +0.03 on 12 hands) overfitted its own hands and made two decks worse on
  independent hands. That rule was replaced by a paired test plus an independent confirmation run.

**Example decks** (the first two proposals; all lists are generated, nothing is hand-written):

### Historical 5DS3, Synchro required

**3400447 – Gladiator / Gladiator Beast** (strategy "Gladiator"; engines in deck: Blackwing, Gladiator Beast; boss 2 %, after interruption 2 %)
* Main (40): 3× Blackwing - Kalut the Moon Shadow; 3× Gladiator Beast Bestiari; 3× Gladiator Beast Laquari; 3× Gladiator Beast War Chariot; 2× Black Whirlwind; 2× Blackwing - Gale the Whirlwind; 2× Gearfried the Iron Knight; 2× Gladiator Beast Darius; 2× Gladiator Beast Equeste; 2× Gladiator Beast Hoplomus; 2× Gladiator Beast Murmillo; 2× Gladiator Beast Secutor; 2× Gladiator Proving Ground; 2× Icarus Attack; 2× Test Tiger; 1× Blackwing - Vayu the Emblem of Honor; 1× Dark Hole; 1× Debris Dragon; 1× Exiled Force; 1× Gladiator Beast Andal; 1× Gladiator Beast Retiari
* Extra (8): 2× Gladiator Beast Gyzarus; 1× Black Rose Dragon; 1× Black-Winged Dragon; 1× Blackwing Armed Wing; 1× Blackwing Armor Master; 1× Gladiator Beast Heraklinos; 1× Stardust Dragon

**3400447 – Blackwing / Gladiator** (strategy Synchro; engines in deck: Blackwing, Gladiator Beast, Warrior; boss 21 %, after interruption 21 %)
* Main (40): 3× Blackwing - Bora the Spear; 3× Blackwing - Gale the Whirlwind; 3× Blackwing - Kalut the Moon Shadow; 3× Junk Synchron; 3× Marauding Captain; 2× Black Whirlwind; 2× Blackwing - Blizzard the Far North; 2× Blackwing - Shura the Blue Flame; 2× Delta Crow - Anti Reverse; 2× Gearfried the Iron Knight; 2× Gladiator Beast Bestiari; 2× Gladiator Beast Hoplomus; 2× Gladiator Beast Murmillo; 2× Gladiator Proving Ground; 1× Blackwing - Vayu the Emblem of Honor; 1× Command Knight; 1× D.D. Warrior Lady; 1× Debris Dragon; 1× Gladiator Beast Retiari; 1× Reinforcement of the Army; 1× Warrior Dai Grepher
* Extra (9): 2× Junk Warrior; 2× Stardust Dragon; 1× Black Rose Dragon; 1× Black-Winged Dragon; 1× Blackwing Armed Wing; 1× Blackwing Armor Master; 1× Gladiator Beast Gyzarus

**this version (Balanced) – Gladiator / Gladiator Beast** (strategy "Gladiator"; engines in deck: Gladiator Beast; boss 0 %, after interruption 0 %)
* Main (40): 3× Gladiator Beast Bestiari; 3× Gladiator Beast Laquari; 3× Gladiator Beast War Chariot; 2× Gearfried the Iron Knight; 2× Gladiator Beast Darius; 2× Gladiator Beast Equeste; 2× Gladiator Beast Hoplomus; 2× Gladiator Beast Murmillo; 2× Gladiator Beast Secutor; 2× Gladiator Proving Ground; 2× Mirror Force; 2× Mystical Space Typhoon; 2× Test Tiger; 2× Torrential Tribute; 1× Compulsory Evacuation Device; 1× Debris Dragon; 1× Exiled Force; 1× Gladiator Beast Andal; 1× Gladiator Beast Retiari; 1× Icarus Attack; 1× Junk Synchron; 1× Raigeki; 1× Reinforcement of the Army
* Extra (6): 2× Gladiator Beast Gyzarus; 1× Black Rose Dragon; 1× Black-Winged Dragon; 1× Gladiator Beast Heraklinos; 1× Stardust Dragon

**this version (Balanced) – Blackwing / Junk** (strategy Synchro; engines in deck: Blackwing, Warrior; boss 17 %, after interruption 17 %)
* Main (40): 3× Blackwing - Bora the Spear; 3× Blackwing - Gale the Whirlwind; 3× Blackwing - Kalut the Moon Shadow; 3× Junk Synchron; 3× Marauding Captain; 2× Black Whirlwind; 2× Blackwing - Blizzard the Far North; 2× Blackwing - Shura the Blue Flame; 2× Card Trooper; 2× Gearfried the Iron Knight; 2× Quillbolt Hedgehog; 2× Test Tiger; 2× Tuningware; 2× Warrior Dai Grepher; 1× Blackwing - Vayu the Emblem of Honor; 1× Debris Dragon; 1× Delta Crow - Anti Reverse; 1× Exiled Force; 1× Icarus Attack; 1× Indomitable Fighter Lei Lei; 1× Reinforcement of the Army
* Extra (8): 2× Junk Warrior; 2× Stardust Dragon; 1× Black Rose Dragon; 1× Black-Winged Dragon; 1× Blackwing Armed Wing; 1× Blackwing Armor Master

**this version (Advanced) – Gladiator / Gladiator Beast** (strategy "Gladiator"; engines in deck: Gladiator Beast; boss 0 %, after interruption 0 %)
* Main (40): 3× Gladiator Beast Bestiari; 3× Gladiator Beast Laquari; 3× Gladiator Beast War Chariot; 3× Mirror Force; 2× Gearfried the Iron Knight; 2× Gladiator Beast Darius; 2× Gladiator Beast Equeste; 2× Gladiator Beast Hoplomus; 2× Gladiator Beast Murmillo; 2× Gladiator Beast Secutor; 2× Gladiator Proving Ground; 2× Mystical Space Typhoon; 2× Test Tiger; 1× Compulsory Evacuation Device; 1× Debris Dragon; 1× Exiled Force; 1× Gladiator Beast Andal; 1× Gladiator Beast Retiari; 1× Icarus Attack; 1× Junk Synchron; 1× Raigeki; 1× Reinforcement of the Army; 1× Torrential Tribute
* Extra (6): 2× Gladiator Beast Gyzarus; 1× Black Rose Dragon; 1× Black-Winged Dragon; 1× Gladiator Beast Heraklinos; 1× Stardust Dragon

**this version (Advanced) – Blackwing / Junk** (strategy Synchro; engines in deck: Blackwing, Warrior; boss 17 %, after interruption 17 %)
* Main (40): 3× Blackwing - Bora the Spear; 3× Blackwing - Gale the Whirlwind; 3× Blackwing - Kalut the Moon Shadow; 3× Junk Synchron; 3× Marauding Captain; 2× Black Whirlwind; 2× Blackwing - Blizzard the Far North; 2× Blackwing - Shura the Blue Flame; 2× Gearfried the Iron Knight; 2× Indomitable Fighter Lei Lei; 2× Quillbolt Hedgehog; 2× Test Tiger; 2× Tuningware; 2× Warrior Dai Grepher; 1× Blackwing - Vayu the Emblem of Honor; 1× Card Trooper; 1× Debris Dragon; 1× Delta Crow - Anti Reverse; 1× Exiled Force; 1× Icarus Attack; 1× Reinforcement of the Army
* Extra (8): 2× Junk Warrior; 2× Stardust Dragon; 1× Black Rose Dragon; 1× Black-Winged Dragon; 1× Blackwing Armed Wing; 1× Blackwing Armor Master

### Four unrelated engines

**3400447 – Volcanic / Blackwing – Volcanic Doomfire** (strategy "Volcanic" + "Blackwing"; engines in deck: Blackwing, Volcanic; boss 19 %, after interruption 19 %)
* Main (40): 3× Blackwing - Bora the Spear; 3× Blackwing - Gale the Whirlwind; 3× Blackwing - Kalut the Moon Shadow; 3× Volcanic Rocket; 3× Volcanic Trooper; 2× Black Whirlwind; 2× Blackwing - Blizzard the Far North; 2× Blackwing - Shura the Blue Flame; 2× Blaze Accelerator Reload; 2× Volcanic Blaze Accelerator; 2× Volcanic Emperor; 2× Volcanic Rimfire; 2× Volcanic Scattershot; 2× Volcanic Slicer; 1× Blackwing - Elphin the Raven; 1× Blackwing - Sirocco the Dawn; 1× Blackwing - Vayu the Emblem of Honor; 1× Delta Crow - Anti Reverse; 1× Volcanic Doomfire; 1× Volcanic Inferno; 1× Volcanic Recharge
* Extra (7): 1× Black-Winged Dragon; 1× Blackwing Armed Wing; 1× Blackwing Armor Master; 1× Salamangreat Heatleo; 1× Salamangreat Raging Phoenix; 1× Salamangreat Sunlight Wolf; 1× Stardust Dragon

**3400447 – Salamangreat / Volcanic – Volcanic Doomfire** (strategy "Salamangreat" + "Volcanic"; engines in deck: Salamangreat, Volcanic; boss 92 %, after interruption 77 %)
* Main (40): 3× Salamangreat Foxy; 3× Salamangreat Gazelle; 3× Salamangreat of Fire; 3× Volcanic Rocket; 3× Volcanic Trooper; 2× Blaze Accelerator Reload; 2× Salamangreat Circle; 2× Salamangreat Fowl; 2× Salamangreat Meer; 2× Salamangreat Spinny; 2× Volcanic Blaze Accelerator; 2× Volcanic Emperor; 2× Volcanic Rimfire; 2× Volcanic Scattershot; 1× Salamangreat Jack Jaguar; 1× Salamangreat Rage; 1× Salamangreat Sanctuary; 1× Volcanic Doomfire; 1× Volcanic Inferno; 1× Volcanic Recharge; 1× Volcanic Slicer
* Extra (3): 1× Salamangreat Balelynx; 1× Salamangreat Raging Phoenix; 1× Salamangreat Sunlight Wolf

**this version (Balanced) – Salamangreat / Volcanic – Volcanic Doomfire** (strategy Link; engines in deck: Salamangreat, Volcanic; boss 90 %, after interruption 77 %)
* Main (40): 3× Ash Blossom & Joyous Spring; 3× Salamangreat Foxy; 3× Salamangreat Gazelle; 3× Salamangreat of Fire; 3× Volcanic Rocket; 3× Volcanic Trooper; 2× Blaze Accelerator Reload; 2× Salamangreat Circle; 2× Salamangreat Fowl; 2× Salamangreat Meer; 2× Salamangreat Spinny; 2× Volcanic Emperor; 2× Volcanic Rimfire; 2× Volcanic Scattershot; 1× Salamangreat Jack Jaguar; 1× Salamangreat Rage; 1× Salamangreat Sanctuary; 1× Volcanic Doomfire; 1× Volcanic Inferno; 1× Volcanic Slicer
* Extra (5): 1× Black-Winged Dragon; 1× Salamangreat Balelynx; 1× Salamangreat Raging Phoenix; 1× Salamangreat Sunlight Wolf; 1× Stardust Dragon

**this version (Balanced) – Volcanic / Blaze Accelerator – Volcanic Doomfire** (strategy "Volcanic"; engines in deck: Volcanic; boss 27 %, after interruption 15 %)
* Main (40): 3× Blaze Accelerator Reload; 3× Effect Veiler; 3× Infinite Impermanence; 3× Volcanic Rocket; 3× Volcanic Shell; 3× Volcanic Trooper; 2× Mirror Force; 2× Twin Twisters; 2× Volcanic Blaze Accelerator; 2× Volcanic Emperor; 2× Volcanic Rimfire; 2× Volcanic Scattershot; 2× Volcanic Slicer; 1× Blaze Accelerator; 1× Compulsory Evacuation Device; 1× Night Beam; 1× Torrential Tribute; 1× Tri-Blaze Accelerator; 1× Volcanic Doomfire; 1× Volcanic Inferno; 1× Volcanic Recharge
* Extra (4): 1× Black-Winged Dragon; 1× Salamangreat Raging Phoenix; 1× Salamangreat Sunlight Wolf; 1× Stardust Dragon

**this version (Advanced) – Salamangreat / Volcanic – Volcanic Doomfire** (strategy Link; engines in deck: Salamangreat, Volcanic; boss 90 %, after interruption 77 %)
* Main (40): 3× Ash Blossom & Joyous Spring; 3× Salamangreat Foxy; 3× Salamangreat Gazelle; 3× Salamangreat of Fire; 3× Volcanic Rocket; 3× Volcanic Trooper; 2× Blaze Accelerator Reload; 2× Salamangreat Circle; 2× Salamangreat Fowl; 2× Salamangreat Meer; 2× Salamangreat Spinny; 2× Volcanic Emperor; 2× Volcanic Rimfire; 2× Volcanic Scattershot; 1× Salamangreat Jack Jaguar; 1× Salamangreat Rage; 1× Salamangreat Sanctuary; 1× Volcanic Doomfire; 1× Volcanic Inferno; 1× Volcanic Slicer
* Extra (5): 1× Black-Winged Dragon; 1× Salamangreat Balelynx; 1× Salamangreat Raging Phoenix; 1× Salamangreat Sunlight Wolf; 1× Stardust Dragon

**this version (Advanced) – Volcanic / Blaze Accelerator – Volcanic Doomfire** (strategy "Volcanic"; engines in deck: Volcanic; boss 31 %, after interruption 17 %)
* Main (40): 3× Blaze Accelerator Reload; 3× Effect Veiler; 3× Mirror Force; 3× Volcanic Rocket; 3× Volcanic Shell; 3× Volcanic Trooper; 2× Twin Twisters; 2× Volcanic Blaze Accelerator; 2× Volcanic Emperor; 2× Volcanic Rimfire; 2× Volcanic Scattershot; 2× Volcanic Slicer; 1× Blaze Accelerator; 1× Compulsory Evacuation Device; 1× Cosmic Cyclone; 1× Mystical Space Typhoon; 1× Night Beam; 1× Raigeki; 1× Tri-Blaze Accelerator; 1× Volcanic Doomfire; 1× Volcanic Inferno; 1× Volcanic Recharge
* Extra (4): 1× Black-Winged Dragon; 1× Salamangreat Raging Phoenix; 1× Salamangreat Sunlight Wolf; 1× Stardust Dragon

### Modern combo (Branded)

**3400447 – Branded / Despia** (strategy Fusion; engines in deck: Branded; boss 35 %, after interruption 21 %)
* Main (40): 3× Aluber the Jester of Despia; 3× Ash Blossom & Joyous Spring; 3× Fallen of Albaz; 3× Infinite Impermanence; 3× Mystical Space Typhoon; 2× Bottomless Trap Hole; 2× Call of the Haunted; 2× Cosmic Cyclone; 2× Despian Tragedy; 2× Effect Veiler; 2× Twin Twisters; 1× Branded Banishment; 1× Branded Fusion; 1× Branded Lost; 1× Branded Opening; 1× Branded Retribution; 1× Branded in High Spirits; 1× Branded in Red; 1× Compulsory Evacuation Device; 1× Dark Hole; 1× Night Beam; 1× Raigeki; 1× Torrential Tribute; 1× Tri-Brigade Mercourier
* Extra (1): 1× Lubellion the Searing Dragon

**this version (Balanced) – Branded / Despia** (strategy Fusion; engines in deck: Branded; boss 19 %, after interruption 12 %)
* Main (40): 3× Aluber the Jester of Despia; 3× Fallen of Albaz; 3× Infinite Impermanence; 3× Mystical Space Typhoon; 2× Cosmic Cyclone; 2× Despian Tragedy; 2× Effect Veiler; 2× Pot of Duality; 2× Sakuretsu Armor; 2× Smashing Ground; 2× Twin Twisters; 1× Branded Banishment; 1× Branded Fusion; 1× Branded Lost; 1× Branded Opening; 1× Branded Retribution; 1× Branded in High Spirits; 1× Branded in Red; 1× Call of the Haunted; 1× Compulsory Evacuation Device; 1× Dark Hole; 1× Night Beam; 1× Raigeki; 1× Torrential Tribute; 1× Tri-Brigade Mercourier
* Extra (1): 1× Lubellion the Searing Dragon

**this version (Advanced) – Branded / Despia** (strategy Fusion; engines in deck: Branded; boss 12 %, after interruption 8 %)
* Main (40): 3× Aluber the Jester of Despia; 3× Fallen of Albaz; 3× Infinite Impermanence; 3× Mystical Space Typhoon; 2× Book of Moon; 2× Cosmic Cyclone; 2× Despian Tragedy; 2× Effect Veiler; 2× Pot of Duality; 2× Twin Twisters; 1× Book of Eclipse; 1× Branded Banishment; 1× Branded Fusion; 1× Branded Lost; 1× Branded Opening; 1× Branded Retribution; 1× Branded in High Spirits; 1× Branded in Red; 1× Compulsory Evacuation Device; 1× Dimensional Prison; 1× Monster Reborn; 1× Night Beam; 1× Raigeki; 1× Torrential Tribute; 1× Tri-Brigade Mercourier; 1× Upstart Goblin
* Extra (1): 1× Lubellion the Searing Dragon




## Simulated duels (roadmap phase C)

With the effort **Expert** (or a custom budget with simulated duels) the best proposals also play whole duels,
through the shared simulation of the strategic AI (`src/services/strategy/simulation.py`, docs/StrategicAI.md):

- **Measurement.** The best three proposals each play against two opponents: the decks the user chose for it
  (`gauntlet`, up to five of the own deck library), then the other proposals of the run. Every seed is played from
  both sides; both sides are played by the computer opponent at level easy (planning costs time, and the budget is
  the run's). The result is shown as won, lost and drawn, the share of the decided duels, and its 95 % range
  (Wilson): with a few duels the range is wide, and the page says so. No proposal is called competitive or strong
  because of it: the duels are between computer opponents, not people.
- **Optimisation.** An improvement round keeps a variant only if it is better on the measured first turns (paired,
  beyond noise), confirmed on hands it was never optimised on, **and** wins the direct comparison against the deck
  it would replace: the same seeds from both sides, more wins than losses. A comparison that did not finish in the
  time left does not count as a win. Every attempt, kept or not, is in `optimization_log` with what was measured.
- **Bounds.** Duels never change a deck, so every hard constraint (ownership, prices, ban list, history) stays as
  validated before; prices that are unknown are still never free. The stage runs within the run's time budget, stops
  when the job is cancelled or the time is up and keeps what it measured (`stopped`), and runs inside the
  simulation's limits (one simulation per account, `OPENYUGI_SIMULATIONS` for the server, the memory budget's slot
  for expensive work). A deck of the gauntlet that is gone or unreadable is left out.

Before this, the engine's measurements of a proposal (the searched first turns, what an improvement round changed)
were computed but not part of the answer of the API; they are now (`engine`, `optimization`, `optimization_log`).

## Automatic index synchronisation

There are three indexes, each refreshed only when its own inputs change:

| Index | Inputs | Refresh |
|---|---|---|
| Card relationship index (Deck Advisor) | relationship-relevant card fields, duel resources | child process, ~7 s; never for collection or price changes |
| Historical edition index | release sources, YAML Yugi, card database | child process, ~2 s |
| Collection availability | `data/collections/*` | in the server: only changed files (stat, then content hash); revision +1 |

**Triggers:**
* **Every collection or deck write:** `persistence` publishes on a central change feed, so the UI,
  scanner, Bulk Add, imports, the REST API and other browser sessions all reach it without
  page-specific code. Repeated writes are combined (2 s debounce); a write during a refresh
  causes another refresh afterwards.
* **Opening the Deck Advisor or the Deck Generator.**
* **Periodic background check:** default every 5 minutes; 1/5/10/15/30/60 selectable. It needs no
  browser, respects `OPENYUGI_DISABLE_SCHEDULER`, and costs about 0.5 ms when nothing changed.

The collection revision is persisted (`data/advisor/sync_state.json`) and survives restarts;
changes made while the server was down are detected by content hash. A file that cannot be read
keeps its last valid state, and the error is shown. Price-only updates invalidate price-dependent
results but never rebuild the relationship index.

**Settings → Deck Advisor & Generator data:**
* the five switches and the interval;
* status: collection revision and contents, last check and duration, last update, last
  collection refresh, index versions, release-date coverage, pending changes, errors;
* *Refresh collection availability*, *Check all indexes* and *Rebuild all indexes* (separate
  actions).

## Performance

Measured in a Debian 12 container limited to **2 vCPU / 4 GB** (`docker --cpus=2 --memory=4g`,
Python 3.11) with the real card database (13,700 cards) and the edition index (3,538 products).
Engine validation needs the compiled duel engine and was measured separately on the host.

| Operation | Collection (distinct cards) | Time | Peak memory |
|---|---|---|---|
| Collection analysis | 134 / 1,983 / 7,920 (capped to 3,000) | 0.35 s / 0.8 s / 1.4 s | worker 63 / 112 / 189 MB |
| Fast, 5 decks | 134 / 1,983 / 7,920 | 0.8 s / 1.4 s / 2.4 s | worker 75 / 131 / 201 MB |
| Balanced, 5 decks | 134 / 1,983 / 7,920 | 1.6 s / 2.3 s / 3.5 s | worker 75 / 129 / 202 MB |
| Balanced, 5DS3 + Synchro required | 109 / 507 / 2,106 eligible | 1.1 s / 1.9 s / 2.3 s | ≤ 133 MB |
| Deep, 5 decks (time budget 90 s) | 1,983 / 7,920 | 52 s / 53 s | 131 / 201 MB |
| Balanced + engine validation (3 × 100 hands), host | 134 | 4.5–5.6 s | engine worker |
| Deep + engine validation (5 × 200 hands + re-optimisation), host | 109 | 82 s | engine worker |
| Fast, 5 decks, while the relationship and edition indexes rebuild | 1,983 | 2.3 s | – |

Engine budgets (host, duel engine installed; the engine bundle is built for the host, so this part
was not measured in the container):

| Budget | Collection | Time (whole job) |
|---|---|---|
| Advanced (lines for the best 3, one improvement round with confirmation) | 38–87 cards (9 scenarios) | 12–87 s, mean 41 s |
| Multi-step lines, 20 hands × 2 opponents, beam 3, 6 actions | one deck | 6–16 s |
| Advanced, 3 proposals (UI, browser test) | 134 cards | 70 s |

Index synchronisation (server process, 10,000 owned cards in 3 collections):

| Operation | Time |
|---|---|
| Unchanged collection check (stat only) | 0.9 ms (median of 20) |
| Periodic check of all indexes, nothing changed | 0.5 ms (live server) – 52 ms (first call) |
| One card changed (re-read and hash one file) | 7.3 ms |
| 100 / 1,000 cards changed in one save | 7.3 / 8.6 ms |
| 100 separate saves in 9 s | combined into **1** refresh, current 2 s after the last save |
| Forced full collection refresh | 3.4 ms |
| Recommendation after an inventory change (refresh + cached recommendation) | 13 ms |
| Deck Advisor recommendation (not cached) | 0.29–0.42 s |
| Edition index rebuild (child process) | 2.9 s, ≤ 327 MB |
| Relationship index rebuild (child process) | 8.0 s, ≤ 327 MB |
| Idle CPU of the periodic check, 1-minute interval | 0.13 s CPU in 185 s (0.07 %) |
| Server process after loading both indexes | 179 MB RSS (peak 309 MB during the run) |

Background child processes (generator worker, index builds) run with single-threaded BLAS
(`src/services/child_env.py`). With a 2-CPU quota on a 24-core host, numpy's default thread pool
had made fast generation six times slower (12 s instead of 2 s). Pools above 3,000 distinct cards
are reduced to the 3,000 most connected cards. The selected archetype and required mechanics are
always kept, and the reduction is reported. Without this cap, 7,920 cards needed ~1 GB of dense
matrices and exceeded the worker's 1.5 GB address-space limit.

## Limitations

* Release dates come from community data:
  * the YGOJSON snapshot is several months old, so the newest products have inferred European
    dates until it updates;
  * 2 cards have no known date and are excluded;
  * products that differ by region in contents and not only date (early European sets) are
    resolved by set code and language.
* Historical banlists are only available when stored locally. Card texts, scripts and Master
  Rules are always the current ones.
* Strategy discovery and roles are heuristics built on the card-text analysis.
* Engine validation inspects legal first actions only.
* Very small collections produce few, possibly mixed, proposals by design.
* Mobile was verified with Chromium iPhone 13 emulation, not on a physical device.
* **Engine analysis scope:**
  * It explores only the first turn, going first, with a bounded beam and a fixed policy for
    targets and positions.
  * Strategies that need battles or later turns score low: for example, Gladiator Beast contact
    fusions need a battle, so these decks never reach a boss in the first turn.
  * The interrupting opponent only holds hand traps.
* **Static vs. engine strength:** the static objective does not yet model every self-restriction.
  For example, Pot of Duality forbids Special Summons for the turn, which cost a combo deck measured
  power in the evaluation.
* **Advanced optimisation is deliberately conservative:** a variant must be better in a paired test
  and on independent hands. With 12–30 hands only clear improvements pass, so most runs keep the
  original proposal.
* **Large collections:** above 3,000 distinct cards, complete engine neighbourhoods are chosen by
  size and owned copies. In a collection with every card, 100 of 666 engines fit completely. A
  selected archetype is always complete.
