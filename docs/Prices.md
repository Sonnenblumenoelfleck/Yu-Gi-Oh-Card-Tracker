# What a card is worth

One rule gives one value for every printing and every sealed product. All screens and the totals use it.
How the prices get here is described in [Updates.md](Updates.md).

## The value

- **Europe counts.** The value is Cardmarket's trend in euro. It is checked against Cardmarket's averages, the lowest
  offer, the US price and, for a case, the price of its boxes. When the trend is clearly an accident, the average takes
  its place.
- **The US price only checks or fills a gap.** For the same card the two markets differ by a typical factor of 1.4, so
  an average of both would describe neither. Without a European price the US price is converted and marked so.
- **An offer is not a value.** If a product is offered but was not sold, the app shows the lowest offer as an offer.
- **Unknown stays unknown.** No price is never shown or added up as 0.
- **Prices older than 7 days** are not used. A price that you or an assistant recorded is used for 30 days, but only
  where the market gives no sure value.

`state` says how sure it is: `normal`, `medium`, `low`, `converted`, `offer_only`, `none`. The rule has a version
(`rule`, now `combined-4`), so a value that was stored earlier can be explained later. The numbers in the rule are in
`src/services/price_rule.py`.

A list, a deck or a chart shows a printing without any of these at the general Cardmarket price of its card, if the
catalog has one (state `card`, "from €0.15"). It belongs to the cheapest printing, so it is never part of what a
collection is worth; those copies count as "without a price". Amounts in dollars, such as the catalog's `set_price`, are
never used as euros. The old pages did that, so the value of a collection can be lower after the update.

`marks` says how the value came about. No mark: it is the European price of exactly this printing.

| Mark | Meaning |
| --- | --- |
| `unconfirmed` | It is not proven which version the prices belong to; the lowest one counts |
| `proven_by_price` | The version was concluded from the prices |
| `other_language` | Price of the printing with the same number in another language |
| `link_by_hand`, `link_by_agent` | You or an assistant stated the product |
| `price_by_hand`, `price_by_agent` | You or an assistant recorded the price. An assistant's price is always `low` |
| `converted` | No European price; the American one, converted |
| `from_contents` | A case, calculated from its boxes |
| `far_from_reference` | More than a factor of 3 away from the American price or the contents |
| `cross_reference` | CardTrader's link, confirmed by Cardmarket's list (verified) |
| `by_elimination` | The version left after all others were linked (inferred) |

**Condition and edition are ignored.** The value is that of the product as a whole, mostly near mint; a played copy is
worth less and a first edition often more.

## Which product is which printing

Cardmarket's files name the card but not the rarity. A link between a printing and a Cardmarket product is made
from evidence, and every link says how it was made (`link_method`) and how sure it is:

| Method | Certainty | How |
| --- | --- | --- |
| `recorded` | verified | You or an assistant stated the product (`PUT /api/v1/prices/links`, the price review, the mapping dialog) |
| `exact` | verified | Cardmarket lists exactly one product of the card in the set, and the card has one rarity there |
| `cross reference` | verified | CardTrader links the printing's TCGplayer product to a Cardmarket product (from TCGTracking's open API), **and** Cardmarket's list has that product for this card in this set |
| `elimination` | inferred | All other versions of the card in the set are linked; this is the one left |
| `price order` | inferred | The order of the versions read from US and European prices |
| `unconfirmed` | estimated | Several products are possible: the range is shown and the lowest counts |

**TCGTracking is opt-in.** Its operator has not published terms of use yet, so the source is off until the owner switches it on (Settings → Data sources, or `updates.sources.tcgtracking: true`). An installation that never chose counts as "off"; an explicit choice is kept. When it is off no request is made and cross references are not used (a file downloaded earlier stays on disk); all other evidence, Cardmarket and TCGplayer prices and stated links work as before.

Rules that keep links honest:

- A CardTrader link that points to a product of another card or set is a **conflict**: it is not used, it is kept in
  `links.json.gz` (`conflicts`) and the price review shows it. Two versions that CardTrader names for the same product
  both stay open. A Cardmarket number that CardTrader names for two different printed numbers is not used at all.
- A stated link always counts more than a price order. Version numbers (V.1, V.2), price order and name similarity
  are never proof by themselves.
- Rarities are never merged. TCGplayer's names that differ from the catalog's ("Prismatic Collector's Rare",
  "Common / Short Print", "Duel Terminal Technology Common") are matched only one to one, where nothing else fits.
