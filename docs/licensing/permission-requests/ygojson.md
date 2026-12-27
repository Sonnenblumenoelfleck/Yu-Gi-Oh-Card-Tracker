# YGOJSON (iconmaster5326)

| | |
| --- | --- |
| Recipient | iconmaster5326, author of YGOJSON |
| Verified contact | <https://github.com/iconmaster5326/YGOJSON/issues> (issues are enabled; repository licence MIT, checked 27 Dec 2026) |
| Recommended channel | GitHub issue |
| Status | Not sent. No permission given. |

## What the software does (checked against release/2026-12-complete, f22be9ee)

- **Downloading and caching on a self-hosted server:** each server downloads
  `https://github.com/iconmaster5326/YGOJSON/releases/download/v1/individual.zip` (about 57 MB) itself, with the
  fork's User-Agent. **The request is not conditional:** each refresh downloads the whole archive. The archive is
  streamed once and reduced to release facts in `data/sources/history/ygojson_sets.json`. Per set, these are the names,
  product distribution and formats, and per locale the set-code prefix, release date, language and printed cards
  (password and number suffix). The archive itself is then deleted. Card texts are not kept.
- **Automated updates:** the first download happens **automatically**, when the deck tools build their indexes after
  the server starts (on by default; `OPENYUGI_ADVISOR_AUTOBUILD=0` turns that off). After that, the archive is
  downloaded again only when an administrator rebuilds the indexes (Settings → Deck tools, or
  `POST /api/v1/editions/index`). That always downloads it anew. There is no periodic schedule.
- **Processing:** the facts are combined with YGOPRODeck's set list into an edition index
  (`data/advisor/editions.json.gz`): which cards were released in which region on which day.
- **Display to authorized users:** accounts on that server see release dates and regional set codes. They also see
  card pools of a past day (which cards were legal then), and decks built and checked for historical formats.
- **Multiplayer duels:** historical formats exist only in single-player engine duels of an account. Duel rooms with
  guests offer `tcg`, `ocg`, `casual` and `goat`, so guests do not see this data.
- **REST and MCP:** with an API key: `GET /api/v1/editions` (editions with their release date in a region, by code,
  name or year), `GET /api/v1/editions/choices` and `POST /api/v1/editions/pool` (a pool in words and how many cards
  it allows). There are no MCP tools for editions.
- **Private and public installations:** most servers are private. On a publicly reachable server, anyone with an
  account has the access above.
- **Whole-server backups:** the extract (`data/sources/`) and the edition index are left out of backups and rebuilt.
- **Redistribution of the complete dataset:** the project does not redistribute the archive or the extract in the
  repository, releases or images, and does not intend to.
- **Distributing the integration:** the code is public in the fork, and would be offered to the original project (MIT).

Code: [history/sources.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/history/sources.py),
[history/editions.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/history/editions.py).

## Permissions needed

1. **Download** `individual.zip` from the releases to each self-hosted server: automatically once, and again whenever
   an administrator rebuilds the indexes. Also, **cache** a reduced extract there.
2. **Process** it into an edition index.
3. **Display** release dates, regional set codes and card pools derived from it to the authorized users of that
   server, also through its REST API.
4. Whether 1–3 also hold for a **publicly accessible** server.
5. Whether YGOJSON's MIT licence is meant to **cover the generated data** as well as the code, and which
   **attribution** is wanted.
6. Whether unconditional downloads of the release asset are acceptable. The fork could add a minimum interval, or
   check the release's ETag first.

Not asked: redistribution of the complete dataset by the project.

## Features that become eligible for upstream

- **I — historical card pools:** the card pool of a past day per region (Europe, North America, Japan), to build and
  check decks for historical formats.
- The parts of the deck generator that use historical formats (K), where they do not need the duel engine.

## Rights the author cannot grant

YGOJSON is built from Yugipedia (CC BY-SA), YGOPRODeck and YAML Yugi. Its answer covers its own work only. Card data
is © Konami. Where the release facts came from Yugipedia, CC BY-SA attribution and share-alike may still apply; where
they came from YAML Yugi, request 1 covers them.

## Message

**Title:** Permission question: using individual.zip in a self-hosted, MIT-licensed collection tracker

> Hello,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker under the MIT licence:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
>
> OpenYuGi is a self-hosted web application. Whoever installs it runs a server, which can have several accounts and
> is used in a browser. The fork uses YGOJSON's `individual.zip` to know which cards were released in which region on
> which day, so that decks can be built and checked for older formats. Before offering this to the original
> project, I would like to ask whether that is fine with you, and on which terms:
>
> - **Download and caching:** each server downloads the release asset itself, with a User-Agent naming the project.
>   This happens automatically once when it first builds its indexes, and again only when an administrator rebuilds
>   them. The archive is reduced to release facts and then deleted: per set and locale, the set-code prefix, release
>   date, language and printed cards (password and number suffix). Card texts are not kept.
> - **Display:** the people with an account on that server see release dates, regional set codes and card pools of a
>   past day. They can also read them through the server's REST API.
> - **Private and public servers:** most installations are private. An owner can make one publicly reachable.
> - **No redistribution by the project:** the dataset is not included in the repository, releases or images, and the
>   project does not run a server that offers it.
> - The integration code is public:
>   https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/history/sources.py
>
> My questions:
>
> 1. May an MIT-licensed, self-hosted application download, cache and process the data this way, and show what it
>    derives from it to the authorized users of each server, including through its API?
> 2. Does your answer differ for a server that is publicly accessible?
> 3. Is YGOJSON's MIT licence meant to cover the generated data as well? Which attribution would you like?
> 4. The download is currently not conditional. Would you prefer a minimum interval, or a check of the release's
>    ETag first?
>
> I understand that parts of the data come from Yugipedia (CC BY-SA), YGOPRODeck and YAML Yugi, and that card data
> belongs to Konami. I am only asking about your own work. If you would rather it were not used this way, I will
> keep it out of the original project.
>
> Thank you for YGOJSON.
