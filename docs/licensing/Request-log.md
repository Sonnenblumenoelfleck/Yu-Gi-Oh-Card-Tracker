# Licensing and permission requests: log

The owner of the fork authorised the submission of the prepared requests on 29 December 2026. This log records what
was sent, where, and what came back. **Silence is not permission.** A feature becomes eligible for upstream only when
a written answer allows its use; the answer and the conditions it sets are then recorded here and in
[Upstream-contributions.md](Upstream-contributions.md).

How to check for answers (every development session):

```bash
for x in "DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker 760" "DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker 761"; do
  set -- $x; gh issue view $2 --repo $1 --json state,comments -q '"\(.state) \(.comments|length) comments"'
done
```

## Overview

*Status as of 29 Dec 2026, 19:40 UTC.*

| # | Recipient | Submitted | Reference | Status |
| --- | --- | --- | --- | --- |
| 1 | DawnbrandBots (YAML Yugi) | 29 Dec 2026, 16:41 UTC | <https://github.com/DawnbrandBots/yaml-yugi/issues/450> | **answered and closed** (29 Dec 2026): resolved within the scope of the maintainer's clarification |
| 2 | iconmaster5326 (YGOJSON) | 29 Dec 2026, 16:41 UTC | <https://github.com/iconmaster5326/YGOJSON/issues/12> | **answered and closed** by the maintainer (29 Dec 2026, 19:22 UTC): resolved within the scope of the maintainer's answer |
| 3 | Project Ignis (BabelCDB, LFLists) | **not submitted** | Discord, manual (see below) | waiting for the owner to send it |
| 4 | TCGTracking LLC | **not submitted** | contact form, manual (see below) | waiting for the owner to send it |
| 5 | CardTrader | **not to be sent yet** | only after TCGTracking's answer, or if it does not answer | waiting for request 4 |
| 6 | DJ-Cat-N-Cheese (original project) | 29 Dec 2026, 16:41 UTC | <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues/760> | open, no answer yet |

## 1. YAML Yugi: resolved

| | |
| --- | --- |
| Recipient | DawnbrandBots (maintainer kevinlul), <https://github.com/DawnbrandBots/yaml-yugi> |
| Submitted | 29 December 2026, 16:41:45 UTC, as `Sonnenblumenoelfleck` |
| Reference | <https://github.com/DawnbrandBots/yaml-yugi/issues/450> |
| Title | Does the #436 answer cover an open-source, self-hosted collection tracker (OpenYuGi)? |
| Exact message | [submitted/yaml-yugi.issue.md](submitted/yaml-yugi.issue.md) (identical to the posted text, checked after posting) |
| Status | **Resolved** within the scope of the maintainer's clarification; issue closed by us on 29 Dec 2026, 17:03:37 UTC |
| Affected features | A (card names, texts and regional printings in more languages); in part I (via YGOJSON) |
| Required attribution | Appreciated, with a link; it must not imply endorsement of, or support for, OpenYuGi. Implemented: see "Implementation" below. |

**Maintainer's response** (kevinlul, 29 Dec 2026, 16:56:01 UTC,
<https://github.com/DawnbrandBots/yaml-yugi/issues/450#issuecomment-8193034897>), verbatim:

