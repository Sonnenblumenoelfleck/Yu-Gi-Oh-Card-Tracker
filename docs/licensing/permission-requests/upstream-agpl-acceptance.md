# Original project: accepting an optional AGPL component

| | |
| --- | --- |
| Recipient | DJ-Cat-N-Cheese, maintainer of the original OpenYuGi (MIT) |
| Verified contact | <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues> (issues are enabled, discussions are not; repository licence MIT, checked 27 Dec 2026) |
| Recommended channel | GitHub issue in the original project (a question before any pull request) |
| Status | **Submitted 29 Dec 2026** as https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues/760. No answer yet; no permission given. See [Request-log.md](../Request-log.md). |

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

## Submitted message

Submitted on 29 December 2026 as https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues/760, title: **Question before a PR: would you accept an optional duel engine that is AGPL-licensed?**. The exact text is in
[upstream-agpl.issue.md](../submitted/upstream-agpl.issue.md). It refers to #636, where the original project removed Ultralytics (AGPL), and says that the fork's AGPL reading is its own and has not been reviewed by a lawyer.
