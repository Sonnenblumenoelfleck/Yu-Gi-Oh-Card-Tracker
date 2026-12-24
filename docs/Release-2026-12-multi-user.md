# Release: accounts for several people (December 2026)

Branch `feature/multi-user-support`, built on the React release (`release/2026-12-upstream-merge`, tag
`checkpoint-react-release-2026-12`). Design, decisions and measurements: [MultiUser](MultiUser.md).

## What is new

- **Accounts.** Every person signs in with an own account: own collections, decks, storages, ledger (purchases,
  sales, sealed products, openings, imports), history and undo, preferences, set-aside cards, Deck Advisor and Deck
  Generator results, duel history and replays, card scans and backups. Accounts are named inside by an immutable id;
  user names and display names can change.
- **Roles.** `admin` runs the server (settings, updates, prices, the catalog, accounts, invitations, the scanner);
  `user` works on own data only. Every route's need is checked on the server, by the route the server matched.
- **Invitations and sign-up.** Single-use invitations that expire and can be revoked; sign-up by invitation is the
  default; open sign-up (accounts with the role `user`) only when an administrator turns it on. Existing installations
  get no public sign-up.
- **Own data.** Settings → Account: profile, password, own devices and keys, download of the own data and restoring it
  (only into the own account).
- **Fair use of the server.** At most 2 deck generations and 3 engine duels per account at once, on top of the server's
  limits.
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

- Two sentinel accounts: every GET route (146) and every write route (237 calls, with the first account's names and
  ids in path and body) asked by the second account: no sentinel in any answer, the same answer as for a name that
  never existed, and no file of the first account changed (`tests/test_user_leak_scan.py`).
- Isolation, roles, invitations, sessions, keys, backups and the upgrade: `tests/test_user_isolation.py`,
  `tests/test_users.py`, `tests/test_invitations.py`, `tests/test_personal_backup.py`,
  `tests/test_upgrade_to_multi_user.py`, the scope table of every route.
- Passwords are Werkzeug scrypt hashes (as before); no own cryptography; `users.json` is written with mode 0600.

## Known limits

- The scanner and the scan review are for administrators only, until the scanner is lent to one account at a time.
- Prices, the pricing mode and price overrides are the server's, for every account.
- An administrator cannot restore another account's backup; accounts can be deactivated, not deleted.
- Tests that fail on the unchanged original project as well: `test_interrupted_rename` (2),
  `test_history_lines::test_a_corrected_card_was_not_bought_again`, `test_scan_filing` (changing).

## Tests and measurements

- pytest (`877443ef`): 6622 passed, 7 failed, 9 skipped. Of the 7, three fail on the unchanged original project as well (`test_interrupted_rename` ×2, `test_scan_filing`); four `test_scanner_engine` tests need 18 GB of free disk space for the better reader, which the test machine did not have at that moment; with enough space all 73 pass (also on the React release).
- Browser (Chromium 1440 and 390 px, `b5bdf95a`): 1738 passed, 18 failed, 80 skipped. 14 of the 18 fail on the React release as well under the same conditions (13 there in the same run); the other 4 (`search.spec.ts` ×3, `defaultPassword.spec.ts`, a contrast check during an animation) pass when run alone, repeatedly, and `search.spec.ts` fails on the React release too.
- Web: types, lint, 822 unit tests, build within its size limits.
- Memory, 2 CPUs, 4 GB, no swap: 538 MB with 1 account and with 20 (latency p50 1.6 ms, p95 under 7 ms).