> Yes, the answer provided in #436 is simply a restatement of what's been in the README for years and applies to all
> downstream clients. I don't see how your second question matters as you already said you're not using any AGPL code
> in your project. Attribution is appreciated (e.g. https://www.ygoprog.com) but should not imply endorsement or support
> being provided for your application.

**Our reply** (29 Dec 2026, 17:03:36 UTC,
<https://github.com/DawnbrandBots/yaml-yugi/issues/450#issuecomment-8193251195>), verbatim:

> Thanks for clearing that up! Sorry for the noise, the README and your answer in #436 already covered it and I should
> have just taken them at their word. We'll credit YAML Yugi with a link to the repo, worded so it doesn't suggest any
> endorsement or support from your side. Closing this.

**Existing documentation that already answered it** (we should have found and relied on it first):

- README of <https://github.com/DawnbrandBots/yaml-yugi> (checked 29 Dec 2026): "Most card text is © Studio
  Dice/SHUEISHA, TV TOKYO, KONAMI. They can be found under `/data` and aggregations are published to GitHub Pages. The
  remaining files — the actual source code of this stage of the pipeline — are available under the GNU Affero General
  Public License 3.0 or later."
- Maintainer's answer to another project in #436 (4 Dec 2026,
  <https://github.com/DawnbrandBots/yaml-yugi/issues/436#issuecomment-7398014647>): the data under `/data` and on GitHub
  Pages is aggregated data, not part of the pipeline's source code; it may be used as one wishes, which is preferable
  to hammering the wiki; accuracy is not guaranteed; they cannot speak for the copyright holders of card text; request
  quotas are GitHub's.

**What this resolves, and what it does not**

| Layer | Position |
| --- | --- |
| YAML Yugi's source code (pipeline) | AGPL-3.0-or-later. **Not used**: OpenYuGi has its own parser (`src/services/multisource/yaml_yugi.py`), checked on 29 Dec 2026 against the pipeline's Python files; no code was copied. The AGPL therefore does not reach OpenYuGi through this integration. |
| Generated and aggregated data (`cards.json` on GitHub Pages) | Not part of the AGPL-licensed code (README). The maintainer allows downstream clients to use it as they wish (#436, confirmed for all downstream clients in #450). |
| Factual card and printing information | Covered by that answer as far as YAML Yugi is concerned. |
| Card texts | © Studio Dice/SHUEISHA, TV TOKYO, KONAMI. **Not resolved by the maintainer**, who cannot speak for them. OpenYuGi's position is the same as for the card texts it already shows from YGOPRODeck: shown for identification, credited to Konami. |
| Konami's rights in names, texts and artwork | Unchanged. No artwork comes from YAML Yugi. |
| Text drawn from Yugipedia | CC BY-SA, as before. |
| Accuracy | Not guaranteed by YAML Yugi; OpenYuGi's validation and shrink guards stay. |
| Request volume | GitHub's limits apply; OpenYuGi downloads at most once a day with conditional requests. |

**Implementation of the conditions:** attribution in Settings → About (data sources), in `docs/` and in the upstream
contribution, worded as a credit only. Settings → About, row "Cards in other languages": "Names, texts and printings
from YAML Yugi, an independent project that does not endorse or support OpenYuGi", linked to
<https://github.com/DawnbrandBots/yaml-yugi> (fork commit 93d96828, release/2026-12-29, fork PR #11; the browser test
checks text and link). The upstream contribution carries the same row once A is submitted.

## 2. YGOJSON: resolved

| | |
| --- | --- |
| Recipient | iconmaster5326, <https://github.com/iconmaster5326/YGOJSON> |
| Submitted | 29 December 2026, 16:41:46 UTC, as `Sonnenblumenoelfleck` |
| Reference | <https://github.com/iconmaster5326/YGOJSON/issues/12> |
| Title | Permission question: individual.zip in an open-source, self-hosted collection tracker (OpenYuGi) |
| Exact message | [submitted/ygojson.issue.md](submitted/ygojson.issue.md) (identical to the posted text) |
| Status | **Resolved** within the scope of the maintainer's answer; issue closed by the maintainer on 29 Dec 2026, 19:22:24 UTC |
| Affected features | I (historical card pools); historical formats in K without the engine |
| Required attribution | "Attribution would be nice." Implemented, see below. |
| Remaining requirements | Not covered by the answer: Konami's rights (named by the maintainer); Yugipedia (CC BY-SA), YGOPRODeck and YAML Yugi (request 1, resolved) for the parts drawn from them. OpenYuGi keeps only release facts (product, region, set-code prefix, date, printed card). |

**Follow-up we posted** (29 Dec 2026, <https://github.com/iconmaster5326/YGOJSON/issues/12#issuecomment-8193296740>),
verbatim:

> Quick follow-up: I just noticed the README already says how to fetch individual.zip in an automated way, so my fourth
> question is answered, sorry for missing that. What I couldn't find is which terms apply to the generated data itself:
> is it meant to be covered by the MIT licence along with the code? And if you'd like attribution, I'm happy to add it.

**Existing documentation** (checked 29 Dec 2026): the README lists the data sources (YGOPRODECK, Yaml Yugi, Yugipedia)
and invites automated use: "To get the ZIP files in an automated fashion, fetch the following URLs: … individual.zip".
`LICENSE` is MIT and speaks of "this software and associated documentation files"; it does not mention the generated
data. No issue, open or closed, answered the data question before ours (#11, a commercial question from another project,
had no answer either).

**Maintainer's response** (iconmaster5326, 29 Dec 2026, 19:22:24 UTC,
<https://github.com/iconmaster5326/YGOJSON/issues/12#issuecomment-8197119121>), verbatim; the maintainer closed the issue as
as completed:

> Attribution would be nice. I don't believe the data produced is applicable to any license (other than Konami's
> intellectual property rights), so go nuts with it. You'll likely never get in trouble whatever you do, so don't worry
> about it. Thanks!

**Our reply** (29 Dec 2026, <https://github.com/iconmaster5326/YGOJSON/issues/12#issuecomment-8197371292>), verbatim:

> Thanks, that settles it. I'll add a credit with a link to the repo.

**What this resolves, and what it does not**

| Layer | Position |
| --- | --- |
| YGOJSON's code | MIT. Not used: OpenYuGi has its own reader (`src/services/history/sources.py`). |
| Generated data (`individual.zip`) | The maintainer claims no licence on it and allows its use; automated downloads are intended (README). |
| Konami's rights | Named by the maintainer as not affected. OpenYuGi keeps only release facts, no card texts or artwork from YGOJSON. |
| Data drawn from Yugipedia, YGOPRODeck, YAML Yugi | Their own terms (Yugipedia CC BY-SA; YGOPRODeck as already used; YAML Yugi resolved in request 1). The maintainer's answer does not speak for them. |
| Accuracy and volume | No guarantees given; OpenYuGi downloads on the advisor index sync and on an admin rebuild only. |

This is the maintainer's statement, not a legal conclusion about every layer.

**Implementation of the conditions:** Settings → About, row "Release dates": "Release dates and printings per region
from YGOJSON, an independent project built from YGOPRODeck, YAML Yugi and Yugipedia", linked to
<https://github.com/iconmaster5326/YGOJSON>; README and docs say the same (fork commit 8229f424, release/2026-12-29,
fork PR #11; the browser test checks text and link). Feature I becomes eligible for upstream with this credit.

## 3. Project Ignis (BabelCDB, LFLists): manual steps

Not submitted, because their READMEs ask for Discord and Claude Code has no access to Discord. Do not open a GitHub
issue on BabelCDB or CardScripts.

1. Get the invite to the Project Ignis Discord from an official place: <https://projectignis.github.io/> or the EDOPro
   launcher. Do not use an invite from a third-party page.
2. Sign in to Discord yourself and join the server. Accept any rules screen there yourself.
3. Post the message from [permission-requests/project-ignis.md](permission-requests/project-ignis.md) (section
   "Message (Discord)"; leave out the leading `> `) in a general or support channel, or ask a staff member where it
   belongs.
4. Record here: the channel, the date and time, a message link (right click → Copy Message Link) and any answer.

| | |
| --- | --- |
| Affected features | the duel engine and everything that needs it (also needs request 6); with LFLists, historical ban lists for I |
| Remaining requirements | Konami's rights; AGPL conditions of ygopro-core, CardScripts and Distribution (§13 included), whatever BabelCDB's answer is |

**Existing documentation reviewed before recommending the Discord message** (29 Dec 2026):

- BabelCDB README: questions belong on Discord, no issues; no licence statement; no `LICENSE`/`COPYING` file.
- LFLists: no README, no licence file.
- Distribution README: "All assets for the game, except card images. See LICENSE and COPYING in each folder for proper
  credits, copyright, and rules for redistribution." Distribution has only a root `LICENSE` (AGPL-3.0, no exceptions or
  notes about data). BabelCDB is included there as the submodule `expansions` and has no licence file of its own; the
  `lflists` folder only holds `.gitkeep`.
- Project Ignis website and FAQ: no licence or data terms; the FAQ points to Discord.
- No open or closed GitHub issue in BabelCDB, LFLists, Distribution or CardScripts asks about licensing.

**Unresolved, precisely:** which terms apply to the BabelCDB databases and the LFLists files: the Distribution's
AGPL-3.0 (the folder rule points to licence files that do not exist for them), or something else. The Discord
message was narrowed to this question.

## 4. TCGTracking: manual steps

Not submitted, because the request goes through a web form and Claude Code has no browser access in this environment.

1. Open <https://tcgtracking.com/contact.php> in your browser.
2. Choose **"Developer Request"**.
3. Fill in your name and email address yourself. Do not let anyone else do this for you, and solve any CAPTCHA
   yourself.
4. Subject and message: section "Message (contact form, "Developer Request")" of
   [permission-requests/tcgtracking.md](permission-requests/tcgtracking.md) (leave out the leading `> `). If the form
   limits the length, shorten the list, but keep the questions.
5. Send it, and record here: the date and time, any confirmation shown or emailed, and the answer.

| | |
| --- | --- |
| Affected features | B (cross-reference evidence), C (conflict column in the price review) |
| Remaining requirements | TCGplayer's and CardTrader's rights in the mappings (see request 5); Konami's rights |

**Existing documentation reviewed** (29 Dec 2026):

- API page <https://openapi.tcgtracking.com/?tab=docs>: "Free, open access - no API key needed"; CORS for browser
  JavaScript; caching guidance ("Cache static product data locally (7+ days)"); per-endpoint cache times; footer "Data
  from TCGPlayer, Manapool (Magic), & CardTrader"; "CardTrader: ~87-95% match rate across games. Includes Cardmarket
  IDs, …". No rate limit, attribution, reuse or redistribution statement.
- Terms <https://tcgtracking.com/terms.php> (15 Dec 2026): no mention of the API; section 5: content "may not be copied,
  modified, or redistributed without prior written permission".
- Disclaimer <https://tcgtracking.com/disclaimer.php>: about mail tracking and integrations; nothing on the API.

**Resolved by the documentation:** fetching the Open TCG API from third-party software, without a key, and caching
static data for 7+ days is what the operator describes and recommends; OpenYuGi's weekly, ETag-based fetching stays
within that. **Unresolved, precisely:** whether showing the CardTrader-derived Cardmarket links to an app's users
(the reason for a match, conflicts in a price review) is allowed, given section 5, and whether TCGTracking may permit
it for CardTrader's data. The contact-form message was narrowed to these two questions.

## 5. CardTrader

Not to be contacted yet. Send [permission-requests/cardtrader.md](permission-requests/cardtrader.md) only if TCGTracking
answers that the CardTrader links are not theirs to permit, or if it has not answered after a reasonable time. Its
contact page could not be checked automatically (HTTP 403), so find it in a browser first.

## 6. Original project (AGPL component)

| | |
| --- | --- |
| Recipient | DJ-Cat-N-Cheese, <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker> |
| Submitted | 29 December 2026, 16:41:47 UTC, as `Sonnenblumenoelfleck` |
| Reference | <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues/760> |
| Title | Question before a PR: would you accept an optional duel engine that is AGPL-licensed? |
| Exact message | [submitted/upstream-agpl.issue.md](submitted/upstream-agpl.issue.md) (identical to the posted text) |
| Response | none yet |
| Affected features | engine duels, rooms with guests, replays, computer opponent and strategic AI; engine-backed parts of the advisor, generator and static optimisation; REST simulations and `deck_simulate` |
| Remaining requirements | Project Ignis' answer on BabelCDB (request 3); the AGPL's conditions as they apply; Konami's rights. The fork's AGPL reading is its own and has not been reviewed by a lawyer. |

Context: in #636 (closed 22 December 2026) the original project removed Ultralytics, which is AGPL (commit
2c23d4ca). A "no" is a likely answer, and it is fine: the engine then stays in the fork.

## Answers and conditions

| Request | Answer | Conditions | Implemented |
| --- | --- | --- | --- |
| 1 YAML Yugi | data usable by all downstream clients (#450, 29 Dec 2026) | attribution appreciated, no implied endorsement or support | About, README, docs (93d96828) |
| 2 YGOJSON | no licence claimed on the generated data (#12, 29 Dec 2026) | attribution "would be nice"; Konami's rights remain | About, README, docs (8229f424) |

For a new answer, add who answered, when, a link, a verbatim quote of what was allowed or refused, the conditions
(attribution text and place, intervals, limits), and the change that implements them.
