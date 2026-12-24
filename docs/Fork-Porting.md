# Fork pages on the React app

Upstream replaced the NiceGUI pages with a React app (`web/`) that talks to the server only through `/api/v1`. The
owner decided on 23 December 2026 to rebuild every page of this fork the same way before the merge branch
(`merge/upstream-2026-12-23`) goes to `main`. This page lists every function of the former NiceGUI pages, where it
goes and how far it is. Nothing is dropped without the owner's word; where upstream now has its own version, the
row says so and waits for the owner's decision.

Status: **open** (not yet ported; in the browser not reachable), **API** (endpoints and tests, no page yet),
**done** (API, page, tests), **owner** (upstream has its own version; the owner decides).

## Works without a page of its own

| Function | Where it runs | Status |
| --- | --- | --- |
| Multi-source card data (YAML Yugi localized printings, update scheduler, worker) | `src/web/fork_services.py`, `data_update_manager` | runs |
| Printing links with cross references (TCGTracking/CardTrader), evidence and certainty | price book (`market_values`) behind upstream's card page and lists | runs |
| TCGTracking on or off | upstream's update settings (`PATCH /api/v1/updates`, source `tcgtracking`, opt-in) | runs; page: see below |
| Update jobs in child processes, slot for expensive work | `job_child`, `memory_budget` | runs |
| Deck Advisor and Deck Generator indexes follow collection changes | `fork_services` (index sync) | runs |
| Duel engine resource updates | `fork_services` | runs |

## To rebuild

| Function | Former page | Target in the React app | Status |
| --- | --- | --- | --- |
| Low Memory mode (Auto, On, Off), detected limits, running jobs | Settings → Performance and memory | Settings → Performance (`/api/v1/settings/memory`) | done |
| TCGTracking switch with its explanation | Settings → Data sources | Updates → Sources (a source that is off shows its note) and Switches | done |
| Pricing mode (strict, balanced, estimated), fallback price for unpriced cards | Settings → Data sources; collection, dashboard | Settings → Prices (`/api/v1/settings/pricing`); every sum of the app (`ValueSum`), what is left out named beside it; owner's decision 2026-12-24 | done |
| Deck Advisor: recommendations with reasons and warnings, owned copies and prices, add, set aside, deck analysis (roles, opening hand chances, problems, swaps), mode, ownership, price, kind, placement, count | Deck Builder → Advisor tab | Decks → a deck → Advisor (`/api/v1/advisor`) | done |
| Deck Advisor: criterion weights, budget, edition and rarity filters, prefer cheaper, set-aside cards one by one, evidence with criterion and card text, compare and replace a swap, starting suggestions for an empty deck | Deck Builder → Advisor tab | Decks → Advisor | done |
| Deck Advisor: the engine check of opening hands, also against a suggested swap on the same seeds | Deck Builder → Advisor tab | Decks → Advisor → The deck as a whole (`POST /api/v1/advisor/opening-hands`) | done |
| Deck Advisor and Generator settings, index synchronisation, editions and historical card pools | Settings; filter in the panels | Settings → Deck tools (`/api/v1/settings/deck-tools`); Card pool in the Advisor and the Generator (`/api/v1/editions`), kept as the default for the next visit | done |
| Deck Generator: collections, ownership, budget, ban list, goal, archetype, sizes, how many, variety, effort, simultaneous allocation, monster kinds and summoning focus; progress and stop; proposals with quality, strengths, weaknesses, card reasons, routes, missing cards; compare; save as a deck (upstream's decks) and open; YDK file; check ownership; missing-card suggestions; optimise further; something different | Deck Builder → Generator | Decks → Generator (`/generator`, `/api/v1/generator`) | done |
| Deck Generator: keeping back the cards of existing decks | Deck Builder → Generator | Decks → Generator | done |
| Deck Generator: engine opening hands and first turns per proposal; a duel with a deck | Deck Builder → Generator, the Duel button | Generator → Test opening hands (`POST /api/v1/generator/opening-hands`); Engine duel in a deck's menu and on the list of decks (a proposal: save it first) | done |
| Printing price panel on the card | Card view | upstream's card page, extended: "How sure" under Prices today (`/api/v1/prices/certainty`); owner's decision 2026-12-24 | done |
| Price review (unverified owned printings, conflicts, confirm several at once) | `/prices/review` | Money → Price review (`/money/prices`, `/api/v1/prices/review`) | done |
| Manual Cardmarket product assignment | Catalog editor | upstream's version choice on the card page (`PUT /prices/links`); the fork's dialog goes (owner's decision 2026-12-24) | replaced |
| Collection value with certainty, daily valuation snapshots | Collection, Dashboard | upstream's totals and history; certainty through the pricing mode; the fork's snapshots go (owner's decision 2026-12-24) | replaced |
| Cross-language card search | Collection, Bulk add, Sets, Scan | upstream's server search (`/api/v1/app/search`, `useServerHits`) in Cards, Sets, Storage, Add, a deck's Add cards and the catalog: names in every loaded language, typing errors, texts; the fork's additions to `search_service` stay (`tests/test_multilang_search_and_migration.py`) | done |
| Duel engine settings (install, update, rollback, resources) | Settings | Settings → Duel engine (`/api/v1/settings/duel-engine`) | done |
| Automated duels, solo, AI, hotseat, history and replays | `/playtest?mode=…` | Decks → Engine duel (`/playtest/engine`, `/playtest/engine/history`, `/api/v1/engine-duels`), on upstream's playtest board | done |
| Multiplayer: rooms, invitations, guests, reconnection, rematch | `/playtest`, `/duel/join/{code}` | Engine duel → Multiplayer room; the guest page `/duel/join/{code}` (`/api/v1/engine-duels/rooms`, `/api/v1/duel-public`); presence by polling | done |
| Guest card images (room-token scoped), source offer `/duel/licenses` | `src/ui/duel_routes.py` | `/api/v1/duel-public/rooms/{code}/cards/{id}`, `/duel/licenses` (no login) | done |

## Tests removed with the NiceGUI pages

They tested code of the removed pages. Each returns as an API or browser test with its function:

- `tests/test_dashboard_charts.py` (dashboard charts) → replaced by upstream's totals and history (owner's decision); upstream tests them
- `tests/test_theme_layout.py` (navigation and theme of the old pages) → upstream's `web/e2e`
- `tests/test_variant_pricing_fallback.py` (price shown in the old collection list) → `web/src/data/money.test.ts`, `web/e2e/home/valueRule.spec.ts`
- `tests/test_unpriced_fallback.py::test_dashboard_generation_changes_with_fallback_settings` → `tests/test_api_price_review.py::test_the_prices_for_the_browser_carry_certainty_and_the_rule` (a change of the settings makes new prices for the browser) and `web/e2e/home/valueRule.spec.ts`
- `tests/test_pricing_valuation.py::test_dashboard_has_no_fake_default_price` (read the old dashboard's source) → `web/e2e/home/valueRule.spec.ts` ("unknown is never 0")