- A set that no expansion fits by its cards (promotions, Duel Terminal, tournament packs) gets the expansion where
  CardTrader puts nearly all of its cards: at least 3 cards and 90 % of them; one or two links never decide a set.
- German, French and other printings use the product of the printing with the same number and rarity: Cardmarket has
  one product for all languages. A link stated for one language holds for the others, unless two statements disagree.
- A link can be **blocked** ("this product is wrong"): the printing then has no value until a product is stated.

Measured on the Cardmarket list of 22 December 2026 against the catalog (46,093 English and 39,891 German
printings), with TCGTracking switched on: a confirmed product for 90.5 % of the English and 94.0 % of the German printings (verified alone 89.5 %
and 93.1 %); before phase 5, 81.1 % and 87.6 % (the older mapping of this fork: 55.8 % and 58.9 %). Checks that do
not use the method being checked: CardTrader's links agree with `exact` links in 99.9 % of 26,289 cases; in
6,817 pairs of versions whose US prices differ at least threefold, the Cardmarket prices of cross-referenced products
point the same way in 99.63 % (95 % interval 99.46–99.75 %; part of the rest are real market differences); 26 of 26
links checked by hand by another project were right. Elimination agreed in 92 % of 111 such pairs (cheap Speed Duel
cards dominate), which is why it is only `inferred`. Older printings (until 2010) reach 80 % in English: the 25th
anniversary reprints carry the same number and rarity as the originals, so the product cannot be told from the
printing alone. Choose it in the price review.

## Pricing modes

Every value has a certainty. The mode (Settings → Data sources, `pricing_mode` in `config.json`) decides what the
totals contain; the rest is always shown next to them:

- **strict**: verified and recorded by hand;
- **balanced** (default): also inferred;
- **estimated**: also estimated.

The optional fallback price for cards without a price (off by default, €0.02) is never part of a total, never counts
as priced and never replaces a known price. Unknown is never 0, in totals, lists, the advisor and the generator: within
a budget a card without a known price is not suggested unless "include unknown prices" is chosen.

## Price review

`/prices/review` lists owned printings whose value is not verified, the most valuable first, with every possible
product and its value and CardTrader's conflicting claim. Confirm the shown product, choose another, mark it wrong,
or confirm several reviewed rows with a single product at once. Every decision is a stated link: in the history and
undone there or with `DELETE /api/v1/prices/links`.

## Coverage report

`python -m src.tools.price_coverage [--collections] [--json]` in the installation folder prints coverage by language,
rarity and certainty, and with `--collections` the share of owned copies and printings. It reads `data/` and writes
nothing; only numbers are printed.

## Performance

Measured on 22 December 2026 with a real catalog (14,239 English and 14,156 German cards) and every source:
- **First collection, one job at a time.** Cardmarket, rates, TCGplayer products (662 sets), TCGplayer prices,
  TCGTracking (623 sets at one request per second, about 12 minutes) and values: about 35 minutes. The server
  process peaked at 1.4 GB during upstream's price collection and settled at about 660 MB.
- **Values job.** 5.6 s and about 400 MB in a process of its own. The cross references add about 2 MB and no
  measurable time.
- **Weekly TCGTracking run.** Only sets whose products changed are asked again.
- **Lists and totals.** They read one indexed bulk file, built once per version, so a collection page no longer
  costs a file read per card.
- **Card screen.** The price panel and the list of printings load off the event loop.

The card page links to the printing at Cardmarket. A page typed in for the printing (`cardmarket_url`) comes first, then
its one certain product. If it is not certain, the page offers the possible versions with their prices, and the right one
can be kept, which is the same as `PUT /prices/links`. Without any product it is a search for name and code. The app
itself never opens these addresses. They are made in one place, `src/services/market_links.py`.

German, French and other printings use the price of the printing with the same number. Cardmarket has no price per
language, and one page for all languages of a European print, so `-DE003` and `-G003` lead to the page of `-EN003`. An old
code without letters (North America), `-AE` (Asia), `-KR` and `-JP` are other prints: they take over the price if nothing
better is known, but such a page is only offered to look at (`same_print` in `src/services/art_sources.py`).

## Where it is shown

Lists, decks and charts take their price from `updates.shown_prices` (`src/services/shown_price.py`), so they never
disagree with the page of a card. As long as no market prices were collected, and for a printing that is newer than the
last calculation, it gives the recorded price. A deck counts the cheapest printing that has a value; a mere offer counts
only if no printing has one.

## API

