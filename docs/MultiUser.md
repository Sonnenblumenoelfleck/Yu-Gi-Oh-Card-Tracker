# Multi-user support: inventory, architecture, plan

Branch `feature/multi-user-support`, based on the tested React release (tag `checkpoint-react-release-2026-12`,
`4c9aba30`). Goal: several accounts on one server, each with its own collections, decks, storage and everything else
personal; shared card data, prices and engine resources once for all. Several sign-ins to one shared collection is
not the goal.

## 1. What the original project has (24 December 2026)

| Part | State | Where |
| --- | --- | --- |
| Account | exactly one, in `config.json` (`auth_username`, `auth_password_hash`, scrypt via Werkzeug) | `src/services/auth_service.py` ("Single-user authentication") |
| Sessions | server-side, hashed tokens, sliding lifetime, revision per password; no user | `src/web/sessions.py`, `data/sessions.json` |
| API keys | hashed, scopes `read` / `write` / `admin`, expiry, revocation; no owner | `src/services/api_key_service.py`, `data/api_keys.json` |
| Principal of a request | kind, name, scope, key or session id; no user id | `src/api/auth.py` |
| Actor of an operation | context variable, set by the middleware, follows into threads (`io_bound`) and the history | `src/core/actor_context.py` |
| Scope rule | GET `read`, changes `write`, settings, catalog and updates `admin` | `src/api/auth.py`, `AGENTS.md` |
| Duel guest | token of one room, public routes `/api/v1/duel-public` | fork, `src/api/routes_duel_public.py` |

Everything personal is global: every service is one module-level instance with fixed paths under `data/`.

## 2. Classification of the persisted data

**Owned by one user** (moves to `data/users/<user id>/`, same layout below it):

| Data | Path today | Service |
| --- | --- | --- |
| Collections, storage definitions and assignments, storage pictures | `collections/`, `collections/storage/` | `persistence`, `storage_service`, `operations` |
| Decks, deck folders, notes, deck library index | `decks/`, `decks/.deck_library.json` | `persistence`, `deck_library_service` |
| Purchases, sales, ledger, openings, sealed products | `ledger/`, `purchases/`, … (`journal.jsonl`) | `ledger_service`, `purchases_service`, `sale_service`, `product_service`, `opening_service`, `results_service` |
| Imports in progress | `imports/` | `import_draft_service` |
| Scans, scan sessions, review queue, own card scans | `scans/`, `scan_frames/`, `review_queue.json`, card scan links | `scan_session`, `review_desk`, `scan_saver`, `card_scans` |
| Preferences, scanner settings | `preferences.json`, `scanner_config.json` | `preferences` |
| Value per collection and day | `prices/collection_totals.json`, `prices/valuation_history.json` | `collection_totals`, `valuation_history` |
| Prices entered by hand for own copies | price history entries of kind "manual" | `pricing_service` (to separate from shared links) |
| History of own changes | `audit/` entries about own collections, decks, ledger | `audit` (to route per entity) |
| Changelogs (undo) | `changelogs/` | `changelog_manager` |
| Deck Advisor state per collection, exclusions, generator results, generation settings | `advisor/sync_state.json`, `advisor/exclusions.json`, jobs | advisor and generator services |
| Duels: history and replays; manual playtest duels | `duels/` | `duel.history`, `playtest_duels` |
| Jobs and their results | `jobs/` | `jobs` |
| API keys, sessions | `api_keys.json`, `sessions.json` | gain an owner (stay in one file each) |
| Personal backups | `backups/` (user exports) | backup service |

**Shared by all**: card databases and overlay (`db/`), catalog state (`catalog/`), card and set pictures
(`images/`, `img/`, `sets/`, `flags/`), sources and price datasets (`sources/`, `prices/raw`, `prices/series`,
`prices/current.json.gz`, `prices/links.json.gz`, `rates.json`), ban lists, Deck Advisor card index and edition
index (`advisor/index.json.gz`, `editions.json.gz`, `card_facts.json`), duel engine (`duel/`), OCR models.

**Restricted administrative data**: server settings (`config.json`), the account list, update and source settings,
automatic backups of the whole server, diagnostics, global product links stated for everyone
(`prices/recorded_links.json`).

**Needs a decision per entry**: stated product links. Today one statement changes the value for everybody. Plan: the
shared link list stays, managed by administrators only (it identifies products, it is not a price); a user's own
price for a copy is personal.

## 3. Architecture

Decision: **keep the JSON persistence; one data folder per user**, selected per request through the actor that the
middleware already sets. No new database. Reasons: the original project's persistence, locking, atomic writes, audit
and backup all work on files; a per-user folder keeps every existing write path, lock and test; backup and restore of
one user is one folder; cross-user collisions and path traversal are impossible by construction because a user never
names a folder; no migration of formats, only of places.

- **Users**: `data/users.json` (atomic writes, cross-process lock). Record: immutable id (128-bit random, hex), unique
  username (compared case-insensitively), display name, optional email, role (`admin`, `user`), active, password hash
  (Werkzeug scrypt, as today), created, last sign-in, password revision. Folders are named by id only.
