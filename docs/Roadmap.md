# Development roadmap and handover

Kept up to date with every checkpoint. Order (owner's brief of 24 December 2026): React migration → secure
multi-user support → per-user persistence and backups → multi-user resource efficiency → sharing and social features
→ later phases (memory and scanner isolation, strategic duel AI, simulation, …).

## Current milestone

**B – multi-user architecture**, branch `feature/multi-user-support`, plan in [MultiUser](MultiUser.md).

Progress on `feature/multi-user-support`:

| Stage | State |
| --- | --- |
| B1 accounts | done: users store, per-account sessions and keys, admin routes, profile (`f8d12c57`) |
| B2 roles | done: scope against role, central server-route list, classification test |
| C isolation | per account: collections, decks, UI state, ledger, purchases, sales, sealed products, openings, imports, operations, undo logs, history (audit) and its indexes, live news, storage pictures, preferences, collection values, own card scans; server-only: prices that change everybody's values. **Open:** scanner session lent per account (administrators only until then), duel history and replays, advisor and generator state and jobs, personal backups, recovery files, personal price overrides, personal pricing mode and scanner settings |
| B3, D–L | open |

**Not releasable yet.** Until every personal service is kept per account, a standard user's `write` routes still reach
the taken-over account's ledger, purchases, scans and the other services not yet isolated. Nothing of this branch is
published before milestone C is complete and audited.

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
