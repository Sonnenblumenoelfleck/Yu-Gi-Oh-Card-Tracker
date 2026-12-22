# Development notes (multi-source data & pricing)

## Tests

```bash
python -m pip install -r requirements-test.txt ruff
python -m pytest tests/ -q
```

All tests use small synthetic fixtures (`tests/multisource_fixtures.py`); no
downloaded databases, price dumps or images are committed. New suites:

| File | Covers |
|---|---|
| `test_localized_merge.py` | German completeness, genuine set codes, idempotency, alt/leading-zero/missing passwords, synthetic IDs, QCSR, translations, preliminary codes, manual corrections, conflicts, all languages |
| `test_source_updates.py` | downloads (validation, 304, retries, size, checksum), locks, busy jobs, scheduler, worker protocol/crash/cancel, outage preservation, backups/rollback |
| `test_cardmarket_mapping.py` | LD10 vs OCG expansion, rarities, alt arts, reprints, official names, manual pins/blocks |
| `test_pricing_valuation.py` | metrics, fallback metric, missing/stale prices, live reload, manual corrections + backups, history, binary price cache |
| `test_unpriced_fallback.py` | optional fallback estimate |
| `test_multilang_search_and_migration.py` | cross-language search, migration of existing collections and experimental merges |
| `test_validate_data_tool.py` | read-only migration validation tool |

### Duel engine tests

```bash
python -m duel_service.resources install          # builds the pinned engine bundle into data/duel (once)
python -m pytest tests/test_duel_*.py -q
```

| File | Covers |
|---|---|
| `test_duel_engine_cards.py` | real engine + CardScripts: 32 scenarios (effects, costs, targets, chains, negation, all summon types, battle, counters, victory) |
| `test_duel_protocol.py` | strict message decoding, response validation, random-card-pool duel fuzzing, replay determinism, deterministic shuffle, worker JSON protocol |
| `test_duel_sessions.py` | real worker processes: authorization, stale/duplicate answers, hidden information, crash/hang handling, concurrency, limits, AI vs AI |
| `test_duel_visibility_identity.py` | per-viewer redaction, identity mapping, deck/banlist/ownership validation, YDK |
| `test_duel_resources.py` | bundle activation, rollback, pruning, in-use protection, pinned bundles for running duels |

The real-engine suites are skipped when no bundle is installed. The browser end-to-end test for duels
(Playwright against a real server on port 8096) covers:
* the hot-seat flow: deck selection, start, opening hand, summon via board click, an Ash Blossom
  response, chain resolution, MST with target selection, Battle Phase damage, end turn, surrender;
* an AI duel played to completion;
* two-browser multiplayer: guest isolation, hidden information in DOM and websocket frames, reconnect,
  real-time sync;
* history and replay verification;
* iPhone emulation;
* unchanged collection and deck files.

Result: 36/36 checks (37/37 after the upstream board rebuild, with an extra check that scripted clicks on
hidden sandbox buttons have no effect).

### Deck Advisor tests

```bash
python -m pytest tests/test_advisor_parser.py tests/test_advisor_engine.py -q      # fictional card pool
OPENYUGI_ADVISOR_TEST_DATA=/path/to/data python -m pytest tests/test_advisor_real.py -q   # real card DB
python -m pytest tests/test_advisor_duel_facts.py -q                               # needs the duel bundle
```

| File | Covers |
|---|---|
| `test_advisor_parser.py` | archetype vs card name, condition/cost/effect, directional costs vs triggers, restrictions (scope, duration), materials, pronoun targets, hand traps, stat predicates |
| `test_advisor_engine.py` | index build, engine setcodes, alternate passwords, mentions, predicate matching, explanations, cross-archetype and Extra Deck recommendations, edition weighting, copy limits and banlist, negative synergy, floodgates, modes, empty/incomplete decks, deck analysis, ownership / price / budget / missing-price filters, cache, concurrency, exclusions, price-only updates and rebuild detection |
| `test_advisor_real.py` | 11 representative decks on the real database (quality rules, cross-archetype, Extra Deck, German names, latency, index size) |
| `test_advisor_duel_facts.py` | CardScripts/BabelCDB fact extraction, engine-measured opening hands |

The Deck Advisor browser test (Playwright, port 8096) covers selecting a deck in a nested folder,
opening the Deck Advisor, recommendations with German names and explanations, card preview, ownership
/ price / mode filters, adding a card with live update, dismiss/restore, deck analysis and comparison,
settings, the engine check, archetype seeding for an empty deck, iPhone emulation, and unchanged
collections and decks (27/27).

### Deck Generator, historical filters and synchronisation tests

```bash
python -m pytest tests/test_history_editions.py tests/test_index_sync.py tests/test_generator.py \
  tests/test_generator_service.py tests/test_generator_engine.py tests/test_generator_strategy.py \
  tests/test_generator_budgets.py tests/test_duel_hidden_information.py tests/test_upstream_integration.py -q
```

