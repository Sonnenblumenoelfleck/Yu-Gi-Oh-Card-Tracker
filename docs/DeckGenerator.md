# Deck Generator, historical card pools and index synchronisation

The **Deck Generator** builds complete decks from your physical collection. It respects your
owned quantities, a historical card pool (e.g. everything released up to *5DS3*), and allowed,
required or forbidden mechanics. It returns several strategically different proposals and
explains how each one works.

Everything runs locally. There is no paid API, no external language model and no GPU.
Generation never changes collections or existing decks; a deck is only saved after you confirm.

It lives in *Deck Builder → Deck Generator*, the third workspace next to *Deck Library* and
*Deck Editor*. The Deck Advisor (single-card recommendations) is still in the *Deck Advisor* tab
of the editor and now shares the historical filters and the always-current collection data.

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
5. **Use** a proposal: preview, save as a new deck (after confirmation; never overwrites), open
   in the Deck Builder, start an automated duel, compare, optimise further, generate an
   alternative, export YDK, test opening hands with the duel engine, re-check ownership, show
   the storage pull-list, or get missing-card suggestions with their known cost.

## Historical card pool

### Release data

| Source | Contents | Use |
|---|---|---|
| YGOPRODeck `cardsets.php` | every TCG product with set code and TCG date | North American date; fallback for Europe |
| YGOJSON (MIT, derived from Yugipedia, YGOPRODeck and YAML Yugi) | per product and locale: set-code prefix, release date, printed cards | European language dates (de/fr/it/es/pt/eu), Japanese/Asian dates, printings |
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
* **Type and Attribute strategies** (e.g. Warrior, Dragon, FIRE);
* **Level / Rank** (Rank N Xyz);
* **mechanics:** Synchro (Tuners, Synchros and the non-Tuners they work with), Fusion and Ritual
  (enablers and the monsters they can summon), Link, Pendulum;
* **themes:** Tribute Summon (high-Level monsters and the monsters that interact with them),
  Normal Monster beatdown, burn, control / Traps, Graveyard;
* **mixed engines:** the two archetypes with the strongest cross-relationships.

Strategies are ranked by:
* available core copies;
* internal relationships (from the Deck Advisor's relationship index) and the share of
  connected cards;
* starters, searchers, bosses and supporting cards;
* conflicts and dead cards inside the core;
* named cards the core references but you don't own.

Old collections without modern archetypes still produce Warrior, Monarch-style Tribute or
generic Rank 4 strategies.

### Optimisation (hybrid, bounded)

Integer programming and genetic search were considered. The problem has a non-linear,
interaction-heavy objective, and most collections contain a few hundred to a few thousand
distinct cards, so a hybrid of seeded greedy construction and bounded local search gave the best
quality per second on 2 vCPUs.

1. **Pool matrices** over the eligible pool only (n distinct cards, at most 3,000: larger pools
   keep the most connected cards, the selected archetype and the required mechanics), built from
   the existing index:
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
     copies.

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

**Engine validation** (optional; needs the duel engine):

| Effort | What runs |
|---|---|
| Fast | static analysis only |
| Balanced | the best three proposals: 100 engine-dealt opening hands each, going first, on identical seeds |
| Deep | all proposals: 200 hands each; Main Deck cards that were drawn but never legally playable are collected, the optimisation runs once more while avoiding them, and the comparison (before / after quality, avoided cards) is reported; the proposals shown are not replaced automatically |

Only first legal actions (Normal / Special Summon, activation, Set) are inspected; full combo
lines are not validated, and suggested combinations stay marked *unverified*. Basic AI win rates
are never used as an objective. Without the engine, the generator works fully on static
analysis.

## Comparison against baselines

Same pool and same evaluation, for 8 real collections (each archetype plus generic staples plus
unrelated Warrior and Blue-Eyes cards as noise). Results for the generator, for random legal
decks, for archetype-only decks (all archetype copies, filled randomly) and for the Deck
Advisor's independent ranking (top cards by individual score, no re-evaluation) are in the table
below. Generated with `OPENYUGI_BASELINE_REPORT=… pytest tests/test_generator.py -k baselines`.

| Collection | Method | Objective | Linked share | Dead cards | Starter in 5 | Synergy |
|---|---|---|---|---|---|---|
| volcanic | Generator | 2.90 | 78% | 3 | 82% | 0.64 |
|  | Random | 1.31 | 40% | 3 | 34% | 0.27 |
|  | Archetype-only | 2.44 | 55% | 4 | 82% | 0.48 |
|  | Independent ranking | 2.59 | 68% | 8 | 82% | 0.58 |
| salamangreat | Generator | 2.62 | 57% | 5 | 69% | 0.53 |
|  | Random | 0.81 | 18% | 3 | 0% | 0.13 |
|  | Archetype-only | 2.35 | 57% | 6 | 69% | 0.53 |
|  | Independent ranking | 2.40 | 62% | 5 | 69% | 0.55 |
| synchron | Generator | 1.98 | 55% | 0 | 51% | 0.29 |
|  | Random | 1.19 | 28% | 1 | 34% | 0.15 |
|  | Archetype-only | 1.12 | 20% | 2 | 24% | 0.13 |
|  | Independent ranking | 1.37 | 20% | 5 | 51% | 0.14 |
| blackwing | Generator | 2.42 | 88% | 0 | 43% | 0.49 |
|  | Random | 0.83 | 20% | 4 | 12% | 0.10 |
|  | Archetype-only | 1.53 | 15% | 1 | 24% | 0.23 |
|  | Independent ranking | 2.12 | 52% | 0 | 43% | 0.37 |
| hero | Generator | 2.55 | 62% | 5 | 95% | 0.50 |
|  | Random | 1.00 | 25% | 3 | 43% | 0.13 |
|  | Archetype-only | 1.87 | 42% | 6 | 82% | 0.35 |
|  | Independent ranking | 1.88 | 48% | 13 | 96% | 0.46 |
| gladiator | Generator | 2.93 | 82% | 2 | 99% | 0.65 |
|  | Random | 1.47 | 32% | 2 | 69% | 0.22 |
|  | Archetype-only | 2.44 | 52% | 1 | 96% | 0.50 |
|  | Independent ranking | 2.74 | 62% | 0 | 98% | 0.56 |
| monarch | Generator | 1.93 | 65% | 0 | 34% | 0.34 |
|  | Random | 0.65 | 10% | 2 | 0% | 0.05 |
|  | Archetype-only | 1.54 | 42% | 2 | 34% | 0.26 |
|  | Independent ranking | 1.64 | 28% | 0 | 34% | 0.20 |
| darkmagician | Generator | 2.57 | 65% | 2 | 78% | 0.46 |
|  | Random | 1.25 | 20% | 3 | 43% | 0.17 |
|  | Archetype-only | 1.65 | 35% | 1 | 51% | 0.26 |
|  | Independent ranking | 2.22 | 75% | 6 | 74% | 0.47 |
| **Mean** | | | | | | |
| | Generator | 2.49 | 69% | 2.1 | | |
| | Random | 1.06 | 24% | 2.6 | | |
| | Archetype-only | 1.87 | 40% | 2.9 | | |
| | Independent ranking | 2.12 | 52% | 4.6 | | |

* The generator always reaches the highest objective, and its share of cards linked to ≥2 other
  deck cards is far above random.
* Independent ranking picks strong individual cards but misses copy counts, materials and
  conflicts.
* Archetype-only decks include dead or conflicting cards and fill the remainder at random.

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
