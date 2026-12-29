# Licensing and permission requests: log

The owner of the fork authorised the submission of the prepared requests on 29 December 2026. This log records what
was sent, where, and what came back. **Silence is not permission.** A feature becomes eligible for upstream only when
a written answer allows its use; the answer and the conditions it sets are then recorded here and in
[Upstream-contributions.md](Upstream-contributions.md).

How to check for answers (every development session):

```bash
for x in "DawnbrandBots/yaml-yugi 450" "iconmaster5326/YGOJSON 12" "DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker 760"; do
  set -- $x; gh issue view $2 --repo $1 --json state,comments -q '"\(.state) \(.comments|length) comments"'
done
```

## Overview

| # | Recipient | Submitted | Reference | Status (29 Dec 2026) |
| --- | --- | --- | --- | --- |
| 1 | DawnbrandBots (YAML Yugi) | 29 Dec 2026, 16:41 UTC | <https://github.com/DawnbrandBots/yaml-yugi/issues/450> | open, no answer yet |
| 2 | iconmaster5326 (YGOJSON) | 29 Dec 2026, 16:41 UTC | <https://github.com/iconmaster5326/YGOJSON/issues/12> | open, no answer yet |
| 3 | Project Ignis (BabelCDB, LFLists) | **not submitted** | Discord, manual (see below) | waiting for the owner to send it |
| 4 | TCGTracking LLC | **not submitted** | contact form, manual (see below) | waiting for the owner to send it |
| 5 | CardTrader | **not to be sent yet** | only after TCGTracking's answer, or if it does not answer | waiting for request 4 |
| 6 | DJ-Cat-N-Cheese (original project) | 29 Dec 2026, 16:41 UTC | <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues/760> | open, no answer yet |

## 1. YAML Yugi

| | |
| --- | --- |
| Recipient | DawnbrandBots (maintainer kevinlul and others), <https://github.com/DawnbrandBots/yaml-yugi> |
| Submitted | 29 December 2026, 16:41:45 UTC, as `Sonnenblumenoelfleck` |
| Reference | <https://github.com/DawnbrandBots/yaml-yugi/issues/450> |
| Title | Does the #436 answer cover an open-source, self-hosted collection tracker (OpenYuGi)? |
| Exact message | [submitted/yaml-yugi.issue.md](submitted/yaml-yugi.issue.md) (identical to the posted text, checked after posting) |
| Response | none yet |
| Affected features | A (card names and texts in more languages); in part I (via YGOJSON) |
| Remaining requirements | Konami/Studio Dice/SHUEISHA/TV TOKYO hold the rights in card text; the maintainer has said he cannot speak for them. Yugipedia (CC BY-SA) for text drawn from it. Attribution as they ask. |

**Context, not permission:** on 4 December 2026 the maintainer answered another project (GoldTCG) in
<https://github.com/DawnbrandBots/yaml-yugi/issues/436#issuecomment-7398014647>. He said that data under `/data`
and on GitHub Pages is aggregated data and not part of the AGPL source code, and that it may be used as the
requester wishes, which is preferable to hammering the wiki. He added that accuracy is not guaranteed, that he cannot
speak for the copyright holders of card text, and that request quotas are GitHub's. Issue 450 asks whether that also
covers this fork's use. Until he answers, the statement to someone else is recorded as context only.

## 2. YGOJSON

| | |
| --- | --- |
| Recipient | iconmaster5326, <https://github.com/iconmaster5326/YGOJSON> |
| Submitted | 29 December 2026, 16:41:46 UTC, as `Sonnenblumenoelfleck` |
| Reference | <https://github.com/iconmaster5326/YGOJSON/issues/12> |
| Title | Permission question: individual.zip in an open-source, self-hosted collection tracker (OpenYuGi) |
| Exact message | [submitted/ygojson.issue.md](submitted/ygojson.issue.md) (identical to the posted text) |
| Response | none yet. The other request there (#11, commercial, 2 Dec 2026) had no answer either on 29 Dec 2026. |
| Affected features | I (historical card pools); historical formats in K without the engine |
| Remaining requirements | Yugipedia (CC BY-SA), YGOPRODeck, YAML Yugi (request 1) for the parts drawn from them; Konami for card data. A minimum interval or conditional download if asked. |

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

None yet. When an answer arrives, add it here: who answered, when, a link, a verbatim quote of what was allowed or
refused, the conditions (attribution text and place, intervals, limits), and the change that implements them.
