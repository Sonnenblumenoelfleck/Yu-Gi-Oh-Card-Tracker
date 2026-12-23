# Automated duels

OpenYuGi can run complete, rule-enforced Yu-Gi-Oh! duels. All rules, costs, summons, targets, chains,
damage, life points and win conditions are executed by the **Project Ignis engine (ygopro-core)**
with the official **Project Ignis CardScripts**. OpenYuGi never implements card effects itself and never
derives behaviour from card text.

Licensing of the duel components: [DuelEngine-Licensing.md](DuelEngine-Licensing.md) ·
Protocol: [DuelProtocol.md](DuelProtocol.md)

## Modes (Playtest Board tabs)

| Mode | What it is |
|---|---|
| **Manual Playtest** | The unchanged upstream sandbox: free card movement, no rules. |
| **Automated Duel** | Two players at one device (hot seat). The board always shows the view of whoever must decide; the opponent's hand stays hidden. |
| **Solo Practice** | Your deck against a passive opponent that never acts. Opening hands, combos, chains, the action log, and a restart with a new or fixed seed. The "Unrestricted test" format allows any card in any number, e.g. Pot of Greed. |
| **AI Duel** | Against the built-in **Basic AI** (see below). Choose its deck, who starts, then restart, surrender. |
| **Multiplayer** | Two browsers on the same OpenYuGi server: private room, invitation link, deck choice, ready state, rules, timer, first player, reconnect, rematch. |
| **Duel History** | Completed duels with participants, decks, format, winner, result, turns, duration and versions; replay verification. |

The Deck Builder has a **Duel** button next to *Playtest*. It opens Solo Practice with the current deck.
Saved decks from nested deck folders, YDK import/export, Main, Extra and Side Deck are supported.

## What is reused from upstream and what is new

| Upstream (reused unchanged) | Added by this fork |
|---|---|
| The React playtest board: `Mat`, `Hand`, `CardFace` in `web/src/areas/playtest/` | `src/services/duel/presenter.py`: an engine view as upstream's `Duel` board (per seat, redacted), every engine decision as labelled actions, the log in words |
| The manual playtest `/playtest` (unchanged) | `web/src/areas/playtest/EnginePage.tsx`, `EngineDuel.tsx`, `EngineRoom.tsx`, `EngineHistoryPage.tsx`, `GuestPage.tsx`: Decks → Engine duel, rooms, history, the guest page |
| Deck files and folders, `/api/v1/decks` | `/api/v1/engine-duels` (`src/services/duel/requests.py`, `rooms.py`) and the guest routes `/api/v1/duel-public` |
| Ban lists (`data/banlists`) | `src/services/duel/*`: sessions, rooms, visibility, identity mapping, validation, AI, history |
| | `duel_service/` (AGPL): native engine host, protocol, resource bundles |

Changes to shared upstream files are deliberately small:
* `src/services/auth_middleware.py`: `/api/v1/duel-public/` is public like `/api/v1/session` (the guest has no
  account); the middleware still refuses changes from other sites and bodies over 16 KB there.
