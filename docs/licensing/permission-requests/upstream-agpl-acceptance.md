# Original project: accepting an optional AGPL component

| | |
| --- | --- |
| Recipient | DJ-Cat-N-Cheese, maintainer of the original OpenYuGi (MIT) |
| Verified contact | <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues> (issues are enabled, discussions are not; repository licence MIT, checked 27 Dec 2026) |
| Recommended channel | GitHub issue in the original project (a question before any pull request) |
| Status | Not sent. No acceptance given. Until there is one, nothing that integrates the duel engine is offered upstream. |

## Why this is needed

The duel engine is ygopro-core (edo9300, AGPL-3.0-or-later) with Project Ignis' CardScripts (AGPL-3.0). In the fork it
lives in `duel_service/`, a separate process under AGPL-3.0-or-later. The original project is MIT. OpenYuGi is a
self-hosted web application with several accounts, and the engine adds duels in which guests without an account can
take part through a room's link. The AGPL's network clause (§13) therefore matters for every server that enables the
engine, private or public. Only the maintainer can decide whether the project takes that on. This request asks no
third party for anything.

## What would change for the original project (checked against release/2026-12-complete, f22be9ee)

- **Downloading and building:** the engine, scripts, card databases and strings are fetched and built on the server,
  and only when its owner installs the optional engine. Install fetches the commits pinned in the release. **Update**
  fetches the current HEAD of each repository: by hand, or automatically every 7 or 30 days if the owner enables it
  (off by default). Each update is checked with a test duel, and the previous bundle stays for a rollback. Nothing
  AGPL would be committed except `duel_service/`, which is AGPL-licensed source of our own.
- **Who uses it over the network:** the accounts of the server and **guests without an account** who join a duel room
  by link. On a publicly reachable server, that can be anyone with the link. Every one of them is offered the exact
  source and commits at `/duel/licenses`, which needs no sign-in.
- **REST and MCP:** the engine is reachable through the REST API (`/api/v1/engine-duels/…`, `/api/v1/simulations`,
  `/api/v1/duel-public/…` for guests) and the MCP tool `deck_simulate`.
- **Licence:** the MIT licence of the existing code is unchanged, and `duel_service/` carries its own AGPL licence.
  `docs/DuelEngine-Licensing.md` explains the conservative reading: an installation with the engine may be one work
  under the AGPL as a whole. Anyone offering it over a network must then offer the complete corresponding source,
  including their own modifications.
- **Redistribution:** release archives would contain no engine, scripts or card databases. The card databases
  (BabelCDB) state no licence (request 3).
- **Frozen builds (PyInstaller):** the engine would stay a separate, optional installation, never inside the frozen
  build.

## Features that become eligible for upstream if accepted

Engine duels, rooms with guests, and replays; the computer opponent and the strategic AI; the engine-backed parts of
the deck advisor, the generator and the static optimisation; REST simulations and `deck_simulate`. BabelCDB still
needs Project Ignis' answer (request 3).

## What the maintainer cannot settle

The AGPL conditions themselves, Project Ignis' terms for BabelCDB, and Konami's rights in card data.

## Message (GitHub issue)

**Title:** Question before a PR: would you accept an optional duel engine that is AGPL-licensed?

> Hello,
>
> my fork (https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker) has an optional duel engine:
> edo9300's ygopro-core with Project Ignis' CardScripts, both AGPL-3.0. Before preparing any pull request for it, I
> would like to know whether you would accept an AGPL component in OpenYuGi at all, and on which terms.
>
> How it is built in the fork:
>
> - The engine runs only in a separate process, `duel_service/`, which is our own code licensed AGPL-3.0-or-later.
>   The web server never loads the engine; they talk over a small documented protocol.
> - Nothing is downloaded unless the server's owner installs the engine. Installing fetches and builds pinned
>   commits. Updates fetch the current upstream state, by hand or automatically every 7 or 30 days if the owner
>   enables it (off by default). Each update is checked with a test duel, and the previous version is kept.
> - Nothing from the engine is committed or included in release archives, and frozen builds would not contain it.
> - Because OpenYuGi is a self-hosted web app with several accounts, and duel rooms can be joined by guests through
>   a link, the AGPL's network clause applies. Every user, guests included, is offered the exact source at
>   `/duel/licenses` without signing in.
> - The engine is also reachable through the REST API and an MCP tool for simulations.
> - The MIT licence of the existing code stays as it is.
>
> The details, including the conservative reading that an installation with the engine may be one AGPL work as a
> whole, are here:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/docs/DuelEngine-Licensing.md
>
> The card databases (Project Ignis' BabelCDB) state no licence. I am asking Project Ignis separately, and would not
> submit anything that depends on them without their answer.
>
> If you would rather keep OpenYuGi free of AGPL components, that is completely fine. The engine then stays in my
> fork, and I will only offer engine-free parts. Thank you!
