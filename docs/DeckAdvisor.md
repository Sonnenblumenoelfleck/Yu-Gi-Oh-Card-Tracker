# Deck Advisor

The Deck Advisor is the *Advisor* tab of a deck (Decks → a deck, next to *Test hand*, *Pull list* and *Stats*); programs
and assistants use `/api/v1/advisor` (see "API" below). It analyses the deck and recommends cards based on concrete relationships
between card effects, archetypes, Summoning mechanics and deck composition. Each recommendation
comes with the evidence it is based on and the exact deck cards involved.

It runs entirely locally. There is no paid API, no external language model, no account and no GPU.

* Scores are **heuristic** (0–100). They are not probabilities, win rates or guarantees.
* The deck is **never changed automatically**. Every addition, removal or replacement is a button
  the user presses.
* Ownership and prices **never change synergy scores**. They filter the list, or re-rank it only
  when *Prefer owned* / *Prefer cheaper* is switched on.

## What you see

**Profile**
* Recognised archetypes, with their share of the deck.
* Recognised strategies (Rank N Xyz, Synchro, Fusion, Link, Ritual, Graveyard, Banishment, Tokens,
  Pendulum, burn, control). Hovering a strategy shows the basis for it.
* A warning if a deck card is unknown to the index.

**Recommendations**, each with:
* the localized card name (click it for the card preview);
* category, placement (Main / Extra / Side) and evidence quality (*Direct evidence*, *Parsed text*,
  *Heuristic*);
* the synergy score and suggested copies;
* ownership and the known Cardmarket price;
* explanations that link to the deck cards involved, and conflict warnings;
* *Why? All evidence*: every evidence item with its criterion and confidence, plus the localized
  card text;
* *+N Main/Extra*, *+1 Side*, *Dismiss* (this session) and *Exclude* (persisted per deck; restorable
  in the *Excluded* tab).

**Filters**
* Ownership: all, owned, not owned, owned in sufficient quantity; any collection can be selected.
* Maximum price per card and maximum additional budget.
* Editions/sets, rarity, category and placement.
* *Include cards without a known price*, *Prefer owned*, *Prefer cheaper*.
* The estimated known cost of buying the unowned copies of the listed suggestions.

