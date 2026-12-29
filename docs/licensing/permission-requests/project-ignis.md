# Project Ignis (BabelCDB, LFLists)

| | |
| --- | --- |
| Recipient | Project Ignis staff: BabelCDB (card databases) and LFLists (ban lists) |
| Verified contact | Project Ignis Discord server. The BabelCDB and CardScripts READMEs (checked 27 Dec 2026) say: *"Please keep all bug reports and questions on Discord; do NOT open an issue or pull request."* |
| Discord invite | **Not verified.** <https://projectignis.github.io/> and its FAQ mention "our Discord server" but give no invite link. Please take the invite from the official site or the EDOPro launcher yourself, and do not use one from a third-party page. |
| Recommended channel | Project Ignis Discord (a general or support channel, or a direct message to a staff member). **Do not open a GitHub issue on BabelCDB or CardScripts.** |
| Organisation | <https://github.com/ProjectIgnis> (site <https://projectignis.github.io/>) |
| Status | Not submitted: needs the Project Ignis Discord, which Claude Code cannot use. Manual steps in [Request-log.md](../Request-log.md). No permission given. |

## Licences as found (27 Dec 2026)

| Repository | Licence |
| --- | --- |
| [BabelCDB](https://github.com/ProjectIgnis/BabelCDB) | none stated |
| [LFLists](https://github.com/ProjectIgnis/LFLists) | none stated |
| [CardScripts](https://github.com/ProjectIgnis/CardScripts) | AGPL-3.0 (`COPYING`) |
| [Distribution](https://github.com/ProjectIgnis/Distribution) | AGPL-3.0 |
| [edo9300/ygopro-core](https://github.com/edo9300/ygopro-core) | AGPL-3.0-or-later |

CardScripts, Distribution and the core are used under the AGPL, so no permission is asked for them. BabelCDB and
LFLists state no licence, so without permission there is none.

## What the software does with BabelCDB (checked against release/2026-12-complete, f22be9ee)

- **Downloading and caching on a self-hosted server:** only when the duel engine is installed, which is optional.
  - **Install** fetches the commits pinned in the release with `git`.
  - **Update**, by hand or automatically, fetches the **current HEAD of the default branch** of BabelCDB, CardScripts,
    Distribution and ygopro-core.
  - `cards.cdb`, `release-*.cdb` and `goat-entries.cdb` are copied into the server's `data/duel/bundles/<id>/cdb/`.
  - The previous bundle is kept for a rollback.
- **Automated updates:** supported, **off by default**. An administrator can choose every 7 or 30 days (Settings →
  Duel engine, `duel_auto_update_days`). Each update builds a new bundle and checks it with a test duel before it is
  used. `OPENYUGI_AUTO_UPDATES=off` stops these as well.
- **Processing:**
  - The duel engine, a separate AGPL process, reads the databases.
  - The server reads names, texts, types and stats read-only.
  - A separate AGPL helper extracts setcodes into local card facts for the deck advisor.
- **Display to authorized users:**
  - In duels, card names and texts come from the server's own card database first. BabelCDB's are shown where that
    has none: pre-release, unofficial and GOAT entries.
  - Declaring a card searches **BabelCDB's names**: at least three letters, a limited number of results.
  - The deck advisor shows archetype membership derived from the setcodes as the reason for a suggestion.
- **Multiplayer duels:** both players see the above, **including a guest without an account** who joined a duel room
  through its link (formats `tcg`, `ocg`, `casual`, `goat`).
- **REST and MCP:**
  - Accounts' duels and guests' rooms (`/api/v1/engine-duels/…`, `/api/v1/duel-public/rooms/{code}/…`) return the
    duel state with the names and texts of the cards in play, and the name search for declarations.
  - The MCP tool `deck_simulate` returns only results (win rates), no card data.
  - `/duel/licenses` is public and names the exact commits.
- **Private and public installations:** each owner decides whether their server is used only privately or is
  reachable from the internet; the software allows both. Duel rooms can be joined by anyone who has a room's link.
- **Whole-server backups:** the duel bundles (`data/duel/`) are left out of backups.
- **Redistribution of the complete dataset:** the project never redistributes the databases in the repository,
  releases or images, and does not intend to.
- **Distributing the integration:** the AGPL duel service and the installation code are public in the fork.

## LFLists (not used yet; asked in advance)

Planned for historical formats: the GOAT list, and current and older TCG/OCG lists. Each server would download the
`.lflist.conf` files of a pinned commit, cache them, parse them, and show which cards a list limits to the accounts
of that server, also through the REST API and in duels using that list. No redistribution, unless they allow shipping
a list with the app.

Code: [duel_service/resources.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/duel_service/resources.py),
[src/services/duel/settings.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/duel/settings.py),
[src/services/duel/board_view.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/duel/board_view.py),
[docs/DuelEngine-Licensing.md](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/docs/DuelEngine-Licensing.md).

## Permissions needed

1. BabelCDB: **download** a pinned commit to each self-hosted server when its owner installs the engine, and
   **cache** the databases there.
2. BabelCDB: **update** to the current HEAD, by hand or automatically every 7 or 30 days if the owner enables it.
3. BabelCDB: **process** them (engine, read-only lookups, setcode extraction).
4. BabelCDB: **display** names and texts to the accounts of that server and to the players of its duels, guests
   without an account included, also through its REST API.
5. Whether 1–4 also hold for a **publicly accessible** server.
6. Whether the answer is the same when the integration is **distributed** as part of an MIT-licensed application. The
   databases themselves would still never be redistributed by the project.
7. LFLists: the same for the `.lflist.conf` files, and whether **shipping** a list with the app is allowed, which
   would be redistribution.
8. **Attribution** they want, and under which licence they would like the databases and lists to be used. A licence
   file in the repositories would answer this for everyone.

## Features that become eligible for upstream

Only once the original project also accepts an AGPL component (request 6, `upstream-agpl-acceptance.md`):

- the duel engine: engine duels, rooms, replays, the computer opponent;
- the engine-backed parts of the deck advisor (card facts, opening hands measured by the engine), the generator
  (playouts) and the strategic optimisation;
- REST simulations and `deck_simulate`.

Without the engine, LFLists alone would make **historical ban lists** (GOAT and older lists) eligible for feature I.

## Rights they cannot grant

Card names, texts and artwork are © Konami. Text from other sources keeps those sources' terms. The AGPL conditions
of the core, CardScripts and Distribution apply regardless of this request, including §13 for network use.

## Message (Discord)

Narrowed on 29 Dec 2026 after reviewing the existing documentation (see [Request-log.md](../Request-log.md), section 3).

**First line:** Licence question about BabelCDB and LFLists (open-source app)

> Hi! I maintain a fork of OpenYuGi, an open-source, self-hosted Yu-Gi-Oh! collection tracker (MIT): https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> Asking here because the BabelCDB README says questions belong on Discord.
>
> The fork has an optional duel engine that builds edo9300's ygopro-core with your CardScripts and strings.conf under the AGPL, in a separate AGPL process, with the source linked to every user at /duel/licenses. When a server's owner installs it, it also downloads cards.cdb, release-*.cdb and goat-entries.cdb from BabelCDB, and the people using that server, including guests in duel rooms, see card names and texts from them. We'd also like to use LFLists for older formats (GOAT and past TCG/OCG lists). Nothing of either is shipped in our repo or releases.
>
> The Distribution README says to see the LICENSE/COPYING in each folder, but BabelCDB and LFLists don't have one, and I couldn't find anything else that says which terms apply. Are they meant to fall under the Distribution's AGPL, or is there something else we should follow (attribution, or "always download, never ship")?
>
> Thanks!
