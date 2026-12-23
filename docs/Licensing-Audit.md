# Licensing and distribution audit

*Status 22 December 2026. This is a technical inventory written to support a decision by people. It is not
legal advice. Questions that need a human decision are collected at the end.*

## 1. Code in this repository

| Part | Where | Licence | Notes |
| --- | --- | --- | --- |
| OpenYuGi (upstream and this fork's application code) | everything except `duel_service/` | MIT, © 2026 DJ-Cat-N-Cheese (`LICENSE`) | Unchanged. No MIT file was relicensed. The fork's own additions to these folders are offered under the same MIT terms. |
| Duel service: engine host, protocol, resources, card facts, line analysis | `duel_service/` | AGPL-3.0-or-later (`duel_service/LICENSE`) | It loads the AGPL engine as a shared library in its own process (see [DuelEngine-Licensing.md](DuelEngine-Licensing.md)). |
| Tests that import `duel_service` | `tests/duel_*.py`, `tests/test_duel_*`, `tests/test_advisor_duel_facts.py` | AGPL-3.0-or-later (SPDX header) | 19 files carry SPDX headers. |
| The app's duel client, the duel page and session handling | `src/services/duel/`, `src/ui/duel_*.py` | MIT | They talk to the duel service through a JSON protocol on a pipe and do not import AGPL code. |

**No new Python dependencies.** `requirements*.txt` are identical to upstream `2d29e78`.

## 2. Resources downloaded at run time

None of these is committed or redistributed by this repository: `data/` is ignored by git.

| Resource | Licence or terms | Fetched | Redistributed |
| --- | --- | --- | --- |
| ygopro-core / ocgcore (edo9300, pinned commit) | AGPL-3.0-or-later, with MIT parts | Only on request in Settings → Duel Engine. The source is kept next to the built library. | No. `/duel/licenses` names the exact commits and offers the source. |
| Project Ignis CardScripts, `strings.conf` | AGPL-3.0 | as above | No |
| Project Ignis BabelCDB | **No licence stated** | as above | No. Used locally only. |
| YGOPRODeck API v7 | Free API; cache locally, at most 20 requests/s | Daily, conditional | No |
| YAML Yugi `cards.json` | Pipeline AGPL-3.0; texts © Konami et al. | Daily, conditional | No |
| Yugipedia | Text CC BY-SA 4.0 | Set lists, through the upstream scheduler | No |
| Cardmarket product lists and price guide | Public downloads, for private use of this installation | Nightly | No. `data/prices/raw` is never published (Updates.md). |
| TCGCSV (TCGplayer data mirror) | The site states that permission is implicit and asks for a polite User-Agent and fewer than 10,000 requests a day | Prices every 6 h, products weekly | No |
| TCGTracking open API (CardTrader links) | Public API, no key, ETag. **No licence or terms published.** Links carry affiliate tracking. | Weekly, only changed sets, 1 request/s | No |
| European Central Bank rates | Free of charge | Daily | No |
| Card images (YGOPRODeck, Yugipedia) | © Konami; caching rules of the sources | On demand | No |

Sources that were examined and **not** used:
- PlutoPrice Updater's `cards.db`: personal-use licence, redistribution forbidden. Only its list of 51 hand-checked
  links was read once, locally, to evaluate precision. It is not in the repository and the app does not download it.
- CardTrader's own API: needs an account token, and its documentation refuses automated readers.
- PokéWallet: needs a key, allows 100 requests an hour, and offers no bulk access.

## 3. What process separation does and does not settle

- **Separation keeps the boundary visible, nothing more.** The duel service runs in its own process, lives in its
  own folder, and the engine is downloaded and built at install time. That makes clear which code is AGPL, but it
  does **not** by itself remove AGPL obligations. The application and the duel service are developed and shipped
  together and exchange a protocol designed for each other, so a deployment that includes the duel feature may be
  regarded as one work based on AGPL code.
- **The conservative measures already apply** to every deployment with the duel feature:
  - the complete source is public (this fork);
  - `/duel/licenses` is reachable without login and names the fork, branch and commit and the exact engine,
    script and database commits;
  - the engine source kept on disk is the corresponding source of the built library.
- **The duel feature stays optional.**
  - Without the engine (tested on a fresh Debian 12 installation), the duel tabs say "The duel engine is not
    installed" and everything else works.
  - The Deck Advisor and the Generator work without it; only engine-measured lines need it.
  - No AGPL code is imported by the MIT application.

## 4. Pricing data and database rights

- Cardmarket's files, TCGplayer data (through TCGCSV), and the CardTrader links (through TCGTracking) may be subject
  to database rights in the EU. They are used for the valuation of one installation and are never published by
  the project: no file, no test fixture, no screenshot of bulk data. Tests use invented products.
- Single product numbers appear in the documentation and the report to explain the VASM-DE004 case. That is a
  quotation of a fact, not a redistribution of a database. Whether even that should be avoided is a human decision
  (question 4 below).

## 5. Questions that need a human decision

1. **The licence statement for the fork as a whole.** Option A keeps the current per-folder licensing (MIT
   application, AGPL duel service) and documents that a deployment with the duel feature is offered under AGPL terms
   as a whole. Option B declares the whole fork AGPL. See [DuelEngine-Licensing.md](DuelEngine-Licensing.md). Both
   options need no code change. Changing upstream's licence is not ours to decide.
2. **Contributing the duel feature upstream.** It would bring AGPL code (`duel_service/`) into an MIT project.
   Upstream's maintainer has to accept that combination, or the feature stays a separate, optional package (for
   example an add-on repository that the MIT app can talk to).
3. **BabelCDB.** It has no stated licence. Downloading it for local use is what Project Ignis' own clients do, but
   there is no written permission.
4. **TCGTracking and CardTrader.** They publish no terms. The use is polite (weekly, only changed sets, one request a
   second, honest User-Agent) and is **opt-in** since 23 December 2026: off unless the owner switches it on (`updates.sources.tcgtracking`). Asking the operator for
   permission would remove the doubt.
5. **Cardmarket's "private use".** Using the files inside a self-hosted app for one owner's collection matches the
   published purpose. Hosting OpenYuGi for other people (several users of one installation, or a public service)
   should be checked against Cardmarket's terms first.
