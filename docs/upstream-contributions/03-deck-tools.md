# PR 3: Deck Advisor and Deck Generator, with historical card pools

Branch `contrib/deck-tools`, based on upstream `2d29e78`. 57 files, +14,376 / −7. No new dependency (numpy is already
required).

## Motivation

Deck building from one's own collection: which cards fit a deck and why, and complete proposals built from what is
owned. It must work locally, without an account or an external model.

## What it does

- **Deck Advisor** (Deck Builder tab, `src/services/advisor`):
  - a card text parser builds a relationship index in a child process;
  - recommendations come with their evidence and the deck cards involved;
  - negative synergy, deck analysis (roles, probabilities, problems) and a before/after comparison;
  - ownership, price and budget filters;
  - nothing changes a deck without an explicit action.
- **Deck Generator** (Deck Builder workspace, `src/services/generator`):
  - strategy discovery and constrained optimisation in a worker process (memory limit, single-threaded BLAS);
  - diversity, and simultaneous allocation without over-allocation;
  - explanations, save and YDK export.
- **Historical card pools** (`src/services/history`): a chronological edition index per region, pools "released up
  to edition X", and exclusions.
- **Index synchronisation.** Incremental and event-driven after collection and deck changes
  (`src/core/change_feed.py`). Price-only updates never rebuild the index.
- **Prices** from upstream's price book values of the day: the lowest known value of a card's printings. An unknown
  price is never 0; within a budget such cards are left out unless chosen.
- **Without the duel engine:**
  - engine-measured opening hands and lines report that the engine is not part of the installation;
  - with PR 4 installed they are measured.

## What is verified and what is experimental

- **Verified as software:**
  - unit tests: 3,370 passed (3 expected skips: no engine, no scanner images), including real-data tests with a local
    index;
  - browser suites in a Debian 12 container without the engine: advisor 27/27, and generator 27/27 in three runs
    after the cancellation fix below.
- **Cancellation.**
  - Without the engine a real generation often ends in under a second, before a person can press Cancel; the
    browser check reports that case as "not applicable" instead of passing it.
  - A unit test runs a real child process that works for about a minute. The cancelled job stops within seconds,
    also when the worker ignores the polite request.
  - That test showed that `cancel()` returned before the killed worker had ended. It now waits for it.
  - Before the fix the browser check failed once; after it, it passed 3 of 3 times.
- **Experimental in quality:** scores, quality figures and coherence are heuristic estimates.
  - They do **not** establish competitive play strength.
  - Engine-measured strength of generated decks was not significantly better than a first version; only coherence
    improved.
  - The static conflict model misses self-restrictions such as Pot of Duality.

## Performance (2 vCPU / 4 GB)

- Index build: about 7 s in a child process.
- Generating 3 decks: under 1 s in the worker (peak about 77 MB) for a typical collection.
- Recommendation latency after an edit: below 0.5 s.

## Migration

None. Indexes are built in `data/advisor/` on first use. The edition index is downloaded weekly (about 57 MB
transfer, about 6 MB on disk).

## Security and licensing

- MIT. Child processes run with resource limits.
- No AGPL code is imported. Engine features run only through PR 4's separate process, if installed.

## Dependencies

None. With PR 4 the engine-assisted parts become active.
