# Licensing decisions before publishing

Status 23 December 2026. **Not legal advice.** "Confirmed" are requirements that follow directly from the licence
texts or from facts about the code; "open" are questions that need a human decision, or permission from a third
party. The original project's licence (MIT) is not changed by any of this.

## Decision table

| # | Question | Confirmed | Open | Affected branches | Change that would remove the question |
| --- | --- | --- | --- | --- | --- |
| 1 | May the MIT application and the optional AGPL duel worker be distributed together in the current architecture? | **Yes, under conditions.** MIT is compatible with the AGPL-3.0: MIT files may sit next to AGPL code and may even be part of an AGPL-licensed whole. Each file keeps its own notice (`LICENSE`, `duel_service/LICENSE`). The AGPL parts (`duel_service/`, ocgcore, CardScripts) must be passed on under the AGPL with their complete source. The application imports no AGPL code: it starts `python -m duel_service.…` as a separate process and speaks JSON with it. | Whether application and worker are two programs ("aggregate") or one work based on AGPL code. Process separation alone does not decide this; the two parts are written for each other and shipped together. In the stricter reading, someone who passes on the whole including the duel feature must offer it under AGPL-compatible terms as a whole (possible, because MIT is compatible). Whether upstream accepts an AGPL component at all is a project decision, not a legal impossibility. | `contrib/duel-engine`, `contrib/complete-integration`, fork `main` (and the published `feature/automated-duel-engine`) | Ship the duel feature as a separate add-on repository (AGPL) that the MIT application talks to through the existing protocol. `contrib/deck-tools` already works without it. |
| 2 | Which corresponding-source obligations apply? | For every copy of the AGPL parts that is passed on: the complete corresponding source of `duel_service/`, the exact ocgcore commit including its build files, and the CardScripts. Copyright and licence notices stay intact. **AGPL §13:** if the AGPL program is modified and users interact with it over a network, the modified source must be offered to them. `/duel/licenses` (no login) names the fork, branch, commit and the pinned engine, script and database commits; the engine source used for the local build stays on disk. | Whether the project "conveys" the engine at all, since it is downloaded and built by the user at install time (most likely the project conveys only source). Offering the source for unmodified deployments too goes beyond §13 and is a deliberate choice. Anyone who changes the duel code and hosts it must point `/duel/licenses` at their own public source. | `contrib/duel-engine`, `contrib/complete-integration`, fork `main` | Nothing technical; it is already implemented. Upstream would have to keep the source offer if it takes the feature. |
| 3 | May BabelCDB be downloaded, used or redistributed? | BabelCDB (Project Ignis card database) **states no licence**. Without one, default copyright applies: there is no permission to redistribute. The project does **not** redistribute it: it is downloaded from Project Ignis' repository at install time, used locally, and never committed or bundled. Card texts are © Konami. | Whether the automatic download and local use inside OpenYuGi are permitted. That is how Project Ignis' own clients use it, but there is no written permission. | `contrib/duel-engine`, `contrib/complete-integration`, fork `main` | Ask Project Ignis for written permission, or make the download a manual step the operator performs (and takes responsibility for), or let the operator point to a copy they already have. |
| 4 | May TCGTracking be used as an automatic pricing source without published terms? | TCGTracking publishes **no licence or terms**. Its API is open (no key) and asks only for caching. OpenYuGi asks weekly, only for sets that changed, once a second, with an honest User-Agent; nothing is redistributed; the source can be switched off (`updates.sources.tcgtracking`). The data derives from TCGplayer and CardTrader. | Whether automated use is permitted, and whether TCGplayer's or CardTrader's rights in the data allow it. Without terms there is neither a prohibition nor a permission. | `contrib/printing-prices`, `contrib/complete-integration`, fork `main` | Make the source **opt-in** (off by default) and document it. Without it the branch still works: the other evidence remains, and coverage falls back to about the previous level. Or ask the operator for permission. |
| 5 | May Cardmarket price data be used in publicly hosted instances? | Cardmarket's product and price-guide files are public downloads. OpenYuGi uses them for the valuation of one installation and never puts them in the repository, test fixtures included. The use comes from **upstream** (price collection, #633–#677); these branches do not introduce it, they only link more printings to products. | Whether an instance hosted for other people (several users, or public) may show Cardmarket-derived prices. That depends on Cardmarket's terms, which describe private use. | All price features: upstream itself, `contrib/printing-prices`, `contrib/deck-tools` (budgets), `contrib/complete-integration`, fork `main` | Document that public hosting needs the operator to check Cardmarket's terms, or switch off `updates.sources.cardmarket`. No code change in the branches. |

## Not blocking, for completeness

- **YAML Yugi** (`contrib/multilingual-yaml-yugi`): its pipeline code is AGPL-3.0, and the card texts are © Konami et
  al. OpenYuGi downloads its published file at run time, like YGOPRODeck's API, and redistributes nothing. No AGPL
  code is copied.
- **PlutoPrice Updater:** personal-use licence. Its 51 hand-checked links were read once, locally, to measure
  precision. They are in no branch, and the app never downloads them.

## Publishing decision derived from the table

| Branch | Blocking open questions | Proposed |
| --- | --- | --- |
| `contrib/multilingual-yaml-yugi` | none | publish to the fork |
| `contrib/deck-tools` | none of its own (Cardmarket question 5 is upstream's) | publish to the fork |
| `contrib/printing-prices` | 4 (TCGTracking, on by default) | hold until decided; or make TCGTracking opt-in, then publish |
| `contrib/duel-engine` | 1, 3 (and 2 if upstream takes it) | hold until decided |
| `contrib/complete-integration` | 1, 3, 4 | hold until decided |
| fork `main` (documentation commits after `67286fd`) | 1, 3, 4 | hold; note that `67286fd` itself is already on the fork, pushed before this review |