| File | Covers |
|---|---|
| `test_history_editions.py` | regional dates, chronological order, verified vs inferred, search, inclusive cut-offs and same-day products, every filter mode, reprints vs strict printings, eras, rebuild detection; real data: LOB … LD10 order, 5DS3 = 2010-05-27, no Xyz/Pendulum/Link before 5DS3 |
| `test_index_sync.py` | real persistence writes: add / increase / remove / move / delete, unchanged checks, rebuild only when stale, revision across restarts, debounced bulk import (120 saves), concurrent writers, corrupt files, strict printings, storage, reservations |
| `test_generator.py` | hard-constraint invariants on 40 random configurations, 14 real collections (Blue-Eyes, Dark Magician, HERO, Monarch, Gladiator Beast, Synchron, Blackwing, Warrior, Volcanic, Salamangreat, Rank 4, Ritual, Fusion, small), required Xyz / no Extra Deck, Tribute focus, impossible requirements, diversity, simultaneous allocation, 5DS3 with required Synchro, missing-card upgrades, baselines |
| `test_generator_service.py` | worker process, revalidation after inventory changes, save without overwrite, cancellation, time and memory limits, bounded concurrency, hybrid classifications, requirement report |
| `test_generator_engine.py` | engine-measured opening hands and multi-step lines of a generated deck (deterministic, legal, interruption) |
| `test_generator_strategy.py` | strategy-first construction: unrelated engines never combined, small engines reported instead of padded, required mechanics met with the strategy's own cards, mixed strategies need cross-links, engine graph and composition |
| `test_generator_budgets.py` | budgets and custom limits, the independent validator (every violation type), goal-specific engine scores, dead-card detection, adoption rule of the iterative optimisation (keeps the original, explains changes, rejects worse variants) |
| `test_duel_hidden_information.py` | multiplayer hidden information: sentinel host cards, 8 held-out seeds, reconnect, rematch and concurrent rooms on the real engine; guest view, observer view, browser payload, log text and image route checked against an independent oracle |
| `test_upstream_integration.py` | fork integration with upstream #591 / #602 / #603: YAML Yugi supplements not frozen into the overlay, regenerable data out of backups and carried over on restore, price history picked up across processes, nightly owned-printing snapshot |

The browser test (port 8096) covers the 18 workflow steps of the brief plus the synchronisation
checks (REST API changes visible in the Advisor and Generator without reload, revision persistence,
debounced import of 100 cards, no relationship-index rebuild, another browser session): 25/25.

## Lint

```bash
ruff check .                                     # repository gate (ruff.toml)
ruff check src/services/sources src/services/cardmarket src/services/card_database_updater.py \
  src/services/data_update_manager.py src/services/data_services.py src/services/valuation_service.py \
  src/services/update_worker.py src/services/card_text_match.py src/tools \
  --select E,F,W,B,SIM --ignore E501,SIM102,SIM105    # stricter check for the new modules
ruff check duel_service src/services/duel src/ui/duel_page.py src/ui/duel_routes.py src/ui/components/duel_*.py \
  tests/test_duel_*.py tests/duel_*.py --select E,F,W,B,I --line-length 120   # duel modules
ruff check src/services/advisor src/ui/components/deck_advisor_*.py src/ui/advisor_routes.py \
  duel_service/card_facts.py duel_service/analysis.py tests/test_advisor_*.py tests/advisor_fixtures.py \
  --select E,F,W,B,I --line-length 130                                         # Deck Advisor modules
```

## Running a test server without touching other services

```bash
OPENYUGI_PORT=8097 OPENYUGI_HOST=127.0.0.1 OPENYUGI_SHOW_BROWSER=false \
OPENYUGI_SCHEDULER_DELAY=5 python /path/to/OpenYuGi/main.py   # run from an isolated working directory
```

The working directory determines `data/` and `config.json`, so a scratch
directory gives a fully isolated instance.

## Architecture overview of the new modules

| Module | Role |
|---|---|
| `src/services/multisource/downloader.py` | conditional, validated, atomic downloads |
| `src/services/multisource/state.py` | per-source status, update lock |
| `src/services/multisource/yaml_yugi.py` | YAML Yugi parsing, validation, compact cache (child process) |
| `src/services/multisource/localized_merge.py` | identity resolution and localized merge |
| `src/services/card_database_updater.py` | YAML Yugi cache + post-merge hook |
| `src/services/cardmarket/` | catalog/price guide, mapping, pricing service |
| `src/services/valuation_service.py` | collection valuation, fallback estimate, history |
| `src/services/data_update_manager.py` | jobs, locking, worker processes, scheduler |
| `src/services/update_worker.py` | worker entry point |
| `src/services/data_services.py` | application wiring |
| `src/tools/validate_data.py` | read-only data validation |
| `src/ui/components/data_sources_panel.py` | settings section |
| `src/ui/components/cardmarket_mapping_dialog.py` | DB editor mapping dialog |