**Historical card pool** (shared with the [Deck Generator](DeckGenerator.md#historical-card-pool))
* Card pool up to / from / between editions, on or before a date, date range, only or excluding
  editions, era presets.
* Region (European TCG by default, North America, OCG).
* Original card availability or strict historical printings.
* Searchable edition selectors with dates (`5DS3 – Starter Deck: Duelist Toolbox – 2010`).
* Recommendations, replacements and starting suggestions only use cards inside the pool. A badge
  shows the active pool, and the number of hidden cards is reported. The filter is stored as the
  default for the next session.

**Collection data is always current.** Ownership comes from the shared collection availability
index, which is refreshed after every collection write: browser, scanner, imports, REST API or
another session. The status line shows the collection revision the recommendations are based on.
*All collections* combines every collection without counting the same one twice.

**Modes:** Balanced, Maximum archetype synergy, Combo extension, Deck consistency, Competitive
improvement, Interruption & defence, Extra Deck optimization, Budget optimization, Owned cards only,
Same edition / booster set, Casual & experimental.
* Every mode changes the criterion weights, the candidate pool or the filters (see "Modes" below).
* Sliders let the user scale each criterion between 0 and 2.

**Deck Analysis**
* Main / Extra / Side sizes and the Monster/Spell/Trap distribution.
* Free Extra Deck slots and archetype composition.
* Heuristic roles: starters, extenders, searchers, boss monsters, interruption, removal, protection,
  Graveyard support, hand traps, Tribute monsters, Field Spells.
* Exact hypergeometric probabilities (≥1 starter in 5 or 6 cards, ≥1 interruption).
* Potential problems:
  * cards whose search/Summon effect has no target in the deck;
  * Tribute or Ritual "bricks";
  * several Field Spells;
  * restrictions conflicting with other deck cards;
  * banlist violations.
* Suggested replacements, each with a *Compare* dialog (before/after) and an explicit *Replace* button.

**Engine check (experimental, opt-in)**
* The installed duel engine deals 200 opening hands per deck variant, on identical seeds.
* It reports which plays the rules engine allows from each hand.
* This is a measurement of rules-level playability, not of deck strength. AI win rates are
  deliberately not used, because the Basic AI is not strategic.

**Empty deck:** choose an archetype to get starting suggestions.

Recommendations refresh automatically (debounced, about 0.6 s) when the deck changes, without
reloading the page.

## API

| Route | Scope | What it does |
| --- | --- | --- |
| `GET /api/v1/advisor/status` | read | Whether the card relationship index is there, being built or out of date |
| `GET /api/v1/advisor/choices` | read | Modes, criteria, categories, ownership filters, the owner's defaults |
| `GET /api/v1/advisor/archetypes` | read | Archetypes with at least five cards, to start an empty deck from |
| `POST /api/v1/advisor/recommend` | write | Cards that fit the deck given in the body, with reasons, warnings, owned copies and prices |
| `POST /api/v1/advisor/analysis` | write | The deck as a whole: sizes, roles, opening hand chances, problems, swaps |
| `POST /api/v1/advisor/compare` | write | Before and after a change, measured the same way |
| `GET`/`PUT /api/v1/advisor/set-aside?deck=` | read / write | Cards not to suggest for a deck (`folder/name`) |
| `POST /api/v1/advisor/index` | admin | Build the index anew in the background |

The questions send the deck, so like `POST /decks/summary` they need `write`, although nothing is changed. Every answer
has `cards`: name, kind and picture of every card it names, so that `{"card": id}` in a text can be shown.

## Architecture

```
card_db.json (English, OpenYuGi DB) ──┐
                                      ├─► builder (child process, nice 10, 2 GB AS limit)
card_facts.json (optional) ───────────┘        │
  ▲ python -m duel_service.card_facts           ▼
  │ (AGPL, separate process; scans        data/advisor/index.json.gz  (versioned, ~0.5 MB)
  │  CardScripts + BabelCDB of the                │ load (0.08 s, ~45 MB)
  │  installed duel bundle)                       ▼
                                      AdvisorIndex (numpy arrays) ──► Recommender ──► AdvisorService
                                                                                      │ cache, semaphore,
                                                                                      │ filters, prices
                                                                                      ▼
                                                               Deck Builder → Deck Advisor tab
```

| Module | Purpose |
|---|---|
| `src/services/advisor/text_parser.py` | structured card-text analysis (no execution) |
| `src/services/advisor/builder.py` | index build, fingerprint, change detection (CLI) |
| `src/services/advisor/index.py` | compact index, vectorised predicate matching |
| `src/services/advisor/recommender.py` | deck profile, candidates, evidence, scoring, conflicts |
| `src/services/advisor/analysis.py` | deck analysis, comparison, engine metrics |
| `src/services/advisor/service.py` | lifecycle, caching, filters, prices, ownership, simulation |
| `src/ui/components/deck_advisor_panel.py` | Deck Builder tab |
| `src/ui/components/deck_advisor_settings.py` | Settings → Deck Advisor |
| `duel_service/card_facts.py` (AGPL) | static card facts from the duel resources |
| `duel_service/analysis.py` (AGPL) | worker op `opening_hands` |

## Data sources

| Source | Used for | Required |
|---|---|---|
| OpenYuGi card database (`data/db/card_db.json`, YGOPRODeck + YAML Yugi) | English text, types, stats, archetype labels, printings (reprint count) | yes |
| Localized card databases (`card_db_<lang>.json`) | display names and texts in explanations | for non-English UI |
| BabelCDB (installed duel bundle) | engine setcodes: archetype membership including sub-archetypes and cards that count as several archetypes | optional |
| CardScripts (installed duel bundle) | `s.listed_names`, `s.listed_series`, named materials in Summon procedures, declared effect categories, Quick Effect / lock flags | optional |
| `strings.conf` (Project Ignis Distribution) | archetype names for setcodes | optional |
| Your saved decks (`data/decks/**.ydk`) | co-occurrence signal (weak) | optional (setting) |
| Cardmarket price guide / imported prices (phase 1) | known prices for filters and cost | optional |

Canonical card IDs (passwords) are used throughout. Alternate passwords stored as separate database
entries (15 names in the current database, e.g. *Dark Magician*) resolve to one card, so copy limits
apply by name.

**Public deck-list datasets for co-occurrence were investigated.** YGOPRODeck's public API covers
cards, sets and archetypes but not deck lists. I found no deck-list dataset with a clear
redistribution licence, so the advisor does not download deck lists. Co-occurrence comes only from
the user's own saved decks, has a low weight (0.25) and can be switched off. The core functionality
does not need it.

## Effect relationship extraction

The card-text parser recognises the standard card-text grammar. It never infers rules, and anything
outside the grammar is simply not reported.

1. **Quoted terms are masked first.** They are then resolved using the card database:
   `"Volcanic" card` is an archetype, `"Volcanic Shell"` is a card. This also protects names that
   contain `:` or `.` (e.g. "Number 39: Utopia").
2. **Each sentence is split** into activation condition (before `:`), cost/targeting (between `:`
   and `;`; targeting is not treated as a cost) and effect (after `;`). Bullet lists that only
   describe *what is negated* (e.g. Ash Blossom) are ignored.
3. **Verbs with an object and a location become actions with a predicate.** "add … from your Deck
   to your hand", "Special Summon … from your GY", "send … from your Deck to the GY", discard,
   banish, Tribute, destroy, negate, Fusion/Synchro/Xyz/Link/Ritual Summon, place/Set, equip, attach,
   reveal, protection, draw, Tokens, floodgates.
   * A predicate is an object description: names, archetypes, "that mentions", Attribute, Type, card
     kind, Level range, ATK/DEF bounds, "except" / "other than", whose cards.
   * Pronouns ("destroy it") resolve to the targeted object.
4. **Triggers and requirements** are separate actions:
   * self triggers: sent to the GY, discarded, destroyed, banished, Tributed, used as material, GY
     effects, Normal-Summon-only effects;
   * other cards' events: "If a 'Salamangreat' monster is sent to your GY";
   * conditions: "If you control a …", "… in your GY";
   * Spell/Trap activation triggers.
5. **Summoning material lines** of Extra Deck monsters become requirements, e.g. `2 Level 4
   monsters`, `1 Tuner + 1+ non-Tuner monsters`, `"X" + 1 FIRE monster`, `2+ FIRE Effect Monsters`.
6. **Restrictions** ("You cannot Special Summon …, except …") get a scope and a duration:
   * scope: all Special Summons, Extra Deck Special Summons, or activations;
   * duration: *the turn you activate* (temporary), *while on the field* (continuous) or permanent;
     *unknown* when the text does not say.

The engine metadata adds high-confidence evidence. CardScripts' `listed_names` and `listed_series`
are maintained by the script authors as explicit reference lists; the Lua is scanned as text and
never executed. Static scanning cannot understand arbitrary Lua, so script data is used only for
references, setcodes and named materials, and is labelled *CardScripts metadata* in explanations.

### Directionality

"A searches B" and "B searches A" are different evidence:
* *This card adds X from your Deck to your hand* — the candidate acts on deck cards (`card->deck`).
* *X in your deck can add this card from the Deck to your hand* — the deck reaches the candidate
  (`deck->card`).

The same applies to Special Summons, milling, discarding, banishing, materials and triggers.
Examples:
* Gazelle triggers on Spinny discarding itself.
* Rimfire triggers when Blaze Accelerator Reload sends it to the GY.

### Specificity

Every predicate's global match count is precomputed. A relationship's strength scales with
`log(N / matches) / log(N)`: a search for exactly one named card counts fully, "1 FIRE monster"
(about 1,700 cards) counts much less. Predicates matching more than 600 cards never create
candidates on their own. This prevents keyword-style false positives: a card that mentions FIRE
monsters does not automatically support every FIRE deck.

## Index contents (current card database)

| | |
|---|---|
| cards | 14,097 (Skill Cards and Tokens excluded) |
| archetypes with members | 787 |
| distinct predicates | 4,097 |
| actions (relationship edges) | 22,893 |
| Summoning material requirements | 3,239 |
| Special Summon / activation restrictions | 596 |
| explicit name references | 2,964 (2,651 confirmed by CardScripts metadata) |
| archetype references | 6,699 from card text, 6,445 from CardScripts metadata |

Action counts by type:

| Type | Count |
|---|---|
| search | 1,684 |
| recruit | 965 |
| revive | 496 |
| salvage | 294 |
| Special Summon from hand | 983 |
| Special Summon from Extra Deck | 455 |
| mill | 432 |
| send to GY | 508 |
| discard | 718 |
| banish own | 912 |
| Tribute | 796 |
| Fusion Summon | 232 |
| Ritual Summon | 168 |
| self to GY (cost) | 550 |
| "if sent to the GY" | 454 |
| GY effects | 1,286 |
| "if you control …" | 583 |
| negate | 731 |
| destroy opponent's cards | 1,931 |
| protection | 627 |
| hand traps | 172 |
| floodgates | 58 |

## Scoring

Each evidence item has a criterion, a strength (0–1), a confidence class (`direct`, `parsed`,
`heuristic`) and the deck cards involved. Per criterion, strengths are combined with diminishing
returns (`1 − e^−Σ`). Then:

```
substantive = Σ weight × criterion          over the 8 substantive criteria
weak        = Σ weight × criterion          over type fit, co-occurrence, edition
weak        = weak × 0.25 if substantive ≈ 0, else min(weak, substantive)
score       = 100 × (1 − e^−(substantive + weak) / 2.4) × Π (1 − penalty)
```

Default weights follow the requested priority order:

| # | Criterion | Weight |
|---|---|---|
| 1 | direct effect synergy | 1.00 |
| 2 | explicit relationships | 0.90 |
| 3 | archetype | 0.80 |
| 4 | search / Special Summon compatibility | 0.75 |
| 5 | combo support | 0.70 |
| 6 | Summoning materials | 0.65 |
| 7 | consistency | 0.60 |
| 8 | weakness coverage | 0.50 |
| 9 | Type / Attribute / Level fit | 0.30 |
| 10 | co-occurrence (your decks) | 0.25 |
| 11 | shared editions | 0.10 |

Shared editions, type fit and co-occurrence can never make a recommendation on their own. With
substantive evidence they can at most double it.

Two further heuristics:
* **Reprint count** (number of distinct sets) is a weak popularity prior. It is used only inside
  *weakness coverage*, to prefer widely printed generic interaction (stronger in *Competitive*, off
  in *Casual*).
* **Suggested copies:** 1–3 depending on score and role (Extra Deck: 1), capped by the banlist and
  the copies already in the deck.

### Modes

| Mode | Effect |
|---|---|
| Balanced | default weights |
| Maximum archetype synergy | archetype ×2, explicit ×1.3; candidates limited to archetype members/supporters and named cards |
| Combo extension | combo ×1.8, search ×1.5, materials ×1.3, direct ×1.3 |
| Deck consistency | consistency ×2, search ×1.5 |
| Competitive improvement | coverage ×1.6, consistency ×1.4, popularity prior on, edition off |
| Interruption & defence | coverage ×2.5; candidates limited to interaction cards |
| Extra Deck optimization | materials ×2; Extra Deck placement only |
| Budget optimization | *Prefer cheaper* re-ranking (explicit) |
| Owned cards only | ownership filter "owned" |
| Same edition / booster set | edition ×6; candidates limited to the deck's (or selected) editions |
| Casual & experimental | type fit ×2, combo ×1.3, popularity prior off |

### Negative synergy and restrictions

| Check | Penalty | Example (real database) |
|---|---|---|
| The candidate's own lock against deck cards | 0.35–0.85 × duration factor (turn 0.7, continuous / permanent 1.0) | *Salamangreat Miragestallio*: card/effect activations restricted for the rest of the turn; Sanctuary, Rage and Circle would be locked out |
| A deck card's lock against the candidate | up to 0.7 | *Springans Merrymaker* conflicts with *Branded Fusion* (Extra Deck: Fusion Monsters only that turn); *Masked HERO Furnace* conflicts with *Fusion Destiny* |
| Normal Summon competition (≥6 Normal-Summon-dependent copies) | 0.15 | |
| Floodgate against the deck's own Graveyard / Special Summon plan | 0.6 | |
| Fusion Monster without a Fusion enabler that can summon it | 0.25 | *Rank 4 deck*: generic Fusion Monsters flagged "no card can Fusion Summon this monster" |
| Ritual Monster without a matching Ritual Spell | 0.3 | *Salamangreat Emerald Eagle* in a deck without a Ritual Spell |
| High-Level Tribute monster nothing in the deck can Special Summon | 0.2 | *Albion the Shrouded Dragon* in Branded |
| Forbidden (only shown when requested) | ×0.2, labelled | |
| At the maximum number of copies (by name, banlist-aware) | excluded | |

Durations are shown in the warning text. The advisor does not claim complete rules-level analysis:
* an unknown duration is labelled *for an unstated duration* and weighted lower;
* restrictions it cannot parse are not invented.

## Example recommendations (real database, TCG banlist)

**Volcanic.** The deck: Trooper ×3, Shell ×3, Rimfire ×2, Emperor ×2, Scattershot ×2, the Blaze
Accelerator package, Ash Blossom, Pot of Desires, Called by the Grave.

| # | Card | Score | Evidence (excerpt) |
|---|---|---|---|
| 1 | Volcanic Blaze Accelerator | 71 | names *Blaze Accelerator* (CardScripts); sends Shell and Rimfire from the Deck to the GY; Special Summons Slicer/Trooper/Shell from the hand |
| 2 | Volcanic Rimfire (3rd copy) | 70 | sends 5 Volcanic monsters from the Deck to the GY; places the 4 Blaze Accelerator cards; Tri-Blaze, Trooper and Reload can send it to the GY to trigger it |
| 3 | Volcanic Rocket | 69 | adds the 4 Blaze Accelerator cards from the Deck and from the GY (access to 4 deck cards) |
| 4 | Blaze Accelerator Reload (3rd copy) | 68 | mills 9 deck cards; supports "Volcanic" (CardScripts); names Tri-Blaze Accelerator |
| 5 | Volcanic Doomfire | 63 | names Tri-Blaze Accelerator; searchable by Trooper |

Further down:
* cross-archetype FIRE / Pyro support: *Neo Flamvell Lady*, *Snake-Eye Ash*, *Magmacho Dragon*;
* FIRE Link monsters whose materials the deck can provide: *Promethean Princess*, *Hiita the Fire
  Charmer, Ablaze*, *Salamangreat Raging Phoenix*.

**Salamangreat.** The deck: Salamangreat of Fire, Gazelle, Spinny, Foxy, Jack Jaguar, Circle,
Sanctuary, Rage; Extra Deck Heatleo ×2, Raging Phoenix, Sunlight Wolf.

| # | Card | Score | Evidence (excerpt) |
|---|---|---|---|
| 1 | Salamangreat Foxy (3rd) | 70 | adds 10 Salamangreat deck cards; Gazelle can put it in the GY; material for Heatleo / Phoenix / Wolf |
| 2 | Salamangreat Balelynx | 68 | names *Salamangreat Sanctuary* (CardScripts) and searches it; Link-1 from 5 deck monsters |
| 3 | Salamangreat Jack Jaguar (2nd) | 65 | Gazelle/Foxy put it in the GY; searchable by Raging Phoenix and Foxy |
| 4 | Salamangreat Raging Phoenix (2nd) | 65 | Link-4 from 8 FIRE Effect monsters of the deck; adds Salamangreat cards |
| 7 | Salamangreat Spinny (3rd) | 63 | *discarding it as a cost triggers Salamangreat Gazelle in your deck* |

## Evaluation

Real-data evaluation runs with `tests/test_advisor_real.py`. It covers 11 representative decks:
Volcanic, Salamangreat, Blue-Eyes, Dark Magician, HERO, Sky Striker, Branded, a generic Rank 4 Xyz
deck, a Synchro deck, a mixed Volcanic/Salamangreat deck and an incomplete 3-card deck. The checks
are generic:
* directly relevant cards rank highly;
* cross-archetype support appears;
* Extra Deck cards are identified;
* the top 10 is never built from weak signals alone;
* same-edition cards do not dominate;
* no card at its copy limit, no Forbidden card;
* every explanation references real cards;
* German names resolve.

The decks are an evaluation dataset only: nothing in the scoring refers to them.

Findings during development that changed the implementation (not the tests):
* Conditions at the end of a condition clause were missed; "requires you to control" detections rose
  from 175 to 583.
* Self-reviving monsters were not counted as Graveyard reliance.
* Alternate passwords allowed a 4th *Dark Magician*.
* Extra Deck monsters were listed as hand / Main Deck targets.

## Performance and resources

Measured in a Debian 12.12 / Python 3.11.18 container limited to **2 CPUs and 4 GB RAM** (the
production limits), with the current card database (14,097 cards).

| Measurement | Result |
|---|---|
| Index build (child process) | 5.8–7.3 s; peak RSS 182–194 MB, released afterwards |
| Engine facts extraction (child process) | 1.0 s |
| "Unchanged" check after a price-only update | 0.2 s (mtime) / one card_db read (fingerprint) |
| Index file | ~0.5 MB gzip (`data/advisor/index.json.gz`) |
| Index load | 0.08 s; +46 MB RSS in the server, only after the advisor is first used |
| Uncached recommendation (11 decks) | 173–278 ms, median 229 ms |
| Cached recommendation / filter change | 1–4 ms |
| Deck analysis | 1–3 ms (after scoring) |
| 11 simultaneous requests | serialised by one semaphore; all succeeded, cached repeats 29 ms total |
| Engine check | 200 hands per variant in about 1.7 s (separate worker process, about 33 MB) |

The 500 ms target for an ordinary deck is met; in the browser the first open took 354–398 ms on the
desktop host.

Other measurements:
* **Advisor tab in a running server (desktop, real data):** idle with dashboard 177 MB; Deck Builder
  open 544 MB (the existing Deck Builder loads the localized card database); after opening the Deck
  Advisor 568 MB (+23 MB); after five further deck edits 587 MB (result cache).
* **Index build while other functions are active:** a fresh server built the index in a child process
  (peak about 128 MB) while the Phase-1 browser regression ran its database and price updates in the
  same server.
* **Existing peaks of the Phase-1 update flow (not caused by the advisor):** the card database and
  Cardmarket refresh in the update worker peaks at about 1.1 GB. Measured the same way:
  * the server process peaked at 1.38 GB on the previous duel-engine commit and at 1.45 GB before
    the second upstream merge;
  * after that merge (upstream PRs #581 / #584) it peaks at 556 MB.

  The update worker is the largest memory consumer on a 4 GB CT; the advisor adds about 46 MB once
  used.
* **Where the work happens:** scoring runs in a worker thread with one computation at a time;
  filters and ownership/price checks run on cached scores. Nothing CPU-heavy runs on the NiceGUI
  event loop.
* **Rebuild triggers:** the index is rebuilt only when relationship-relevant card fields or the duel
  bundle change, never because of price updates.

## Licensing

| Component | Licence | Notes |
|---|---|---|
| `src/services/advisor/*`, UI, tests without `duel_service` imports | MIT (OpenYuGi) | |
| `duel_service/card_facts.py` | AGPL-3.0-or-later | reads CardScripts (AGPL) and BabelCDB as data; runs as a separate process |
| `duel_service/analysis.py` | AGPL-3.0-or-later | part of the duel service |

* **Never redistributed:** the facts file (`data/advisor/card_facts.json`) and the index are
  generated locally from the installed resources and are never committed or redistributed.
* **What the MIT app takes from scripts:** only factual metadata (card codes, setcodes, category
  names), through a JSON file. It never imports `duel_service` and never copies script code.
* **Conservative reading:** if script-derived facts were considered covered by the AGPL, the
  deployment already offers the corresponding source under the AGPL (`/duel/licenses`, see
  [DuelEngine-Licensing.md](DuelEngine-Licensing.md)).
* **Without the duel engine:** the advisor works from the MIT application's own card database alone
  (verified: all real-data tests pass in text-only mode).
* No card images, card databases or deck lists are added to the repository; the tests use a
  fictional card pool or the local database.

## Settings

*Settings → Deck Advisor*:
* enable/disable;
* automatic refresh while editing;
* automatic index maintenance (every 10 minutes: rebuilds when card data or the duel bundle
  changed);
* co-occurrence from your decks;
* engine-assisted analysis (off by default);
* default mode, ownership filter, maximum price, budget and number of suggestions;
* default weights;
* index status (cards, build time, size, engine metadata, last check, last error) and *Rebuild
  index*.

*Settings → Deck Advisor & Generator data* (shared with the Deck Generator): automatic checks on
open, after collection changes and periodically (default 5 minutes), incremental updates, status
and the three actions *Refresh collection availability*, *Check all indexes* and *Rebuild all
indexes*. See [Deck Generator → Automatic index synchronisation](DeckGenerator.md#automatic-index-synchronisation).

Manual rebuild:
`python -m src.services.advisor.builder --force` (add `--facts data/advisor/card_facts.json` after
`python -m duel_service.card_facts --out data/advisor/card_facts.json`).

## Limitations

* Card-text analysis covers the standard grammar, not every unusual wording. Unrecognised text
  produces no evidence; it is never guessed. Some broad predicates are approximations, e.g. "monsters
  with different names" constraints are ignored.
* Roles (starter, extender, boss, …) and probabilities derived from them are heuristics.
* Synchro level fit is checked with one Tuner plus up to two non-Tuners; Link material counts are
  approximate.
* Combos are not simulated step by step. The engine check measures legal opening plays only.
* Co-occurrence is limited to the user's own decks; there is no external meta data.
* Recommendations are by card, not by printing. The price shown is the cheapest known printing under
  the selected valuation metric.
* The mobile layout was tested with Chromium iPhone 13 emulation, not on a physical iPhone. The
  upstream layout opens the navigation drawer on phones; tap outside it to close.
