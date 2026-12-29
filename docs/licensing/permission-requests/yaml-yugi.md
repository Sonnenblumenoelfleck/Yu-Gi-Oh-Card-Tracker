# YAML Yugi (DawnbrandBots)

| | |
| --- | --- |
| Recipient | DawnbrandBots, maintainers of YAML Yugi |
| Verified contact | <https://github.com/DawnbrandBots/yaml-yugi/issues> (issues are enabled; repository licence AGPL-3.0, checked 27 Dec 2026) |
| Alternative | DawnbrandBots Discord, linked on <https://github.com/DawnbrandBots>: <https://discord.gg/c3BPj2xESR> (the organisation's server, not specific to YAML Yugi) |
| Recommended channel | GitHub issue (public and on record) |
| Status | **Resolved** on 29 Dec 2026 within the scope of the maintainer's clarification: the generated data may be used by all downstream clients; attribution appreciated, without implying endorsement or support. Card-text rights (Konami and others) are not covered. Details and verbatim quotes: [Request-log.md](../Request-log.md), section 1. |

## What the software does (checked against release/2026-12-complete, f22be9ee)

- **Downloading and caching on a self-hosted server:** each server downloads
  `https://dawnbrandbots.github.io/yaml-yugi/cards.json` (about 110 MB) itself. Requests are conditional
  (ETag / Last-Modified) and carry the fork's User-Agent. The raw file and a reduced copy stay in the server's
  `data/sources/`. The reduced copy holds ids (Konami id, password, Yugipedia page id); names, card and pendulum texts
  in the supported languages; card properties (type, attribute, level/rank, ATK/DEF, link arrows, scale, archetypes);
  and the printings per region.
- **Automated updates:** **on by default**, every 24 hours (`auto_update_yaml_yugi_hours`), also when only English is
  used, because the regional printings come from it. The owner can switch updates off (`auto_update_enabled` in
  `config.json`, or `OPENYUGI_AUTO_UPDATES=off` for every automatic request).
- **Processing:** the extract is merged into the server's card databases, one per language (`data/db/`).
- **Display to authorized users:** everyone with an account on that server sees names, texts and printings in their
  language on card pages, searches, collections and decks.
- **Multiplayer duels:** the duel screens take card names and texts from the server's card database first, in the
  server's language, and so from YAML Yugi where it supplied them. The engine's own database (request 3) is used only
  where that has nothing. Both players see them, **including a guest without an account** who joined through a
  room's link.
- **REST and MCP:** with an API key, an account can read single cards and searches. One route,
  `GET /api/v1/app/catalog/{version}/texts?language=…`, returns the texts of the whole catalog in one language,
  because the browser app loads them that way. An account on that server can therefore obtain the merged texts of a
  language in one request. The MCP tools read single cards and searches.
- **Private and public installations:** each owner decides whether their server is used only privately or is
  reachable from the internet; the software allows both, including open registration. On a reachable server with open
  registration, anyone who registers has the access above.
- **Whole-server backups:** an administrator's backup of the server contains the merged card databases (`data/db/`),
  and with them the texts from YAML Yugi. It does not contain the raw file (`data/sources/`). Backups stay with the
  owner.
- **Redistribution of the complete dataset:** the project does not redistribute `cards.json` or an extract in the
  repository, releases or images, and does not intend to.
- **Distributing the integration:** the code is public in the fork, and would be offered to the original project (MIT).

Code: [yaml_yugi.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/multisource/yaml_yugi.py),
[localized_merge.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/multisource/localized_merge.py),
[data_update_manager.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/data_update_manager.py).

## Permissions needed

1. **Download and cache** `cards.json` on each self-hosted server, and **update** it automatically once a day by
   default.
2. **Process** it into the server's local card databases.
3. **Display** names, texts and printings to the authorized users of that server, also through its REST API and MCP.
   That includes the route that returns all texts of one language to a signed-in account, and the cards in play shown
   to both players of a multiplayer duel, a guest without an account included.
4. Whether 1–3 also hold for a **publicly accessible** server, for example with open registration.
5. Whether a **whole-server backup** that contains the merged databases is fine. It is the owner's own copy and is not
   published.
6. Clarification: does the repository's **AGPL-3.0 cover the generated data** in `cards.json`? If so, does this use
   make the application, or a server running it, a covered work?
7. Which **attribution** they want, and where.

Not asked: redistribution of the complete dataset by the project.

## Features that become eligible for upstream

- **A — card names and texts in more languages** (the localized card databases).
- In part **I — historical card pools**, where YGOJSON's data comes from YAML Yugi (see `ygojson.md`).

## Rights they cannot grant

Card names and texts are © Studio Dice/SHUEISHA, TV TOKYO, KONAMI, as their repository says. Text drawn from
Yugipedia is CC BY-SA. Their answer covers only their own work: the compilation, the structure, translations of their
own, and their code.

## Submitted message

Submitted on 29 December 2026 as https://github.com/DawnbrandBots/yaml-yugi/issues/450, title: **Does the #436 answer cover an open-source, self-hosted collection tracker (OpenYuGi)?**. The exact text is in
[yaml-yugi.issue.md](../submitted/yaml-yugi.issue.md). It refers to the maintainer's public answer in #436 (4 Dec 2026, to another project). That answer is **not** taken as permission for this fork; the issue asks for confirmation.
