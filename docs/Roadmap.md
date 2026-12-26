# Development roadmap and handover

Kept up to date with every checkpoint. Order (owner's brief of 24 December 2026): React migration → secure
multi-user support → per-user persistence and backups → multi-user resource efficiency → sharing and social features
→ later phases (memory and scanner isolation, strategic duel AI, simulation, …).

## Current milestone

State of 26 December 2026. Branches and pull requests in the fork (nothing goes upstream without the owner's decision):

| Branch | PR | Base | State |
| --- | --- | --- | --- |
| `release/2026-12-upstream-merge` | #1 | `main` | React release; GitHub fully green at 6c882cb4 |
| `feature/multi-user-support` | #2 (draft) | release | accounts, isolation, scanner per account, personal prices, backups, deletion |
| `feature/user-sharing-and-social` | #3 (draft) | multi-user | friends, blocking, notifications, sharing, trading; audit |
| `feature/memory-io-phase-a` | #4 (draft) | multi-user | phase A: an account's services leave memory together; measurements |
| `feature/strategic-duel-ai` | #5 (draft) | multi-user | phase B: one shared planning system, strategic opponent, simulation service |
| `feature/simulation-deck-generator` | #6 (draft) | strategic AI | phase C: simulated duels measure proposals and decide improvements |
| `feature/historical-formats` | #7 (draft) | strategic AI | phase D: a region and a day: card pool, ban list and rule of the time |
| `feature/rest-mcp-extensions` | #8 (draft) | historical formats | phase E: /api/v1/simulations, per account, with scopes |
| `feature/mobile-and-scanner` | #9 (draft) | REST | phase F: browser tests of the new choices and of a duel against the strategic computer on every width |

Measured results and their limits: docs/StrategicAI-Benchmarks.md (strategic normal against the Basic AI 78:34, 70 % of
decided duels; hard not measurably stronger than normal; the modelled opponent's turn was harmful and is off), docs/Memory.md
(phase A), docs/MultiUser.md (activity under load).

How changes are checked before a push: ruff, the full pytest suite (`--basetemp` on the disk), and the whole browser
suite in all four GitHub projects (Chromium and WebKit, 390 and 1440 px; WebKit in the Playwright container), **with the
duel engine installed** (`E2E_DUEL_DIR`) since 26 December: without it the engine tests are skipped, and a bug of the
multiplayer rooms ("Back to the room" brought the finished duel back, WebKit 3 of 3) had gone unnoticed. Phone widths are
emulated; nothing here was tested on a physical iPhone.

Open decisions for the owner:
- MCP: the tool list is at its 75,000-character budget (tests/test_mcp_evening.py); a tool for simulations needs the
  budget raised or other descriptions shortened.
- Historical ban lists are not shipped: Project Ignis's LFLists states no licence and holds no historical TCG lists. An
  owner adds them as own lists named `TCG-historical` / `OCG-historical` with their date (docs/HistoricalFormats.md).
- Upstream PRs #742 (small fixes, green) and #743 (child processes) wait for the upstream owner.

Known single failures on GitHub's runners, seen without any change of ours as well (comparison of 25 December: unchanged
upstream green in 0 of 3 runs): `app/wayBack.spec.ts`, `cards/open-gone.spec.ts`, `system/standsStill.spec.ts`,
`app/signIn.spec.ts:96`, `decks/undo.spec.ts:231`, `system/rates.spec.ts` (20 of 20 locally in sequence), `sets/sets.spec.ts:151`, `cards/merge.spec.ts:96`, `system/catalog.spec.ts:150`, `scan/scan.spec.ts:917`, `money/money.spec.ts:295`; `cards/open-gone.spec.ts:122` deleted the collection before the page had loaded (fixed); tests whose cause could be found were fixed and offered upstream (#742).

Next steps: a better model of the opponent's turn
(multi-turn planning, measured before it is switched on); phase F continued (the social pages on phone widths live on
the social branch).

## Done

| Milestone | Result | Where |
| --- | --- | --- |
| A – React migration | every fork function on the original project's React app; tested; published | branch `release/2026-12-upstream-merge` (`4c9aba30`), tag `checkpoint-react-release-2026-12`, PR #1 into the fork's `main` (open, for review); notes in [Release-2026-12-upstream-merge](Release-2026-12-upstream-merge.md) |

## Test commands

```bash
python -m pytest tests/                       # from a clean checkout; OPENYUGI_DUEL_DIR for the engine tests
cd web && npm run types && npm run lint && npx vitest run && npm run build
cd web && npx vite build --mode e2e && npx playwright test --project=chromium-390 --project=chromium-1440
```

Results of the React release: pytest 6578 passed, 4 failed (also on the unchanged original project), 9 skipped;
browser 1736 passed, 16 failed (13 identical with the original project, 3 pass alone), 80 skipped.

## Known bugs and limits

- Tests failing on the original project as well: `test_interrupted_rename` (2), `test_scan_filing` (changing),
  `test_history_lines::test_a_corrected_card_was_not_bought_again` (order of equal times).
- Multi-user branch, full run at `877443ef`: 6622 passed, 7 failed (the three above, and four scanner-engine tests that need 18 GB free disk space), 9 skipped.
- `test_scanner_engine` needs 18 GB of free disk space; below that four tests fail on every branch.
- WebKit cannot run on the development machine.
- Deck Generator euro budget bug is still in the fork's earlier published branches (fixed from the React release on).

## Licensing questions (open)

- YAML Yugi data: no licence grant for the data (pipeline AGPL only): permission needed before redistribution.
- BabelCDB: no licence; never redistributed.
- TCGTracking: no API terms; opt-in only.

## Performance (React release, 2 CPUs, 4 GB, Debian 12)

After the first updates 951 MB in the server, flat over eight update cycles (894 MB); peak 1.49 GB processes,
2.03 GB with file cache.

## Next steps

See the stage table in [MultiUser](MultiUser.md): B1 first.
