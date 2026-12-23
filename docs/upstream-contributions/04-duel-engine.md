# PR 4: Optional automated duels — native engine service, AI and multiplayer

Branch `contrib/duel-engine`, based on upstream `2d29e78`. 48 files, +10,428 / −6. No new Python dependency. The
engine build needs git, meson, ninja and a C++ compiler, only when it is installed.

## Decision needed first

`duel_service/` is **AGPL-3.0-or-later**. It hosts Project Ignis' engine (ocgcore, AGPL) and CardScripts (AGPL).
The application talks to it through a JSON protocol in a separate process and imports none of its code.
- This keeps the boundary visible, but it does not by itself remove AGPL obligations for a deployment that includes
  the duel feature.
- The project has to decide whether it accepts an AGPL component next to its MIT code. The alternative is a separate
  add-on repository that the MIT app talks to.
- See `docs/DuelEngine-Licensing.md`.
- BabelCDB (the card database the engine uses) has no stated licence; it is downloaded for local use only.

## What it does

- **`duel_service/`:**
  - engine host, protocol and worker;
  - a resource installer with a pinned engine, scripts and database, built on request in Settings → Duel Engine,
    with update and rollback.
- **`src/services/duel`** (MIT):
  - sessions and identity;
  - visibility, so each player sees only what the rules allow;
  - decks, formats, history and replay verification;
  - a rule-respecting AI opponent.
- **`/playtest` modes:** automated duel, solo practice, AI duel, multiplayer with invitation links, and duel
  history. The Deck Builder can open a deck in a duel.
- **Security:**
  - hidden information never leaves the server for the other player;
  - guest image access is scoped to a room token;
  - events are redacted by an allow-list;
  - `/duel/licenses` (no login) offers the corresponding source (AGPL §13).

## Tests

- Unit tests with the real engine: 3,315 passed, including hidden-information, protocol, session, resource and
  engine-card tests.
- Browser: duel 37/37 and multiplayer security 4/4 against this branch.

## Migration

None. Without installing the engine nothing changes.

## Known limitations

- The engine build is documented for Debian.
- The AI is rule-respecting but simple.
