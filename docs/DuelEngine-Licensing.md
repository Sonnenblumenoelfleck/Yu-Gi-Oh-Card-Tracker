# Duel engine licensing

*This is a technical description of how licences apply to this fork, written to support a decision by
the project owner. It is not legal advice.*

## Components

| Part | Where it lives | Licence | In this repository? |
|---|---|---|---|
| OpenYuGi (upstream code, collection, pricing, UI, `src/services/duel/`, duel UI) | `src/`, `main.py`, … | MIT (upstream `LICENSE`, unchanged) | yes |
| OpenYuGi duel service (engine host, protocol, resources) | `duel_service/` | **AGPL-3.0-or-later** (`duel_service/LICENSE`) | yes |
| Tests that import `duel_service` | `tests/duel_*.py`, `tests/test_duel_{engine_cards,protocol,sessions,resources}.py`, `tests/test_advisor_duel_facts.py` | AGPL-3.0-or-later (SPDX header) | yes |
| Deck Advisor (index, scoring, UI) | `src/services/advisor/`, `src/ui/components/deck_advisor_*.py` | MIT | yes |
| Deck Advisor engine helpers: static card facts, opening-hand measurement | `duel_service/card_facts.py`, `duel_service/analysis.py` | AGPL-3.0-or-later | yes |
| Generated advisor data (index, card facts) | `data/advisor/` | derived locally; not redistributed | **no** |
| Deck Generator, edition index, filters, synchronisation | `src/services/generator/`, `src/services/history/`, `src/services/advisor/{sync,inventory,mechanics}.py` | MIT | yes |
| Release-date sources (YGOPRODeck set list, YGOJSON extract) | `data/sources/history/` | YGOPRODeck API data; YGOJSON (MIT code; its maintainer claims no licence on the generated data and asks for attribution, iconmaster5326/YGOJSON#12) built from Yugipedia (CC BY-SA) / YGOPRODeck / YAML Yugi; only release facts are kept — downloaded at runtime, not redistributed | **no** |
| ygopro-core / ocgcore (edo9300) | built into `data/duel/bundles/<id>/lib/`; exact source kept in `…/src/ygopro-core/` | AGPL-3.0-or-later (contains MIT code from Fluorohydride/ygopro-core) | **no**, downloaded and built at install time |
| Lua 5.4 (engine submodule) | inside the engine build | MIT | no |
| Project Ignis CardScripts | `data/duel/bundles/<id>/scripts/` | AGPL-3.0-or-later | no |
| Project Ignis BabelCDB card databases | `data/duel/bundles/<id>/cdb/` | no licence stated upstream | **no**, never redistributed |
| Project Ignis Distribution `strings.conf` | `data/duel/bundles/<id>/strings.conf` | AGPL-3.0 | no |
| Card names, texts, artwork | runtime downloads (YGOPRODeck, YAML Yugi, BabelCDB) | © Konami and others | no |

The pinned commits are listed in `duel_service/resources.py` (`PINNED`) and recorded per installation in
`bundles/<id>/manifest.json`, so the exact engine, scripts and database behind every duel are known
(and are stored in each duel's history entry).

## Architecture chosen to keep the boundary clear

* The native engine is loaded **only** by the duel worker (`python -m duel_service.worker`), a separate
  process. The OpenYuGi web server never loads the engine library and never imports `duel_service`.
  This is enforced by convention and can be checked with
  `grep -rn "duel_service" src/ main.py` (only process names and documentation strings match).
* The two programs communicate through a documented, versioned protocol (`openyugi-duel/1`, see
  [DuelProtocol.md](DuelProtocol.md)) over the worker's stdin/stdout, a resource command-line tool, and
  data files (JSON state and manifests, SQLite card databases).
* Engine, scripts and databases are obtained by a reproducible installation procedure from their
  public upstream repositories; nothing from them is committed here.

### Deck Advisor and the duel resources

The Deck Advisor uses the installed duel resources as optional evidence. It does this without
crossing the boundary above:

* `python -m duel_service.card_facts` (AGPL, separate process) scans CardScripts as text for declared
  metadata (`listed_names`, `listed_series`, named materials, `SetCategory` constants) and reads
  BabelCDB setcodes. It writes factual data (card codes, setcodes, category names) to
  `data/advisor/card_facts.json`. No Lua is executed or copied.
* The MIT advisor reads that JSON file like any other data file. It never imports `duel_service`.
  It works without the file (text analysis of OpenYuGi's own card database only).
* Engine-measured opening hands use the duel worker's `opening_hands` operation over the documented
  protocol.
* The generated facts and index stay local and are never committed or redistributed. If
  script-derived facts were regarded as covered by the AGPL, a deployment that includes them already
  offers the corresponding source under the AGPL through `/duel/licenses`.

## What this does and does not settle

Running the AGPL code in another process, keeping it in its own folder, and downloading the engine
at install time **do not by themselves remove AGPL obligations**:

1. **The duel service is AGPL software.** It is our own code, published under AGPL-3.0-or-later, and it
   dynamically links the AGPL engine. Its complete source is public in this repository.
2. **Network use (AGPL §13).** Everyone who interacts with a running duel service over the network
   (the administrator in the browser, and invited guests) must be offered the corresponding source of
   the version that runs. OpenYuGi does this on every duel page, on the guest page and in
   Settings → Duel Engine through **/duel/licenses**. That page is reachable without login and lists
   the fork, the exact pinned engine, CardScripts and database commits, and their licences. The
   installed bundle also keeps the exact engine source used for the build.
3. **Local modifications.** If an operator modifies `duel_service/`, the engine or the scripts and lets
   others duel on that server, the modified source must be offered to those users (e.g. by pushing it to
   a public fork and pointing /duel/licenses at it). Running the unmodified published branch already
   satisfies this.
4. **Is OpenYuGi + duel service one combined work?** The FSF's guidance is that pipes, sockets and
   command-line arguments are normally used between separate programs, *but* that tightly coupled
   programs exchanging complex internal data structures can form a single combined program. The duel
   UI is designed around this service, so a conservative reading is that the **deployed application as
   a whole** may be a work based on AGPL code.
   * If that reading applies, the combination must be offered under AGPL-compatible terms as a whole.
     MIT is AGPL-compatible: MIT-licensed files may be part of an AGPL-licensed whole while each file
     keeps its MIT grant and copyright notice. Because the entire fork is public source, the
     practical obligation (make the complete corresponding source available to network users) is met.
   * What is **not** permitted under that reading: distributing or offering the combined application
     (including the duel feature) to others as closed source.
5. **MIT notices are preserved.** The upstream `LICENSE` (MIT, © 2026 DJ-Cat-N-Cheese) and all upstream
   copyright notices are unchanged. No MIT file was relicensed. Since its integration on 22 December 2026
   the database and pricing branch (`feature/multi-source-database-and-pricing`) contains all feature
   branches, the duel service included; the duel service is still optional at run time (see
   [Licensing-Audit.md](Licensing-Audit.md)).
6. **Card databases.** BabelCDB has no stated licence. It is downloaded for local use and never committed
   or redistributed by this repository. Card texts and artwork are Konami's.

## Decision that remains open (project level)

The branch is published as **"MIT application + AGPL-3.0-or-later duel service (`duel_service/`)"**, with
the conservative AGPL compliance measures above applied to the deployed whole. One publication decision
remains for the project owner:

* **Option A (current state):** keep the per-directory licensing and document (as here) that a
  deployment including the duel feature is offered under AGPL terms as a whole.
* **Option B:** declare the fork as a whole AGPL-3.0-or-later (a top-level notice; upstream MIT files
  keep their MIT notices). This removes any ambiguity about the combination, but it makes the fork's
  overall licence differ from upstream. Any future contribution of the duel feature back to the
  original MIT project would need that maintainer's agreement either way.

Nothing in the code needs to change for either option; it is a statement in the repository's licence
documentation.
