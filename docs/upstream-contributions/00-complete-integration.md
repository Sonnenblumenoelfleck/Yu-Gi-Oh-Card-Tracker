# Single comprehensive PR (alternative)

Branch `contrib/complete-integration`: PRs 1–4 merged on upstream `2d29e78`. 145 files, +29,720 / −148, no new
dependency.
- Conflicts between the parts were only additions in the same places: sources, jobs, settings sections and
  `main.py`.
- It adds `tests/test_advisor_duel_facts.py`, which needs both PR 3 and PR 4.

Contents, verification and open decisions: see the four descriptions. The licensing decision of PR 4 applies to the
whole.

Tests: the full suite passes with the engine and real advisor data (3,547 passed, 2 skipped: no scanner images, and
the "engine missing" test, which is correctly skipped when the engine is present). The browser suites'
results are in the release report.

This is not the fork's `main`. The fork additionally contains its first pricing approach (phase 1: own Cardmarket
mapping, update manager and worker, fallback price) and fork-specific documents, which upstream's price book and
scheduler supersede.
