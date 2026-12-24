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
| C isolation | per account: collections, decks, UI state, ledger, purchases, sales, sealed products, openings, imports, operations, undo logs, history (audit) and its indexes, live news, storage pictures, preferences, collection values, own card scans, recovery files, duel history and replays, playtest duels (by account id); server-only: prices that change everybody's values. **Open:** scanner session lent per account (administrators only until then), personal price overrides, personal pricing mode and scanner settings |
| F advisor and generator | per account: availability index, set-aside cards, recommendation cache, generation jobs (owner, 404 for others, per-account retention); shared: synergy and edition indexes |
| G duels | per account: history and replays (rooms: the host's); shared room decks read from the host's decks |
| B3 invitations | done: single-use, expiring, revocable invitations (role from the server's record), registration by invitation by default or open (users only), public registration route with limit (`82ac7615`) |
| D migration | done: nothing moves; account taken over with name and password; old keys stay its own; old sessions end once; tested on a built old installation and a copy of a real one (`65b798e4`) |
| E interface | done: Settings → Users, invitations, registration policy, account link in the menu, profile, own data download and restore, `/register` (`dcdd0650`) |
| J backups | personal backup and restore done (`6d0aeae4`); administrator restore for another account: open |
| H resources | done: at most 2 generations and 3 engine duels per account, on top of the server's limits (`3d3fd563`) |
| I audit | done: every GET route (146) and every write route (237 calls, path parameters with the first account's names and ids) by a second account: no sentinel in any answer, the same answer as for a name that never existed, and no file of the first account changed (`tests/test_user_leak_scan.py`) |
| K measurements | done: 1, 2, 5, 10, 20 accounts, 538 MB each time (docs/MultiUser.md) |
| L release | ready to publish (`877443ef`): pytest and browser results as on the React release (see [Release-2026-12-multi-user](Release-2026-12-multi-user.md)); fixed on the way: sign-in race, scan saving, a second Operations per request that made undo wait 15 s for itself, per-account limits on the server's own work |

Checkpoints: `f8d12c57` (B1), `ecc2e6ae` (B2, C start), `0de5a295` (ledger family, history), `c611840a` (live,
storage pictures, preferences), `6a12faec` (values), `af2e15fc` (server-only price changes), `97fe2518` (role check on
the matched path, scanner held back), `796aa738` (duels), `e9a57da3` (advisor, generator), `58a5cce6` (playtest,
recovery). Tests: `tests/test_users.py`, `tests/test_user_isolation.py`, `tests/test_user_values.py`.

Next steps, in order: L release (show the push, release PR into the fork's main); then scanner lent per account,
personal price overrides, pricing mode and scanner settings per account, administrator restore of another account,
deleting an account with its export.

**Known limits of this branch** (in the release notes): the scanner is for administrators only; prices, the pricing
mode and price overrides are the server's; an administrator cannot restore another account's backup; accounts cannot
be deleted yet (only deactivated).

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
