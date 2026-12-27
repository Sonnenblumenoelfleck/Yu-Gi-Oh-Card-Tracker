# YGOJSON (iconmaster5326)

| | |
| --- | --- |
| Recipient | iconmaster5326, author of YGOJSON |
| Verified contact | <https://github.com/iconmaster5326/YGOJSON/issues> (issues are enabled; repository licence MIT, checked 27 Dec 2026) |
| Recommended channel | GitHub issue |
| Status | Not sent. No permission given. |

## What the fork does

- **Downloading:** `https://github.com/iconmaster5326/YGOJSON/releases/download/v1/individual.zip` (about 57 MB), from
  each installation's own machine, with a User-Agent naming the fork and conditional requests.
- **Automated updates:** only in the explicit refresh step of the historical edition index, at most once every 7 days
  (`max_age_days`). Generating a deck never makes a network request.
- **Local caching and processing:** the archive is streamed once and reduced to release facts. For each set it keeps
  the names, the product distribution and formats, and per locale the set-code prefix, release date, language and the
  printed cards (password and number suffix). Card texts are not kept. The archive is then deleted; the extract stays
  in the git-ignored `data/sources/history/`.
- **Displaying:** what the user sees is derived from it: which cards were available in a region on a given day, and
  release dates of sets.
- **Redistribution:** none.
- **Distributing the integration:** the code is public in the fork, and would be offered to the original project (MIT).

Code: [history/sources.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/history/sources.py).

## Permissions needed

1. That an MIT-licensed application may **download** `individual.zip` from the releases at run time, and **cache** a
   reduced extract locally.
2. That it may **update** automatically, at most once a week.
3. That it may **process** it into release facts and **display** what is derived from it.
4. Whether YGOJSON's MIT licence is meant to **cover the generated data** as well as the code, and which
   **attribution** is wanted.
5. Whether a download from the GitHub release at most once a week by each installation is acceptable, or whether a
   different source or interval is preferred.

Not asked: redistribution of the data.

## Features that become eligible for upstream

- **I — historical card pools:** the card pool of a past day per region (Europe, North America, Japan), used to build
  and check decks for historical formats.
- The parts of the deck generator that use historical formats (K), where they do not need the duel engine.

## Rights the author cannot grant

YGOJSON is built from Yugipedia (CC BY-SA), YGOPRODeck and YAML Yugi. Its answer covers its own work only. Card data
is © Konami. Where the release facts came from Yugipedia, CC BY-SA attribution and share-alike may still apply. Where
they came from YAML Yugi, request 1 covers them.

## Message

**Title:** Permission question: using individual.zip in an MIT-licensed collection tracker

> Hello,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker under the MIT licence:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
>
> The fork uses YGOJSON's `individual.zip` to know which cards were available in a region on a given day (historical
> card pools for older formats). Before I offer this to the original project, I would like to ask whether that is
> fine with you, and on which terms:
>
> - **Download:** each user's own installation downloads `releases/download/v1/individual.zip`, with a User-Agent
>   naming the project and conditional requests.
> - **Automated updates:** at most once a week, and only when the user refreshes the historical index.
> - **Local caching and processing:** the archive is streamed once and reduced to release facts. Per set and locale
>   that is the set-code prefix, the release date, the language and the printed cards (password and number suffix).
>   Card texts are not kept, and the archive is deleted afterwards.
> - **Display:** the user sees card pools and release dates derived from it.
> - **No redistribution:** the data is never committed to a repository, included in a release or served to others.
> - **The integration code** is public and MIT-licensed:
>   https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/history/sources.py
>
> My questions:
>
> 1. May an MIT-licensed application download, cache, update and process the data this way, and display what it
>    derives from it?
> 2. Is YGOJSON's MIT licence meant to cover the generated data as well? Which attribution would you like?
> 3. Is downloading the release asset at most weekly from each installation acceptable, or would you prefer another
>    way?
>
> I understand that parts of the data come from Yugipedia (CC BY-SA), YGOPRODeck and YAML Yugi, and that card data
> belongs to Konami. I am only asking about your own work. If you would rather it were not used this way, I will keep
> it out of the original project.
>
> Thank you for YGOJSON.