- **Principal and actor** gain `user_id` and `role`. Sessions and API keys gain `user_id`; a key's scope can never
  exceed its owner's role (`user`: up to `write`; `admin`: up to `admin`).
- **Personal services**: the module-level instances become proxies (`UserScoped`) that hand every call to the
  instance of the current user, made lazily with the user's folder and kept in a bounded cache. Code that imports
  `persistence` keeps working; a call without a user (background) must name one (`acting_as`), otherwise it fails
  instead of touching someone's data.
- **Background jobs** that work on personal data (values per collection, advisor index sync) iterate over the active
  users, each in its own context.
- **Shared caches** (card database, search index, price book, advisor card index) stay single instances.
- **Duel guests** stay outside the account system: room token only.

### Decisions taken while building (24 December 2026)

- **The taken-over account keeps `data/`.** Instead of moving its personal data into `data/users/<id>/`, the account
  taken over from the single-user installation keeps the original layout; only further accounts get
  `data/users/<id>/`. Nothing of an existing installation moves, the original project's paths and tests stay valid,
  and every further account is still completely separate. A personal backup of that account selects its personal
  paths (section 2) instead of one folder. (`src/core/user_scope.py`)
- **Scope and role are two things.** The scope says how strong a credential is over its account's own data (sessions:
  complete; keys: as made, never stronger than their maker). Administering the server is the role's: a central list of
  server routes (`SERVER_ADMIN_PREFIXES` in `src/api/auth.py`) needs an administrator, whatever the scope. A test keeps
  every route needing `admin` classified as server or personal. Routes whose data is not yet kept per account are on
  the server list until they are.

- **The scanner is lent to one account at a time** (`src/services/scan_lending.py`). Its recognition engine (OCR and
  picture models) exists once: an engine per account would multiply the models (out of memory with 4 GB), and pictures
  of two tables must not be mixed (the engine follows the cards on one table). Every account has its own scan session
  (folder, queue, review, saving); the engine is lent to the account that reads and passes after 20 s without pictures,
  or after 120 s while another waits. Waiting sessions ask again every 3 s; one that stopped asking loses its place.
  On a change of holder the engine forgets the old table and learns the new account's last cards. The pool's lock
  guards only who holds the engine: the engine has its own lock and calls back into sessions (holding both deadlocked
  the first version; a test keeps it so). Each session's worker acts for its account. The scan lab is administrators'.
- **Price decisions are personal, market data is shared** (`src/services/personal_prices.py`). The pricing mode, the
  fallback for copies without a price and own prices of printings and sealed products are an account's; price series,
  the bulk file and product links (corrected by administrators) are the server's. The price book applies an account's
  own prices in `values()`, so every server sum follows; the browser's prices are finished per account from the shared
  columns; budgets (`cheapest_by_card`) replace the market's value of exactly the printing with an own price.
- **Deleting is recoverable** (`src/services/account_deletion.py`): a journal of repeatable steps, then the account's
  folder moves in one rename to `data/users/.deleted/`, with its record. Duels with it stay in the other participants'
  histories (their own folders), under the name it had; rooms it hosted are closed; nothing shared is touched.
- **Roles are checked on the path the router matched** (`scope["path"]`): the route object of an included router knows
  only its own part of the path, so a check on it missed every route of such a router (found by a test).

## 4. Migration of an existing installation

At the first start of this version (data version 3, so the original project's automatic backup
`openyugi-before-update-v3-*.zip` of `data/` and `config.json` is made first; the account is taken over after it):

1. The account in `config.json` becomes the first user, role `admin`, same username and password hash
   (`OPENYUGI_ADMIN_USERNAME` / `OPENYUGI_ADMIN_PASSWORD_HASH` still win, as before).
2. Its personal data stays where it is (see the decisions above); nothing is moved, copied or rewritten, so there is
   nothing that could be half moved, and nothing to count or to journal.
3. API keys without an owner act for this account; sessions of the older version end once (sign in again).
4. A single-user installation has no data of unknown owner: everything in `data/` was that account's. Nothing is
   guessed for other accounts; they begin empty.
5. A second start changes nothing (`users.json` exists; it is read, never made again). A damaged `users.json` stops
   the sign-in with a reason instead of making a new administrator.

Tested (`tests/test_upgrade_to_multi_user.py`, and on a copy of a real older fork installation: 4 collections, 374
copies, 8 decks, 9 duels, the same before and after; nothing moved): the account is taken over with its name and
password, old keys act for it, old sessions end once, a second start changes nothing.

Rollback: stop and check out the release. The older version reads `config.json` (unchanged), `data/` (unchanged) and
`sessions.json` (it ignores the new field). Accounts made after the upgrade, and their data in `data/users/`, are not
reachable with the older version (export them first: their personal backups).

## 5. Stages and acceptance criteria

