# Development roadmap and handover

Kept up to date with every checkpoint. Order (owner's brief of 24 December 2026): React migration → secure
multi-user support → per-user persistence and backups → multi-user resource efficiency → sharing and social features
→ later phases (memory and scanner isolation, strategic duel AI, simulation, …).

## Current milestone

**Multi-user**, branch `feature/multi-user-support`, published; draft PR #2 into `release/2026-12-upstream-merge`
(its base moves to `main` once PR #1 is merged). Plan and decisions in [MultiUser](MultiUser.md); release notes in
[Release-2026-12-multi-user](Release-2026-12-multi-user.md).

| Part | State |
| --- | --- |
| Accounts, roles, invitations, migration, interface | done |
| Isolation of every personal service | done; leak scans of every GET (146) and write route (241 calls) |
| Scanner for every account | done: a session per account, one engine lent fairly (`scan_lending.py`) |
| Personal price decisions | done: mode, fallback, own prices; sums, browser, budgets, Advisor |
| Administrators' backups and restore | done: routine/full, one account, every account, one collection back |
| Account deletion | done: recoverable, journal, quarantine, bring back, purge |
| Limits per account | done: 2 generations, 3 engine duels; the server's limits apply first |
| Measurements | idle 1–20 accounts done (538 MB); simultaneous heavy activity: open |
| Security audit repeated over the new parts | open (scanner and pricing are in the scans; backup/deletion tests) |

PR #1 (React release): every check green at `54f2a376` after fixing the generator page on narrow screens (CI font),
the WebKit download name in a test, a forced click during an opening animation, and ruff F821 imports.

Next steps, in order: browser and full test runs of the new parts; CI of PR #2 (workflows run only for PRs into main:
start them by workflow_dispatch); simultaneous-activity measurements (1/2/5/10 active accounts, 2 CPUs, 4 GB); the
repeated security audit with guests; `app/live.spec.ts:12` (390 px, full runs only); then the social branch
`feature/user-sharing-and-social` from the tested multi-user checkpoint.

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
