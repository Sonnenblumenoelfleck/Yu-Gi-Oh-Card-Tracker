# Project Ignis (BabelCDB, LFLists)

| | |
| --- | --- |
| Recipient | Project Ignis staff: BabelCDB (card databases) and LFLists (ban lists) |
| Verified contact | Project Ignis Discord server. The BabelCDB and CardScripts READMEs (checked 27 Dec 2026) say: *"Please keep all bug reports and questions on Discord; do NOT open an issue or pull request."* |
| Discord invite | **Not verified.** <https://projectignis.github.io/> and its FAQ mention "our Discord server" but give no invite link. Please take the invite from the official site or the EDOPro launcher yourself, and do not use one from a third-party page. |
| Recommended channel | Project Ignis Discord, a general or support channel, or a direct message to a staff member. **Do not open a GitHub issue on BabelCDB or CardScripts.** LFLists has no such notice and has issues enabled, but one Discord message for both is simpler. |
| Organisation | <https://github.com/ProjectIgnis> (site <https://projectignis.github.io/>) |
| Status | Not sent. No permission given. |

## Licences as found (27 Dec 2026)

| Repository | Licence |
| --- | --- |
| [BabelCDB](https://github.com/ProjectIgnis/BabelCDB) | none stated |
| [LFLists](https://github.com/ProjectIgnis/LFLists) | none stated |
| [CardScripts](https://github.com/ProjectIgnis/CardScripts) | AGPL-3.0 (`COPYING`) |
| [Distribution](https://github.com/ProjectIgnis/Distribution) | AGPL-3.0 |
| [edo9300/ygopro-core](https://github.com/edo9300/ygopro-core) | AGPL-3.0-or-later |

CardScripts, Distribution and the core are used under the AGPL; no permission is asked for them. BabelCDB and LFLists
state no licence, so without permission there is none.

## What the fork does

**BabelCDB** (used today):

- **Downloading:** only when the owner installs or updates the optional duel engine (`python -m duel_service.resources
  install`, or a button in Settings → Duel engine). A pinned commit of the repository is fetched with `git`.
- **Automated updates:** none. A newer pinned commit arrives only with an update of the fork, and only when the owner
  installs it.
- **Local caching:** `cards.cdb`, `release-*.cdb` and `goat-entries.cdb` are copied into the installation's
  `data/duel/bundles/<id>/cdb/`, which is never committed.
- **Processing:** the duel engine (a separate AGPL process) reads them. The app reads names, texts, types and stats
  read-only for the duel screens. A separate AGPL helper extracts setcodes into local "card facts" for the deck
  advisor.
- **Displaying:** card names and texts from the databases can be shown during duels.
- **Redistribution:** none. The databases are never in the repository or in a release.
  [`/duel/licenses`](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/docs/DuelEngine-Licensing.md)
  names the exact pinned commits.

**LFLists** (not used yet; asked in advance):

- It would be used for historical formats: the GOAT list, and current and older TCG/OCG lists. The plan is to
  download the `.lflist.conf` files of a pinned commit, cache them locally, parse them, and show which cards a list
  limits. No redistribution.

Code: [duel_service/resources.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/duel_service/resources.py),
[duel_service/card_facts.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/duel_service/card_facts.py),
[docs/DuelEngine-Licensing.md](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/docs/DuelEngine-Licensing.md).

## Permissions needed

1. BabelCDB: that an open-source application may **download** a pinned commit at the owner's request, **cache** the
   databases locally, **process** them (engine, read-only lookups, setcode extraction) and **display** names and texts
   in duels.
2. BabelCDB: whether **updating** to newer commits (by hand, with each release of the app) is fine.
3. BabelCDB: whether the answer is the same when the integration is **distributed** as part of an MIT-licensed
   application. The data itself would still never be redistributed.
4. LFLists: the same for the `.lflist.conf` files (download, cache, update, parse, display), and whether **shipping**
   a list with the app is allowed, which would be redistribution.
5. **Attribution** they want, and under which licence they would like the databases and lists to be used. A licence
   file in the repositories would answer this for everyone.

## Features that become eligible for upstream

Only once the original project also accepts an AGPL component (request 6, `upstream-agpl-acceptance.md`):

- the duel engine: engine duels, rooms, replays, the computer opponent;
- engine-backed parts of the deck advisor (card facts, opening hands measured by the engine), the generator
  (playouts) and the strategic optimisation;
- REST simulations and `deck_simulate`.

Without the engine, LFLists alone would make **historical ban lists** (GOAT and older lists) eligible for feature I.

## Rights they cannot grant

Card names, texts and artwork are © Konami. Text that comes from other sources keeps those sources' terms. The AGPL
conditions of the core, CardScripts and Distribution apply regardless of this request.

## Message (Discord)

**Title / first line:** Permission question: BabelCDB and LFLists in an open-source collection tracker

> Hello Project Ignis team,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker (MIT):
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
> As your READMEs ask, I am asking here rather than in a GitHub issue.
>
> The fork has an optional duel engine. It builds edo9300's ygopro-core and uses your CardScripts and `strings.conf`
> under the AGPL, in a separate AGPL-licensed process. Its exact source and pinned commits are shown to users at
> `/duel/licenses`. BabelCDB and LFLists state no licence, so I would like to ask you directly:
>
> **BabelCDB** (used today):
> - **Download:** only when the user installs or updates the duel engine. A pinned commit is fetched with git.
> - **Local caching:** `cards.cdb`, `release-*.cdb` and `goat-entries.cdb` are kept in the user's local data folder.
> - **Processing:** the engine reads them, the app reads names, texts and stats read-only for the duel screens, and a
>   helper extracts setcodes for a deck advisor.
> - **Display:** card names and texts can be shown during duels.
> - **No redistribution:** the databases are never committed to a repository, included in a release or served to
>   others.
>
> **LFLists** (planned): download pinned `.lflist.conf` files (GOAT and older TCG/OCG lists), cache them locally and
> show which cards a list limits, for historical formats.
>
> My questions:
>
> 1. May an open-source application download, cache, process and display BabelCDB this way, and update to newer
>    commits with its own releases?
> 2. May it do the same with LFLists? May a list be shipped with the app, or should it always be downloaded?
> 3. Does your answer change if the integration becomes part of the MIT-licensed original project (the data itself
>    still not redistributed)?
> 4. Which attribution would you like, and is there a licence you would like these files to be used under?
>
> The integration is described in detail here:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/docs/DuelEngine-Licensing.md
>
> I understand that card texts and artwork belong to Konami. If you would rather the databases or lists were not used
> this way, I will keep them out of the original project. Thank you for your work on EDOPro.