| Stage | Content | Accepted when |
| --- | --- | --- |
| B1 | users store, sign-in per user, password change and reset, sessions and keys with owner, activation, last sign-in, roles | two users sign in independently; revocation and deactivation end sessions and keys at once; no plaintext anywhere; tests |
| B2 | roles and scopes: admin routes for admins only, users up to `write`; administrators reach other users' data only through named admin functions | a scope table test per route and role |
| B3 | invitations (single use, expiry, revocation, rate limit), registration off by default, optional open registration | token reuse, expiry and escalation tests |
| C | per-user folders and `UserScoped` services; background jobs per user; shared data once | two-user sentinel tests over every route that returns personal data; memory with 1 and 20 accounts |
| D | migration with journal, counts, idempotence, interruption | repeated and interrupted migrations on copies of real older installations |
| E | account menu, Settings → Users, invitations, personal dashboard | browser tests at 390 and 1440 px |
| F, G | advisor, generator and duels per user | job and replay isolation tests |
| H–L | resource limits, security audit, backups per user, measurements with 1–20 accounts, release | see the brief |

## Administrator recovery

If no administrator can sign in, whoever can run commands on the server gets back in:

```bash
python -m src.cli users list
python -m src.cli users reset-password <name>     # asks for the password (or reads it from standard input)
python -m src.cli users make-admin <name>
python -m src.cli users activate <name>
```

`OPENYUGI_ADMIN_USERNAME` / `OPENYUGI_ADMIN_PASSWORD_HASH` still set the taken-over account's name and password.

## Measured (24 December 2026)

Debian 12 container, 2 CPUs, 4 GB, no swap, data of a real older installation, automatic updates off; every account
signs in, makes a collection and opens its pages twice (`~/oy-memtest/run_accounts.sh`):

| Accounts | Server (RSS) | Processes (anon) | File cache | Latency p50 / p95 |
| --- | --- | --- | --- | --- |
| 0 (started) | 503 MB | 451 MB | 93 MB | – |
| 1 | 538 MB | 487 MB | 93 MB | 1.7 / 798 ms (first, cold) |
| 2 | 538 MB | 487 MB | 93 MB | 1.7 / 7.0 ms |
| 5 | 538 MB | 487 MB | 93 MB | 1.6 / 6.2 ms |
| 10 | 538 MB | 487 MB | 93 MB | 1.6 / 6.3 ms |
| 20 | 538 MB | 487 MB | 93 MB | 1.6 / 6.7 ms |

An account costs next to nothing by itself: the card database, prices and indexes exist once. The accounts measured
had small collections; a large collection costs memory while it is open, as with one account. Heavy work is bounded
per account (2 generations, 3 engine duels) on top of the server's limits; twenty accounts doing heavy work at once
was not measured and is not claimed.

## Measured under simultaneous activity (25 December 2026)

Debian 12 image, Python 3.11, 2 CPUs, 4 GB, no swap, data of a real older installation (`~/oy-memtest/run_activity.sh`,
`mem/activity.py`). For 3 minutes every account at once: its pages (collections, home, the collection, decks, history,
preferences), saving its deck, the Advisor (3 in 10 rounds), deck generations one after another (each waited for), one
automated duel (AI against AI), and with the scanner a picture every other round. Price and catalog updates were not
run (they fetch from the internet); multiplayer rooms were not measured (two browsers each).

| Active accounts | Copies each | Scanner | Peak memory | PSS | Pages p50 / p95 | Deck save p95 | Advisor p95 | Longest wait of a generation | OOM |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1,000 | no | 761 MB | 684 MB | 6 / 30 ms | 33 ms | 17 ms | 1.8 s | 0 |
| 2 | 1,000 | no | 776 MB | 696 MB | 12 / 224 ms | 78 ms | 72 ms | 2.2 s | 0 |
| 5 | 1,000 | no | 866 MB | 769 MB | 25 / 391 ms | 840 ms | 675 ms | 5.7 s | 0 |
| 10 | 1,000 | no | 955 MB | 861 MB | 61 / 652 ms | 2.1 s | 7.1 s | 11.4 s | 0 |
| 5 | 5,000 | no | 1,003 MB | 898 MB | 73 / 751 ms | 1.3 s | 1.1 s | 7.4 s | 0 |
| 2 | 1,000 | yes | 2,951 MB | 2,521 MB | 80 / 1,217 ms | 683 ms | 1.4 s | 3.7 s | 0 |
| 5 | 1,000 | yes | 2,937 MB | 2,775 MB | 124 / 2,505 ms | 3.6 s | 3.8 s | 15.3 s | 0 |

No memory pressure worth naming (peak 0.4 %), no OOM. Memory grows by about 20 MB per active account; the scanner's
engine costs about 2 GB once, also with five accounts scanning (it is lent, not copied). The two CPUs are the limit:
from five very active accounts the answers slow down noticeably, at ten the Advisor takes up to 7 s. Generations
never starve: each account has at most two under way, so another account's waits behind at most two of each.
These are deliberately busy accounts (a request every 0.5 to 2 s each, generations without a pause); people at a
table are far slower. Twenty simultaneous heavy workloads were not measured and are not claimed.
