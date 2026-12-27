# YAML Yugi (DawnbrandBots)

| | |
| --- | --- |
| Recipient | DawnbrandBots, maintainers of YAML Yugi |
| Verified contact | <https://github.com/DawnbrandBots/yaml-yugi/issues> (issues are enabled; repository licence AGPL-3.0, checked 27 Dec 2026) |
| Alternative | DawnbrandBots Discord, linked on <https://github.com/DawnbrandBots>: <https://discord.gg/c3BPj2xESR> (the organisation's server, not specific to YAML Yugi) |
| Recommended channel | GitHub issue (public and on record) |
| Status | Not sent. No permission given. |

## What the fork does

- **Downloading:** `https://dawnbrandbots.github.io/yaml-yugi/cards.json` (about 110 MB), from each installation's
  own machine, with a User-Agent naming the fork and conditional requests.
- **Automated updates:** at most once a day by default (`auto_update_yaml_yugi_hours`, 24); the owner can switch them
  off.
- **Local caching and processing:** the file is reduced to the fields needed: ids (Konami id, password, Yugipedia
  page id), names, card and pendulum texts in the supported languages, card properties (type, attribute, level/rank,
  ATK/DEF, link arrows, scale, archetypes) and the printings per region. These are merged into the installation's
  local card databases. The copy stays in the git-ignored `data/` folder.
- **Displaying:** card names and texts in the user's language.
- **Redistribution:** none. Neither the file nor the extract is in the repository, releases or backups for others.
- **Distributing the integration:** the code that downloads and merges the data is public in the fork, and would be
  offered to the original project (MIT).

Code: [yaml_yugi.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/multisource/yaml_yugi.py),
[localized_merge.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/multisource/localized_merge.py).

## Permissions needed

1. That an MIT-licensed application may **download** `cards.json` at run time and **cache** a reduced copy locally.
2. That it may **update** it automatically, at most once a day.
3. That it may **process** it (reduce and merge it into local databases) and **display** names and texts to the user
   of that installation.
4. Clarification: does the repository's **AGPL-3.0 apply to the generated data** in `cards.json`? If it does, would
   the conditions above make the MIT application a covered work?
5. Which **attribution** they want, and where (about page, settings, docs).

Not asked: redistribution of the data.

## Features that become eligible for upstream

- **A — card names and texts in more languages** (the localized card databases).
- In part, **I — historical card pools**, where YGOJSON's data comes from YAML Yugi (see `ygojson.md`).

## Rights they cannot grant

Card names and texts are © Studio Dice/SHUEISHA, TV TOKYO, KONAMI (as their repository says). Text drawn from
Yugipedia is CC BY-SA. Their answer can only cover their own work: the compilation, the structure and their code.

## Message

**Title:** Permission question: downloading cards.json in an MIT-licensed collection tracker

> Hello,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker under the MIT licence:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
>
> The fork uses `cards.json` from YAML Yugi to show card names and texts in more languages. Before offering this to
> the original project, I would like to ask whether you permit it, and on which terms. Here is exactly what it does:
>
> - **Download:** each user's own installation downloads `https://dawnbrandbots.github.io/yaml-yugi/cards.json`, with a
>   User-Agent naming the project and conditional requests (ETag / Last-Modified).
> - **Automated updates:** at most once a day by default, and the user can switch them off.
> - **Local caching and processing:** the file is reduced to ids, names and texts in the supported languages, card
>   properties and printings per region, then merged into the user's local card database. Nothing leaves that machine.
> - **Display:** the user sees the names, texts and printings in their language.
> - **No redistribution:** the data is never committed to a repository, included in a release or served to others.
> - **The integration code** is public and MIT-licensed:
>   https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/multisource/yaml_yugi.py
>
> My questions:
>
> 1. May an MIT-licensed application download, cache, update, process and display the data in this way?
> 2. Does the repository's AGPL-3.0 apply to the generated data in `cards.json`? If so, does that use make the
>    application a covered work in your view?
> 3. Which attribution would you like, and where?
>
> I understand that card texts belong to Konami and the other rights holders, and that you cannot license those. I am
> only asking about your own work. If you would rather this data were not used this way, I will keep it out of the
> original project.
>
> Thank you for YAML Yugi.
