# Release: accounts for several people (December 2026)

Branch `feature/multi-user-support`, built on the React release (`release/2026-12-upstream-merge`, tag
`checkpoint-react-release-2026-12`). Design, decisions and measurements: [MultiUser](MultiUser.md).

## What is new

- **Accounts.** Every person signs in with an own account: own collections, decks, storages, ledger (purchases,
  sales, sealed products, openings, imports), history and undo, preferences, set-aside cards, Deck Advisor and Deck
  Generator results, duel history and replays, card scans and backups. Accounts are named inside by an immutable id;
  user names and display names can change.
- **Roles.** `admin` runs the server (settings, updates, the server's prices and product links, the catalog, accounts,
  invitations, the scan lab); `user` works on own data only. Every route's need is checked on the server, by the route
  the server matched.
- **Invitations and sign-up.** Single-use invitations that expire and can be revoked; sign-up by invitation is the
  default; open sign-up (accounts with the role `user`) only when an administrator turns it on. Existing installations
  get no public sign-up.
- **Own data.** Settings → Account: profile, password, own devices and keys, download of the own data and restoring it
  (only into the own account).
- **Fair use of the server.** At most 2 deck generations and 3 engine duels per account at once, on top of the server's
  limits.
- **The scanner for everybody.** Every account scans into its own collections: its own scan session (queue, results,
  questions, target collection, pictures) in its own folder. The recognition engine exists once and is lent to the
  account that reads: the others' pictures wait in their own queues; the engine passes after 20 s without pictures, or
  after 120 s while another account waits. The scan lab and the second look stay with administrators.
- **Own price decisions.** Each account chooses its pricing mode, the fallback for copies without a price, and its own
  prices of printings and sealed products (card page, under How sure; Settings → Prices). They count in that account's
  sums only: collection values, value history, deck values and budgets, missing cards, the Advisor's price filter. The
  market data and which product a printing is stay the server's; accounts without a choice follow the server's settings.
- **Administrators' backups and recovery.** One account's backup (collections and decks, or all of its own data), a
  backup of every account (accounts and keys only when asked, as hashes), restoring into one account after typing its
  name, and bringing back a single deleted or damaged collection. All in the history.
- **Deleting accounts.** Recoverable: the account is signed out, its keys and invitations revoked, its work stopped and
  its data moved to a quarantine, from where it can be brought back (deactivated) or removed for good. Not the own
  account, not the last active administrator, not the account taken over from the single-user version. An interrupted
  deletion is finished at the next start.
- **Recovery.** `python -m src.cli users list | reset-password | make-admin | activate` for a server where no
  administrator can sign in.

## Upgrade

Nothing moves. At the first start the original project's automatic backup of `data/` and `config.json` is made
(`data/backups/openyugi-before-update-v3-*.zip`); then the account in `config.json` becomes the first administrator,
with the same name and password. Its data stays where it is; API keys keep working for it; open sessions end once
(sign in again). Other accounts get their own folder `data/users/<id>/`.

Proxmox LXC (Debian 12, native): the same steps as for the React release
([Release-2026-12-upstream-merge](Release-2026-12-upstream-merge.md)), with this branch; no new packages.

## Rollback

Stop the service and check out the React release. It reads `config.json` and `data/` as before (unchanged) and
ignores what it does not know (`users.json`, `data/users/`, the owner field of sessions). Accounts made after the
upgrade are not reachable with the older version: download their data first (Settings → Account), or keep the backup
`openyugi-before-update-v3-*.zip`.

## Security checks

- Two accounts with different sentinel data, in both directions (`tests/test_user_leak_scan.py`):
  - a user reads every GET route (146) with the administrator's names and ids: no sentinel in any answer, and the same
    answer as for a name that never existed;
  - an administrator reads every GET route with a user's names and ids: the same, except the named recovery functions
    (every account's backup, the whole server's backup), which are for administrators and written to the history;
  - a user calls every write route (244 calls) with the administrator's names and ids, and an administrator every
    normal write route (155 calls) with a user's: no file of the other account changes.
- A duel guest with a room's token sees its room only: no account id, no collection or deck names, and the normal API
  answers it 401.
- Scanner (two accounts scanning at once), personal prices (two accounts with different modes, fallbacks and own
  prices), administrators' backups and restores, deletion (sign-out, key revocation, quarantine), per-account limits:
  `tests/test_scanner_per_account.py`, `tests/test_personal_prices.py`, `tests/test_account_admin.py`,
  `tests/test_users.py`, `tests/test_user_isolation.py`, `tests/test_invitations.py`, `tests/test_personal_backup.py`,
  `tests/test_upgrade_to_multi_user.py`, the scope table of every route.
- Passwords are Werkzeug scrypt hashes (as before); no own cryptography; `users.json` is written with mode 0600.

## Known limits

- One recognition engine per server: while one account reads cards, another account's pictures wait (fairly, see
  above). A server with more memory could lend more than one; not built.
- The account taken over from the single-user version cannot be deleted (its `data/` holds the server's data too);
  it can be deactivated once another account is an administrator.
- Own prices for sealed products count in the server's sums; the browser's sums show the market's value for sealed
  products until the page asks the server.
- Browser test `app/live.spec.ts:12` (390 px) failed in 2 of 3 full runs of this branch and in none of 3 of the React
  release; it passes alone (20 of 20) and under parallel load (210 of 210). Under investigation: in the failed runs a page
  loads a collection again right after the answer to its own change.
- Tests that fail on the unchanged original project as well: `test_interrupted_rename` (2),
  `test_history_lines::test_a_corrected_card_was_not_bought_again`, `test_scan_filing` (changing).

## Tests and measurements

- pytest (`877443ef`): 6622 passed, 7 failed, 9 skipped. Of the 7, three fail on the unchanged original project as well (`test_interrupted_rename` ×2, `test_scan_filing`); four `test_scanner_engine` tests need 18 GB of free disk space for the better reader, which the test machine did not have at that moment; with enough space all 73 pass (also on the React release).
- Browser (Chromium 1440 and 390 px, `b5bdf95a`): 1738 passed, 18 failed, 80 skipped. 14 of the 18 fail on the React release as well under the same conditions (13 there in the same run); the other 4 (`search.spec.ts` ×3, `defaultPassword.spec.ts`, a contrast check during an animation) pass when run alone, repeatedly, and `search.spec.ts` fails on the React release too.
- Web: types, lint, 822 unit tests, build within its size limits.
- Memory, 2 CPUs, 4 GB, no swap: 538 MB with 1 account and with 20 (latency p50 1.6 ms, p95 under 7 ms).
- Simultaneous activity (2 CPUs, 4 GB): 1, 2, 5 and 10 busy accounts at 761 to 955 MB, 5 accounts with 5,000 copies
  each at 1,003 MB, 2 and 5 accounts scanning at about 2.9 GB (the engine once); no OOM, no memory pressure. From five
  busy accounts the answers slow down (two CPUs); details in MultiUser.md. Twenty heavy workloads at once: not measured.
