# Release 2026-12: the original project's React app, with every function of the fork

Branch `release/2026-12-upstream-merge`. It merges the original project's `main` (`0947da05`: 1318 commits, 367
merged pull requests) into the fork (`6ad0afe1`, memory fix) and rebuilds every page of the fork on the new app.
Upgrade and rollback: [Deployment-Proxmox](Deployment-Proxmox.md#upgrade-to-the-upstream-merge-react-app-release2026-12-upstream-merge).

## What the original project brought

- A React app (`web/`) instead of the NiceGUI pages; the server talks to it only through `/api/v1`, with sign-in,
  sessions, API keys and scopes.
- Its own price model: one rule for every value (`price_rule`), the price book, the version choice of Cardmarket
  products on the card page, totals per day, profit and loss, purchases, sellers.
- Catalog updates with questions and repairs, ban lists, scan review, history, backups made by the app itself.
- The gc.freeze fix (#732) came back from the original project; it is not in the code twice.

## The fork's functions on the new app

Every function of the former pages is listed in [Fork-Porting](Fork-Porting.md) with where it is now:

- **Settings → Performance:** Low Memory mode. Update jobs run in child processes; files shared with the server are
  locked across processes.
- **Decks → Advisor tab, Decks → Generator, Settings → Deck tools:** Deck Advisor and Deck Generator with historical
  card pools, keeping back the cards of chosen decks, opening hands measured by the rules engine.
- **Decks → Engine duel:** duels with the rules engine at this device (two players, solo, AI), history and replays;
  multiplayer rooms whose guest needs no account (`/duel/join/…`); Settings → Duel engine; the licence page
  `/duel/licenses`.
- **Prices:** Settings → Prices (pricing mode, fallback price) for every sum of the app; "How sure" on the card page;
  Money → Price review. TCGTracking stays off until it is switched on, and the list of sources says why.
- Multi-source card data (YAML Yugi), cross references, cross-language search: behind the original project's pages.

Replaced by the original project's versions (owner's decision of 24 December 2026): the manual Cardmarket mapping
dialog (now the version choice on the card page) and the daily valuation snapshots (now its totals and history).

## Fixed on the way

- The fork's own schedulers now obey `OPENYUGI_AUTO_UPDATES=off` as well; before, they fetched from the internet
  even when it was set.
- Deck Generator: a euro budget reached the worker only as the effort's name (the key `budget` was there twice); this
  is also in the fork's earlier published branches.
- A race between the server and an update job on `data/sources/status.json` and `collection_totals.json`.

## Deliberate changes to the original project's code

- `/api/v1/duel-public/` is public like `/api/v1/session`: only the guest of a duel room (with its token) and the
  licence page; changes from other sites and large bodies are still refused. `tests/test_web_security.py` names the
  public routes exactly.
- `web/src/app/App.tsx` shows the guest pages instead of the sign-in; `CardFace` takes its picture address from a
  context; `ValueSum` knows the pricing mode; a source that is off shows its note.

## Tests

- pytest (`9903eb1a`, the code of this release; later commits change pages and documents only): 6578 passed, 4 failed,
  9 skipped. The four fail on the unchanged original project as well when repeated: `test_interrupted_rename.py`
  (two cases, every run), `test_scan_filing.py` (one changing case), `test_history_lines.py::test_a_corrected_card_was_not_bought_again`
  (an order of equal times: 1 in 20 runs there, 4 in 20 here).
- Browser tests (Chromium, 390 and 1440 px, all of `web/e2e`): 1736 passed, 16 failed, 80 skipped; the original
  project in the same run: 1685 passed, 13 failed, 74 skipped. The 13 fail in both; the other three (a deck search,
  two start notes) pass alone, twice, on both. With the duel engine installed its tests run as well (not skipped).
- Fresh installation and the upgrade from data of an earlier fork installation in a Debian 12 container (2 CPUs,
  4 GB): both start; the first start backs up and migrates.

## Known limits

- WebKit was not run (it cannot run on the test machine); the pages were tested in Chromium at 390 and 1440 px.
- Memory: after the start the fork needs more than the original project (about 0.9 GB against 0.7 GB in the test
  container); it stays flat over update cycles. See the measurement in the upgrade guide.
- Tests that fail on the unchanged original project as well: `tests/test_interrupted_rename.py` (two cases),
  `tests/test_scan_filing.py` (changing cases); in full browser runs under load some search, start-note, catalog and
  money tests time out on both.
