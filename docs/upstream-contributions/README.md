# Contributions offered to upstream OpenYuGi

Status 23 December 2026. Base: upstream `main` at `2d29e78` (#677). **No pull request has been opened.** The branches
below were prepared for review; whether and how to offer them is to be discussed with the maintainer first.

## Plan

| # | Branch | Title | Size | Depends on | Licence |
| --- | --- | --- | --- | --- | --- |
| 1 | `contrib/printing-prices` | Evidence-based printing links, certainty and a price review | 26 files, +1,871 / −116, 4 commits | upstream only | MIT |
| 2 | `contrib/multilingual-yaml-yugi` | Localized databases from YAML Yugi, kept current by the update scheduler | 24 files, +2,950 / −21, 1 commit | upstream only | MIT (YAML Yugi data downloaded at run time) |
| 3 | `contrib/deck-tools` | Deck Advisor and Deck Generator, with historical card pools | 57 files, +14,376 / −7, 1 commit | upstream only; uses the duel engine if present | MIT |
| 4 | `contrib/duel-engine` | Optional automated duels: native engine service, AI and multiplayer | 48 files, +10,428 / −6, 1 commit | upstream only | MIT app part + **AGPL-3.0 `duel_service/`** |
| all | `contrib/complete-integration` | 1–4 merged, for a single comprehensive PR | 145 files, +29,720 / −148 | — | as above |

**Recommended order:** 1 → 2 → 3 → 4.
- 1 and 2 are small, follow upstream's own architecture (`price_book`, `market_links`, `SourceClient`,
  `UpdateScheduler`) and are useful on their own.
- 3 is large but self-contained.
- 4 needs a licensing decision first (see below) and could also live as a separate add-on repository.

Each branch builds alone on upstream `main`, has its own tests and documentation, and adds **no new dependency**
(`requirements*.txt` are unchanged).

### How the grouping differs from the first idea

- **Printing prices and source updates** are one contribution (1). Upstream already has the update scheduler; the
  fork's own scheduler and Cardmarket mapping (phase 1) are **not** offered, because they are superseded by upstream's
  price book. The new evidence (CardTrader cross references through TCGTracking) is a scheduler job.
- **Multilingual databases** (2) bring their own scheduler job for YAML Yugi instead of the fork's update manager.
- **Historical card pools, Deck Advisor, Deck Generator and engine-assisted optimisation** are one contribution (3).
  They share one runtime, one index synchronisation and one settings section; splitting them would be a refactoring
  of its own. The engine-assisted parts work only when 4 is installed and say so otherwise.
- **Duel engine, AI and multiplayer** (4) are one contribution. The multiplayer security fixes are in it from the
  start; the earlier version without them is not offered.

## Findings while preparing (also fixed in the fork)

- The price review stored a decision under a key that `DELETE /api/v1/prices/links` did not find. It now uses the
  API's key, and DELETE also removes printing-level statements.
- YAML Yugi's check and compaction subprocesses got relative paths. They failed with a data folder outside the
  program folder.
- `child_env` replaced an existing `PYTHONPATH` instead of extending it.
- The dashboard built a timer after the page had been left (NiceGUI logged "parent slot deleted").
- `PriceBook.ready()` read the series' day lists once per card, and the day's index took about 450 ms in the first
  request (now 89 ms, built in the background).
- `GeneratorService.cancel()` returned before a killed worker had ended (found with a deliberately long engine-free
  worker).

## Upstream CI

Upstream's CI installs only `requirements-test.txt` and runs `pytest`. All branches were also run that way in a Debian
12 / Python 3.11 container.
- One upstream test (`test_deck_files_safe`) fails only when run as root.
- Upstream's PDF import tests fail with `pip install --user`, because the child runs `python -I`.
- Both behave the same on unmodified upstream and are not caused by these branches.

## AI assistance

The code, tests and documentation were written with an AI assistant (Claude, Anthropic) under the fork owner's
direction. Every commit carries a `Co-Authored-By` trailer. Each description says what was verified and how, and
what is experimental. The maintainer may prefer to review the large contributions (3, 4) in smaller parts; the
branches can be split further on request.

## Licensing

Open questions and what each would take to resolve: [LICENSING-DECISIONS.md](LICENSING-DECISIONS.md). Publishing to
the fork is held back for the branches it affects.

## Documents

- [00-complete-integration.md](00-complete-integration.md)
- [01-printing-prices.md](01-printing-prices.md)
- [02-multilingual-yaml-yugi.md](02-multilingual-yaml-yugi.md)
- [03-deck-tools.md](03-deck-tools.md)
- [04-duel-engine.md](04-duel-engine.md)
- [LICENSING-DECISIONS.md](LICENSING-DECISIONS.md)
- [MESSAGES.md](MESSAGES.md): drafts to TCGTracking, the maintainer (AGPL) and Project Ignis (BabelCDB), not sent
