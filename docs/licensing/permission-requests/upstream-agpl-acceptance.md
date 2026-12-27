# Original project: accepting an optional AGPL component

| | |
| --- | --- |
| Recipient | DJ-Cat-N-Cheese, maintainer of the original OpenYuGi (MIT) |
| Verified contact | <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues> (issues are enabled, discussions are not; repository licence MIT, checked 27 Dec 2026) |
| Recommended channel | GitHub issue in the original project (a question before any pull request) |
| Status | Not sent. No acceptance given. Until there is one, nothing that integrates the duel engine is offered upstream. |

## Why this is needed

The duel engine is ygopro-core (edo9300, AGPL-3.0-or-later) with Project Ignis' CardScripts (AGPL-3.0). In the fork
it lives in `duel_service/`, a separate process under AGPL-3.0-or-later. The engine is downloaded and built when the
owner installs it, and its source is offered to every network user at `/duel/licenses`. The original project is MIT.
Adding an AGPL component, even an optional one in a separate process, changes what people who distribute or host the
application must do. Only the maintainer can accept that. This request asks no third party for anything.

## What would change for the original project (to be stated plainly)

- **Downloading and building:** the engine and scripts are fetched (pinned commits) and built on the user's machine,
  only when the owner installs the optional engine. Nothing AGPL would be committed, except `duel_service/`, which is
  AGPL-licensed source of our own.
- **Licence:** the MIT licence of the existing code is unchanged, and `duel_service/` carries its own AGPL licence.
  `docs/DuelEngine-Licensing.md` explains the conservative reading: an installation with the engine may be one work
  under the AGPL as a whole. Anyone offering it over a network must then offer the complete corresponding source.
- **Redistribution:** release archives would contain no engine, scripts or card databases. BabelCDB has no licence
  (request 3).
- **Frozen builds (PyInstaller):** the engine would stay an optional separate installation, never inside the frozen
  build.

## Features that become eligible for upstream if accepted

Engine duels, rooms and replays; the computer opponent and the strategic AI; engine-backed parts of the deck advisor,
the generator and the static optimisation; REST simulations and `deck_simulate`. BabelCDB still needs Project
Ignis' answer (request 3).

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
> - The engine runs only in a separate process, `duel_service/`. That folder is our own code, licensed
>   AGPL-3.0-or-later. The web server never loads the engine. They talk over a small documented protocol.
> - Engine and scripts are downloaded at pinned commits and built only when the owner installs the engine. Nothing
>   from them is committed or included in release archives, and frozen builds would not contain it.
> - Every user of a server with the engine is offered the exact source at `/duel/licenses`.
> - The MIT licence of the existing code stays as it is.
>
> The details, including the conservative reading that an installation with the engine may be one AGPL work as a
> whole, are here:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/docs/DuelEngine-Licensing.md
>
> The card databases (Project Ignis' BabelCDB) state no licence. I am asking Project Ignis separately, and would not
> submit anything that depends on them without their answer.
>
> If you would rather keep OpenYuGi free of AGPL components, that is completely fine. The engine then stays in my
> fork, and I will only offer engine-free parts. Thank you!
