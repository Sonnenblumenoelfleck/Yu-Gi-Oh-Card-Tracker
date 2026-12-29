# Upstream contributions: inventory and licensing check

As of 27 December 2026. Fork: `Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker`. Original project:
`DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker` (upstream `main` 9d8fedc0). Upstream already merged #732, #742 and #743 from
this fork.

Every feature passes the licensing check below before it is offered upstream. Only **READY** and **READY WITH
EXCLUSIONS** are submitted, drafts included. This is a technical sorting by the sources and licences that are known.
It is not a legal opinion. Where a classification depends on permission, the permission has **not** been asked for
and has **not** been given. Each draft request below is prepared and has not been sent.

## Classes

| Class | Meaning |
| --- | --- |
| READY | Own code only. No new outside source, nothing from a third party that needs a licence. |
| READY WITH EXCLUSIONS | Ready once named parts are left out (they stay in the fork). |
| DEPENDENCY BLOCKED | Builds on another contribution that upstream has not taken yet. |
| PERMISSION REQUIRED | Uses data or code whose owner has not allowed this use. |
| LEGAL REVIEW REQUIRED | The terms are unclear, and nothing should be done before someone qualified looks at them. |
| TECHNICALLY BLOCKED | Cannot work on upstream's current code without a larger change first. |
| NOT SUBMITTABLE | Personal, restricted, or tied to this fork's own setup. |

None of the following counts as permission: data that is public or reachable through an API; a missing licence file
or missing terms; other people using it; a feature that is optional or off by default; downloading at run time;
running it in a separate process; publishing only the application's source.

## Sources

