# Historical formats

Roadmap phase D. An engine duel can be played "on a day in the past": format key `historical:<region>:<YYYY-MM-DD>`,
region `eu` or `na` (TCG) or `ocg`. The engine page offers it as "A day in the past (historical, experimental)".
The code is `src/services/duel/historical.py`; tests are in `tests/test_historical_formats.py`.

## What a day means

| Part | Source | Never assumed |
|---|---|---|
| Card pool | The edition index (Settings → Card history, the same as the Deck Generator's historical pool): a card is allowed if it was released in the region on or before the day. | A card whose release in the region is unknown is not allowed. |
| Ban list | The newest list of the region's family dated on or before the day, among the server's ban lists: the downloaded `TCG`/`OCG` ones and the owner's own historical ones, named `TCG-historical` or `OCG-historical` with the day they took effect (Settings → Ban lists; an own list may not take an official name). | An undated list says nothing about a day; without a list of that time the format is *incomplete*. |
| Rule | The Master Rule of the time, from the data: the first verified release in the region of a Synchro, Xyz, Pendulum and Link card ends MR1, MR2, MR3 and MR4; from 1 April 2020 MR5. Card types not yet in the game are not allowed. | — |
| Card behaviour | Today's: current card texts and errata. | Historical rulings, pre-errata texts and the order of old rulings are **not** reproduced. |

Measured from the edition index (December 2026): the first Synchro, Xyz, Pendulum and Link cards are dated 2008-03-12,
2011-03-19, 2014-03-21 and 2017-03-25 in the OCG and 2008-08-05, 2011-07-08, 2014-07-10 and 2017-07-20 in the European
TCG; the rule boundaries follow those days.

## Status, and what is not claimed

- **incomplete**: the ban list in force on that day or the edition index is missing; the format says which, and
  every deck check repeats it. It can still be played, as a card pool with today's rules of play.
- **experimental**: card pool, ban list and rule of the day are all there. Card behaviour is still today's, so it is
  never called *authentic*.
- The separate **GOAT** format keeps its own Project Ignis GOAT scripts and flags (see docs/DuelEngine.md); it is the
  only one with historical card behaviour, and it is marked experimental there.
- **Edison** is not a format of its own: its card pool, ban list and rule are a day in the past (North American TCG,
  a day after the March 2010 list) once that list is among the ban lists; the cards behave as they do today.

## Licences and data

- The historical ban lists are **not** shipped and not downloaded from a source without a licence. Project Ignis's
  `LFLists` repository (December 2026: current TCG and OCG lists and the GOAT list, no historical TCG lists) states no
  licence, like BabelCDB; it is not used for this. An owner adds a list of a past day as an own list named
  `TCG-historical` (or `OCG-historical`) with the day it took effect.
- The edition index is the one the app already builds for the Deck Generator (docs/DeckGenerator.md, "Historical card
  pool"); nothing new is fetched.
