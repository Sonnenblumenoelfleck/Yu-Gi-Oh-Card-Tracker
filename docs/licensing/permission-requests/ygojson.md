# YGOJSON (iconmaster5326)

| | |
| --- | --- |
| Recipient | iconmaster5326, author of YGOJSON |
| Verified contact | <https://github.com/iconmaster5326/YGOJSON/issues> (issues are enabled; repository licence MIT, checked 27 Dec 2026) |
| Recommended channel | GitHub issue |
| Status | **Resolved** (29 Dec 2026): the maintainer claims no licence on the generated data and would like attribution (https://github.com/iconmaster5326/YGOJSON/issues/12#issuecomment-8197119121). Konami's rights and those of the sources it is built from are not covered. Credited in Settings → About. See [Request-log.md](../Request-log.md). |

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
- **Private and public installations:** each owner decides whether their server is used only privately or is
  reachable from the internet; the software allows both. On a reachable server, anyone with an account has the access
  above.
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

## Submitted message

Submitted on 29 December 2026 as https://github.com/iconmaster5326/YGOJSON/issues/12, title: **Permission question: individual.zip in an open-source, self-hosted collection tracker (OpenYuGi)**. The exact text is in
[ygojson.issue.md](../submitted/ygojson.issue.md).