| Source | Code licence | Data | Status |
| --- | --- | --- | --- |
| YGOPRODeck API and pictures, Yugipedia, Cardmarket bulk files, TCGCSV, ECB rates, yugioh-card.com | (already used upstream) | as upstream uses them | unchanged; no new use |
| YAML Yugi (`dawnbrandbots.github.io/yaml-yugi/cards.json`) | AGPL-3.0 (the pipeline code; not used by OpenYuGi) | Generated data is not part of the AGPL code; usable by all downstream clients (README; maintainer in #436 and #450). Card text © Studio Dice/SHUEISHA, TV TOKYO, KONAMI (not the maintainer's to grant) | **RESOLVED** for YAML Yugi's part (29 Dec 2026). Attribution appreciated, not implying endorsement or support |
| YGOJSON (`iconmaster5326/YGOJSON`, `individual.zip`) | MIT (the tools) | Built from YGOPRODeck, YAML Yugi and Yugipedia. README invites automated downloads; the maintainer claims no licence on the generated data and would like attribution (#12, 29 Dec 2026); Konami's rights and Yugipedia's CC BY-SA remain | **RESOLVED** within the maintainer's answer; credit required |
| TCGTracking (`openapi.tcgtracking.com`) | – | Terms not cleared | left out of every contribution; opt-in in the fork |
| Project Ignis LFLists | no licence | current TCG/OCG lists, GOAT | PERMISSION REQUIRED |
| Project Ignis ygopro-core (duel engine), BabelCDB (card scripts and database) | AGPL-3.0 (core); BabelCDB has no licence file | – | PERMISSION REQUIRED; needs upstream's approval of an AGPL component before any integration; the database is never redistributed |
| WindBot | AGPL-3.0 (not used) | – | looked at only |

## Inventory

| # | Feature | Where in the fork | Outside sources | Class | Upstream status |
| --- | --- | --- | --- | --- | --- |
| A | Card texts in many languages (YAML Yugi) | `contrib/multilingual-yaml-yugi` (NiceGUI era), `src/services/multisource` | YAML Yugi | **READY WITH EXCLUSIONS** (29 Dec 2026): YAML Yugi resolved; YGOJSON resolved (#12) too, but A needs none of it. Card text rights as for the texts upstream already shows | being prepared for upstream |
| B | Prices per printing | `src/services/multisource`, price pages | Cardmarket and TCGCSV (as upstream), TCGTracking (excluded) | READY WITH EXCLUSIONS (without TCGTracking). Upstream has since built its own price per printing (`price_book`, links, review). What is left is a small diff, to be checked feature by feature | awaiting comparison with upstream's implementation |
| C | Price review | `src/services/price_review.py`, `routes_price_review.py` | none new | READY in principle. Overlaps with upstream's review of links: to be offered as a change to that, not alongside it | awaiting comparison |
| D | Low Memory mode | `src/services/memory_budget.py`, Settings → Performance | none | READY | **merged upstream** (#755 with #758, 29 Dec 2026) |
| E | Accounts (multi-user) | `src/core/user_scope.py`, `src/services/users.py`, … | none | READY WITH EXCLUSIONS: own prices per account, duel guests and the per-account parts of advisor, generator and engine duels stay in the fork | **upstream draft PR #756** |
| F | Friends and notifications | `social` | none | DEPENDENCY BLOCKED (on E) | after E |
| G | Sharing collections and decks | `social` | none | DEPENDENCY BLOCKED (on E, F) | after F |
| H | Trading | `social` | none | DEPENDENCY BLOCKED (on E, F, G) | after G |
| I | Historical card pools and ban lists | `src/services/editions`, `TCG-historical_*` | Ban lists: Project Ignis LFLists (no licence). Pools from upstream's own catalog and set dates | READY WITH EXCLUSIONS: pools from upstream's own data and from YGOJSON release dates (resolved, #12; credit required), without imported ban lists. Own historical lists only from sources that are cleared (none found yet) | after D/E |
| J | Deck Advisor | `src/services/advisor` | none outside upstream's catalog | READY WITH EXCLUSIONS: without engine tests (opening hands through the engine) | after E (per-account state) |
| K | Deck Generator | `src/services/generator` | none (the engine is optional) | READY WITH EXCLUSIONS: without engine playouts | after J |
| L | Static strategic optimisation | `src/services/strategy` | none | READY WITH EXCLUSIONS: only the parts that need no engine | after K |
| M | REST simulations and MCP tools | `/api/v1/simulations`, MCP | the engine | TECHNICALLY BLOCKED / PERMISSION REQUIRED for anything that runs the engine; the MCP tools that need no engine are READY | after J/K |
| N | Mobile and scanner fixes | various | none | READY | merged upstream (#742); what is left in fork PR #9 is engine tests only |
| – | Duel engine, engine duels, rooms, replays, AI | `src/services/duel`, `duel_service` | ygopro-core (AGPL), BabelCDB | PERMISSION REQUIRED and maintainer approval of an AGPL component | withheld for licensing |
| – | Deployment notes for the owner's own server | `docs/Deployment-*` | – | NOT SUBMITTABLE (about the fork's own setup) | fork only |

## Upstream pull requests (checked 29 Dec 2026, 17:20 UTC)

| Feature | Branch (fork) | Upstream PR | CI | Review | Licensing | Depends on | Remaining work |
| --- | --- | --- | --- | --- | --- | --- | --- |
| gc.freeze memory leak | `contrib/gc-freeze-leak` | [#732](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/pull/732) | – | merged 23 Dec 2026 | own code | – | none |
| Small fixes (scan without OpenCV, tests) | `contrib/small-fixes` | [#742](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/pull/742) | – | merged 26 Dec 2026 | own code | – | none |
| Update jobs in child processes | `contrib/job-child-processes` | [#743](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/pull/743) | – | merged 27 Dec 2026 with maintainer fixes | own code | – | none |
| D Low Memory mode | `contrib/low-memory-mode` | [#755](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/pull/755) (+ [#758](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/pull/758)) | – | merged 29 Dec 2026, with the repairs of #758 | own code | – | bring #758's repairs into the fork |
| E Accounts (multi-user) | `contrib/multi-user` | [#756](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/pull/756) (draft) | head abe1469e: 27 passed; 1 WebKit test failed (`tapBack.spec.ts:91`, not touched by the PR; upstream `main` shows the same kind of single failures) | none yet | own code | – | wait for review; F, G, H build on it |
| A Card texts in more languages | (to be created from current upstream) | not yet: design question [#761](https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker/issues/761) asked first (29 Dec 2026; text in [submitted/upstream-regional-printings.issue.md](submitted/upstream-regional-printings.issue.md)) | – | – | YAML Yugi resolved | #761 | upstream's planner deliberately never brings in new regional codes (`catalog_auto._listed_by_yugipedia`), and YAML Yugi's regional lists come mostly from Yugipedia; a PR waits for the maintainer's choice (Yugipedia lists, YAML Yugi opt-in, or neither) |

## Permission requests

What was asked, answered and resolved: [Request-log.md](Request-log.md). How questions are researched first:
[Research-process.md](Research-process.md). The prepared requests are in
[permission-requests/](permission-requests/README.md): YAML Yugi, YGOJSON, Project Ignis (BabelCDB, LFLists),
TCGTracking, CardTrader (only if needed) and the original project's acceptance of an AGPL component.

## Order of submission

1. D Low Memory mode. 2. E Accounts. 3. N small mobile/scanner fixes. 4. B/C prices, only what upstream's own
implementation does not already cover. 5. I historical pools (own data only). 6. J Advisor. 7. K Generator. 8. L
static optimisation. 9. F, G, H social, one after another. 10. M, the MCP tools that need no engine. Engine items wait
for permission.

## Temporary CI comparison branches (deleted 27 December 2026)

They were pushed on 25 December 2026 only to run GitHub's browser tests several times on the same code. None held a
commit that is not also on upstream `main` or a fork branch (checked with `git rev-list … --not` against upstream
`main`, the fork's `main`, every `feature/`, `release/` and `contrib/` branch).

| Branch | Code | Run | Result |
| --- | --- | --- | --- |
| ci/upstream-baseline | upstream c5cd6372 (unchanged) | 51742882821 | 1 failed: webkit-1440 `wayBack.spec.ts:81` |
| ci/upstream-baseline-2 | upstream c5cd6372 | 51742986246 | 1 failed each in two parts: webkit-390 `whole.spec.ts:215`, webkit-1440 `signIn.spec.ts:96` |
| ci/upstream-baseline-3 | upstream c5cd6372 | 51742995731 | 1 failed: chromium-390 `standsStill.spec.ts:12` |
| ci/release-2 | fork 57a349a9 | 51742989492 | 1 failed: webkit-1440 `decks/undo.spec.ts:221` |
| ci/release-3 | fork 57a349a9 | 51742998983 | 1 failed each in two parts: chromium-1440 `import.spec.ts:565`, chromium-390 `sets.spec.ts:151` |

Unchanged upstream code failed a different single browser test on each of three runs on GitHub's runners. The fork's
failures had the same pattern. Of them, `sets.spec.ts:151` was repeated locally and passed 10 of 10 times; the
others were not repeated one by one. This shows that the browser tests
are timing-sensitive on the hosted runners; it is not a defect of the fork. It is not hidden either: the tests named
stay as they are.