* `web/src/app/App.tsx`: `/duel/join/<code>` and `/duel/licenses` show the guest pages instead of the sign-in.
* `web/src/areas/playtest/CardFace.tsx`: a `Pictures` context for where card pictures come from (upstream's
  `/media/cards` by default; the guest page names its room's route).
* `tests/test_web_security.py`: the list of public routes names the guest routes.

## Architecture

```
Browser ──NiceGUI websocket──► OpenYuGi server (MIT)
                                 │  DuelSession: seats, authorization, timers, redaction, AI turns
                                 │  JSON lines (openyugi-duel/1)
                                 ▼
                       duel worker process (AGPL)  ── one process per duel
                                 │  ctypes
                                 ▼
                       libocgcore.so + CardScripts (Lua) + card databases (SQLite)
```

* **Isolation:** each duel runs in its own worker process. The worker has rlimits (1 GiB address
  space, CPU time, files), runs at nice 5, has a parent-death signal, and has a 20-second per-request
  watchdog. A native crash, hang or memory blow-up ends only that duel; the server and other duels
  keep running (tested).
* **Authority:** the engine decides everything. The browser sends answers to the engine's prompts
  (with the prompt's sequence number). The worker checks each answer against the prompt; the engine is
  the final judge (`MSG_RETRY`).
* **Determinism:** the duel seed and a deterministic deck shuffle (the engine itself does not shuffle
  the initial deck). A replay record holds the configuration, the raw decisions and a final-state digest.
* **Script safety:** scripts are loaded only by base name from the bundle's whitelisted script
  directories. Unsafe Lua libraries are disabled, and user-uploaded scripts are impossible.

## Engine-enforced mechanics (tested against the real engine)

Every row below is backed by a test in `tests/test_duel_engine_cards.py` that runs the real engine
(32 tests), plus random-duel protocol fuzzing:

| Mechanic | Tested with |
|---|---|
| Drawing, phases, turn order, hand size limit | sessions and browser E2E |
| Normal, Tribute and Special Summon | Mystical Elf, Summoned Skull, Monster Reborn |
| Ritual Summon (level sum) | Black Luster Ritual |
| Fusion Summon | Polymerization → Blue-Eyes Ultimate Dragon |
| Synchro Summon | Junk Synchron + Mystical Elf → Black Rose Dragon |
| Xyz Summon, materials | Utopia (materials reported) |
| Pendulum scales and Pendulum Summon | Stargazer + Timegazer Magician |
| Link Summon, Extra Monster Zone, link markers, material count | Salamangreat Heatleo (LINK-3) |
| Tokens | Volcanic Trooper → Bomb Token |
| Spells, quick-play, traps, set cards | Raigeki, MST, Mirror Force, Solemn Judgment |
| Trigger, ignition, quick and continuous effects | Volcanic Trooper/Emperor, Salamangreat of Fire, Ash Blossom |
| Activation conditions ("during your opponent's turn", "if you control no cards") | Ring of Destruction, Infinite Impermanence |
| Costs | Solemn Judgment (half LP), Volcanic Trooper (discard), Volcanic Emperor (banish 3 Pyro) |
| Targeting, including hidden face-down targets | MST, Monster Reborn, Heatleo |
| Chains with multiple links, negation of activations and effects | Ash Blossom, Infinite Impermanence, Solemn Judgment |
| Once-per-turn restrictions | Volcanic Trooper |
| Revive limit (improperly summoned monster cannot be revived) | Raging Phoenix |
| GY effects | Raging Phoenix revival with ATK gain |
| Counters | Breaker the Magical Warrior |
| Position changes | next-turn repositioning |
| Attacks, direct attacks, battle damage, destruction by battle | BEWD vs. Giant Soldier of Stone |
| Destruction, banishment, burn damage to both players | Raigeki, Dark Hole, Ring of Destruction, Bomb Token |
| Victory: LP 0 (incl. negative LP), deck-out, surrender, timeout, disconnect | engine and session tests |

In the browser every engine prompt type has controls: idle and battle commands, yes/no and effect
prompts, options, card selection (also by clicking cards on the board), tributes, level sums, the
iterative select/unselect prompt, chains, zones (also by clicking zones on the board), positions,
ordering, counters, race/attribute/card/number declarations, and rock-paper-scissors. Chain windows in
which you cannot activate anything are passed automatically; whenever a response is possible, you are
asked.

## Formats

| Format | Engine rules | Banlist | Status |
|---|---|---|---|
| TCG | Master Rule (MR5) + TCG SEGOC rule (as EDOPro's "TCG rulings") | newest `TCG_*.json` | supported (default) |
| OCG | MR5 | newest `OCG_*.json` | supported |
| Casual | MR5 + TCG SEGOC rule, 20–60 card Main Deck | none | supported |
| Unrestricted test | MR5 + TCG SEGOC rule, any count | none | testing only |
| GOAT | EDOPro `DUEL_MODE_GOAT` flags, GOAT script overrides, Xyz/Pendulum/Link forbidden | `Goat_*.json` | **experimental**: scripts and rulings are only partly historical |
| Edison | – | – | **not supported** (needs historical card behaviour) |
| Rush Duel | – | – | out of scope |

Defaults: 8,000 LP, 5-card hand, 1 draw per turn, starting player configurable or random. Deck
validation checks:
* deck sizes, copy limits and banlist (alternate artworks count as the same card);
* Main/Extra Deck placement and the format's forbidden card types;
* that every card exists in the engine database with a script.

**Owned cards only** (off by default) additionally requires the copies in a chosen collection.

## Card identity

`src/services/duel/identity.py` maps OpenYuGi IDs to engine codes, in this order:

1. **exact** password, which keeps alternate artworks;
2. **artwork**: another image ID or alternative password of the same OpenYuGi card;
3. **name**: a unique exact English name;
4. otherwise **missing**.

Leading zeros are accepted. Missing cards and cards without a script are listed when the deck is
checked and block the start. Nothing is substituted silently. Names and texts on the board come from
the OpenYuGi database in the UI language (e.g. German); the engine database is used for rules.
Duels never write to collections or decks; the browser E2E test compares file hashes before and after.

## Multiplayer and security

* **Room setup:** the host creates a room. The 8-character room code plus a 32-character secret guest
  token form the invitation link. The guest needs no OpenYuGi account. The host's session uses a
  separate host token.
* **What guests can reach:** the page `/duel/join/<code>` (duel only, no navigation; the token moves from the
  address into the browser's storage) and the routes under `/api/v1/duel-public/rooms/<code>`, each with the
  guest token and only for the guest's side: the lobby, its name and deck, readiness, its view of the duel, its
  decisions, card names to declare, and card pictures (`…/cards/<id>`) of its own deck and of cards visible in
  its own redacted view only. Plus the licence page `/duel/licenses` (`/api/v1/duel-public/licenses`, without
  paths of the server). Collections, decks, prices, the rest of the API, settings and the image cache stay
  behind the login (tested in `tests/test_api_duel_guests.py`: 401/403/404, cross-site and size refusals).
* **Presence:** the pages ask for their view about every second. A seat that has not asked for 10 seconds counts
  as gone; after the room's grace time (90 s) it loses, as with the closed connection of the old pages.
* **Guest decks:** guests choose a deck the host shared for this room, or paste a YDK list. They never
  see the host's deck list.
* **Server authority:** answers are accepted only from the seat that must decide, for the current
  prompt number. Duplicate, stale, out-of-turn and invalid answers are rejected.
* **Hidden information:** every view is redacted on the server for its seat before it is sent, so no
  hidden card ever reaches the other browser, not even in the DOM or the websocket stream. This covers
  hands, face-down cards, Set cards, the opponent's Extra Deck, deck contents and order, and selection
  hints. Event redaction is an explicit allow-list modelled on the YGOPro reference server:
  * cards confirmed in the Deck go to the confirming player only;
  * event, message, selection and effect hints go to their player only;
  * an engine message type that is not classified is withheld (and logged), never forwarded.
* **Security investigation (December 2026)**, after one unexplained failure of the browser check
  "host hand never sent to guest":
  * **Every guest-facing channel was reviewed:** the board payload and log text (both built only from
    the seat's redacted view), prompts, DOM, websocket frames, HTTP responses, reconnects, rematches,
    concurrent rooms, duel history and replays (admin-only).
  * **Fixed: image-cache probing (real leak).** The image route served any cached image to a room
    token. Both decks' images are cached at duel start, so a guest could probe card ids (200 vs 404)
    and learn the host's deck list, as well as the owner's other cached cards. It now serves only the
    participant's own deck and cards in their own view; anything else is a 404. Demonstrated on the old
    code with the browser test.
  * **Fixed: three event-filter gaps** (deck confirmations, private hints, unclassified events). They
    never reached the browser, because the UI renders no text for those events, but they broke the
    documented redaction boundary.
  * **Not explained:** the original failure ("Monster Reborn" found on the guest page). No mechanism
    was found that could cause it, and it did not recur in more than 20 full and targeted runs. The
    browser test now records the surrounding text if it ever happens again.
  * **Tests:** `tests/test_duel_hidden_information.py` plays 8 held-out seeds plus reconnect, rematch
    and concurrent-room scenarios against the real engine. The host holds sentinel cards that can
    never become public. After every step the test checks the guest view, the observer view, the exact
    browser payload and log lines, and the image route for sentinel ids, names and image URLs; the oracle
    is independent of the code under test. Mutation checks confirm that disabling hand or draw
    redaction, or the deck-confirmation rule, fails the tests. A browser variant scans every websocket
    frame, HTTP response and DOM snapshot of the guest and probes the image route.
* **Disconnects:** a disconnected player has 90 seconds to reconnect. The same link or a page reload
  restores the seat; after that the opponent wins by disconnect. Optional turn timers (3/5/10 minutes
  per turn) end the duel when time runs out.
* **Future accounts:** seats are tied to tokens, not to the admin login, so proper multi-user accounts
  can later replace guest tokens without changing sessions.

## AI opponents

* **Basic AI (built in):** a generic heuristic player. It summons its strongest monster, uses available
  effects and responses, sets traps and attacks when favourable. It plays legal moves only (the engine
  enforces them) and decides from the same redacted view a human would see, so it never sees hidden
  cards. It is **not** a deck-specific strategy engine.
* **Passive opponent:** the Solo Practice dummy. It never acts and only answers mandatory decisions.
* **WindBot Ignite: not integrated yet (blocker).**
  * The maintained source is https://github.com/ProjectIgnis/windbot (C#, AGPL-3.0; the
    GitHub mirror `ProjectIgnis/WindBot-Ignite` has been archived since 2021). It has 46 deck executors,
    e.g. Salamangreat, Blue-Eyes and Sky Striker.
  * Commit `bffe6b6` builds here with .NET 8 (0 errors).
  * WindBot is a *network client of the EDOPro room protocol*, not of the engine API. It needs an
    EDOPro-compatible room server: handshake and version check, room and lobby packets, deck upload,
    rock-paper-scissors and turn choice, and game messages processed the way EDOPro's server does it
    (`MSG_START`, `UPDATE_DATA`/`RELOAD_FIELD` refreshes, per-player masking).
  * That server layer does not exist in OpenYuGi yet. It is the specific blocker, and it is a
    self-contained next step: a small EDOPro-protocol bridge inside `duel_service` that connects one
    WindBot process per AI duel. .NET 8 would also be needed on the LXC.

## Duel history and replays

Finished duels are stored in `data/duels/history.jsonl`, with a replay record in
`data/duels/replays/<id>.json`. Each entry holds:
* participants, mode, format, decks, winner and reason, turns and duration;
* the engine, CardScripts and database commits and the bundle ID.

Replays contain full deck lists and are only available to the logged-in administrator. *Re-run
replay* starts a worker with the original bundle and replays every decision. It reports whether the
final board state is identical, and it reports when the needed bundle is no longer installed.

## Resources: install, update, rollback

Settings → **Duel Engine** shows:
* installation status, bundle and protocol;
* engine, CardScripts and database commits and dates;
* the card count, playable cards and missing scripts;
* the compatibility check, last update and errors, rollback depth and active duels.

| Command | Shell equivalent |
|---|---|
| Install pinned versions | `python -m duel_service.resources install` |
| Update to latest (validated) | `python -m duel_service.resources install --latest` |
| Verify | `python -m duel_service.resources verify` |
| Roll back | `python -m duel_service.resources rollback` |

**How an update works:**
1. Bundles are built in a staging directory, then verified: engine API check, a smoke duel in which
   Pot of Greed must draw 2, script errors, and card coverage.
2. Only a verified bundle is activated. The previous bundles are kept (last-known-good).
3. Running duels keep their bundle until they end: each worker marks the bundle it uses, and pruning
   skips marked bundles.

Optional automatic updates (weekly/monthly) are off by default.

Pinned versions (as of 2026-12-18):

| Component | Commit | Notes |
|---|---|---|
| ygopro-core | `e7f3e9b` (2026-11-21), API 11.0 | EDOPro's release pins `e09e644`; master is 18 commits ahead and is what current CardScripts target |
| CardScripts | `9b20eee` (2026-12-16) | |
| BabelCDB | `bfbb635` (2026-12-16) | `cards.cdb` + `release-*.cdb` (+ `goat-entries.cdb` for GOAT) |
| Distribution strings | `54a6e23` | |

Coverage: 14,917 cards, of which 14,915 are playable (2 without a script).

## Performance (measured)

| Measurement | Result |
|---|---|
| Worker start (spawn → ready) | 36 ms (card data and scripts load lazily, 2 ms) |
| First duel start including script loading | 16 ms |
| Memory per duel worker | 32–33 MB RSS (flat during a duel) |
| 1 AI-vs-AI duel at full speed | 1.1 ms average decision latency, ~1 CPU core while running |
| 2 duels | 1.2 ms average |
| 5 duels | 3.9 ms average / 7.7 ms max |
| 10 duels | 8.4 ms average / 15 ms max, ~2 cores in total |
| Stress | 148 random duels with random card pools, 49,735 decisions, 17 prompt types: no protocol errors, no script errors |
| Cleanup | no worker left after any test or shutdown |

Note that all 10 duels ran *simultaneously at full speed with computer players on both sides*; human
duels use far less CPU. The OpenYuGi server's own memory is unchanged by duels except for the card name
lookups it already loads. 4 vCPU / 8 GB is ample.

## Tests

```bash
python -m duel_service.resources install        # once, for the real-engine tests
python -m pytest tests/test_duel_*.py           # real engine, sessions, protocol, visibility, resources
```

Real-engine tests are skipped automatically when no bundle is installed. The browser end-to-end
test (Playwright, real server) is described in [Development.md](Development.md).

## Limitations

* AI: only the generic Basic AI; WindBot needs an EDOPro room-protocol bridge (see above).
* GOAT is experimental; Edison and Rush are not supported.
* Spectators are not implemented; rooms are strictly 1-vs-1.
* Replays are verified by re-execution; there is no step-by-step replay viewer yet.
* The card-name declaration prompt (`announce_card`) uses a text search; the engine rejects names
  that the effect does not allow.
* Playwright WebKit could not run on the development machine (Manjaro lacks the Ubuntu ICU 74, libjxl 0.8
  and libbacktrace builds it needs). Mobile was tested with Chromium's iPhone 13 emulation (touch,
  viewport, user agent), not on a physical iPhone or real Safari.