| Call | Answer |
| --- | --- |
| `GET /prices/value?item=&day=` | One value with range, state, sources and notes |
| `GET /prices/history?item=&from=&to=&max_points=` | The chart: combined line, averages before the first day, US prices in dollars and converted, recorded prices. Days without a price are left out, never filled in |
| `GET`, `PUT`, `DELETE /prices/links` | The products behind an item, and its page at Cardmarket |
| `GET /prices/current`, `/prices/current/{version}` | Today's values of the whole catalog in one file, in whole cents |
| `GET /collections/{file}/value-history` | One total per day: copies, value, lowest and highest possible value, copies without a price, and the value by mark (`kinds`) and by state |

An item is `card:<card id>/<variant id>` or `sealed:cm-<Cardmarket product number>`.

The total of a day is written after the prices came in, and again when a collection changes on the same day (at most
once an hour). After that day it never changes. A copy with only a cheapest offer counts with it, as an uncertain one, as
in the lists; the file keeps these offers apart (`unpriced_offers`). Days on which the app did not run are missing. The totals of a deleted
collection are kept in the file under `closed` and never mix with a new collection of the same name.

`collection_totals.json` and `recorded_links.json` cannot be built again. If one of them cannot be read, nothing is
written to it: calls that need it answer 503, the job shows the reason, and a damaged file is also copied aside.

## Sealed products of a set

The values job also works out which of Cardmarket's sealed products belong to which set (`src/services/set_products.py`,
kept in `links.json.gz`). A wrong product under a set is worse than a missing one, so a part of a name is never enough:

- **By name:** all words of the product's name, without those of the packaging ("Booster Box", "Case"), are the name of
  exactly one set, and the cards that Cardmarket files with it do not contradict.
- **By cards:** those cards belong to one set only, and the names agree or at least 15 cards are the same.

A product of "Alpha Set: Special Edition" is also shown under "Alpha Set" if both have the same code. Asian editions,
opened products, value boxes, tickets and lots are left out.

The names are part of the catalog the browser keeps, so the page of a set can lay the products out at once. Their prices
follow in an answer of their own.

## Files in `data/prices/`

| File | Can be built again |
| --- | --- |
| `raw/` (one file per day) | no, a missed day is gone |
| `collection_totals.json` | no |
| `recorded_links.json` | no, somebody stated them |
| `rates.json` | the last 90 days |
| `series/` (the same prices by product, for charts), `links.json.gz`, `current.json.gz` | yes, from the ones above; `series/` only while no daily files were removed |

### Space

About 1.5 MB of daily files a day (0.55 GB a year) and up to 0.35 GB a year for the charts. `GET /api/v1/updates/prices`
shows what is used, what removing files would free (`thinning.frees_bytes`) and what would be lost.

All daily files are kept unless you set `thin_prices_after_days` (at least 90). Then the job "Remove old daily price
files" goes through the months that are older and keeps one file of each month. A file is removed only after every price
in it was read back from `series/` and found equal. What is lost: the columns no chart uses (Cardmarket: foil prices and
the average of one day; TCGplayer: middle, highest and direct price) and the possibility to build those months again if
`series/` is damaged.

A backup contains the daily files, the rates, the totals, the stated links and those months of `series/` that cannot be
built again. Links and current values are built after a restore. Restoring keeps what was recorded since: daily files,
rates, thinned months and totals by day (for the same day the backup counts), and of two stated links for one printing the
later one. The report of the restore lists the links that differ from the backup as `kept_links`.

All of it stays in your installation. Do not publish it.

## Pricing mode and fallback price (fork)

Every value says how sure its Cardmarket product is: verified, recorded by hand, inferred (concluded from the prices
or as the one version left) or estimated (several possible products, a converted dollar price). The values come from
the one rule above and do not change. Settings → Prices (`/api/v1/settings/pricing`) decides which of them the sums of
the app count (`src/services/value_rule.py`; the browser's `ValueSum`):

* strict: verified and recorded by hand;
* balanced (default): also inferred;
* estimated: also estimated.

What a sum leaves out is named beside it, never counted as 0. The fallback price (off by default) counts each copy
without any price at a fixed amount, shown as uncertain. The daily totals of the history are kept as upstream stores
them; the mode applies to the sums the pages show.

The card page says under "Prices today" how sure a printing's price is (`/api/v1/prices/certainty`), and Money →
Price review (`/api/v1/prices/review`) lists owned printings whose product is not verified, the most valuable first,
to confirm a product, choose another, or mark it wrong. Each decision is a stated link, in the history.
