# Fork release notes (main, 22 December 2026)

This fork's `main` combines upstream OpenYuGi (MIT, up to `2d29e78`) with four feature lines developed here. Every
feature branch stays as published; `main` was fast-forwarded to the tested integration. The previous main is kept
as the tag `rollback-main-5ca33cc`.

| Feature | Since | Docs | Maturity |
| --- | --- | --- | --- |
| **Multilingual databases** (YAML Yugi), localized set codes and cross-language search | branch `feature/multi-source-database-and-pricing` | [MultiSourceData.md](MultiSourceData.md) | verified by tests and browser runs |
| **Automatic source updates** (on top of upstream's update scheduler), and TCGTracking as a new weekly source | same | [Updates.md](Updates.md) | verified |
| **Printing-specific prices**: evidence-based links, certainty, pricing modes, price review, read-only coverage report | same, phase 5 | [Prices.md](Prices.md), [CardmarketPricing.md](CardmarketPricing.md) | verified; coverage and precision measured, see Prices.md |
| **Automated Duel Engine** (optional, AGPL, separate process): automated, solo, AI and multiplayer duels | `feature/automated-duel-engine` | [DuelEngine.md](DuelEngine.md), [DuelEngine-Licensing.md](DuelEngine-Licensing.md) | verified; multiplayer hidden-information fixes included |
| **Deck Advisor** | `feature/intelligent-deck-advisor` | [DeckAdvisor.md](DeckAdvisor.md) | verified as software; its scores are heuristics |
| **Deck Generator**, historical card pools, engine-assisted optimisation | `feature/automatic-deck-generator` | [DeckGenerator.md](DeckGenerator.md) | experimental in quality: coherence measured, competitive strength **not** established |

**Tests of this release:**
- 3,604 unit tests pass (3 skipped: no downloaded release sources, no scanner images) and Ruff reports nothing.
- Browser suites:
  - price 24/24;
  - phase-1 runs A 33/33 and B 12/12;
  - Deck Advisor 27/27, repeated 3 more times;
  - Deck Generator 27/27;
  - duels 37/37;
  - multiplayer security 4/4.
- Debian 12 / Python 3.11, 2 CPUs and 4 GB, each run 8/8:
  - a fresh installation without the duel engine;
  - an upgrade from upstream data;
  - the documented upgrade from `12e7c1d`.

**Upgrading:** [Deployment-Proxmox.md](Deployment-Proxmox.md) (for `main`, use `BRANCH=main`).
**Limits:** [Known-Limitations.md](Known-Limitations.md).
**Licensing:** [Licensing-Audit.md](Licensing-Audit.md).
