# PR 1: Prices — evidence-based printing links, certainty and a price review

Branch `contrib/printing-prices`, based on upstream `2d29e78`. 26 files, +1,871 / −116, 4 commits. No new dependency.

## Motivation

Cardmarket's product list names the card but not the rarity, so a card with several versions in a set stays
"unconfirmed" unless the prices prove an order. Example: VASM-EN004/DE004 *Mementotlan Dark Blade*, with Super Rare
on product 744245 (trend about €0.20) and Collector's Rare on product 744305 (trend about €31). The card screen also
showed YGOPRODeck's card-level prices (the cheapest printing) next to "Set Price $0.00", which reads as if they
belonged to the printing.

## What it does

- **Cross references from TCGTracking** (opt-in, off by default until its operator's terms are clarified). A new weekly source, TCGTracking's open API: no key, ETag, one request per
  second, only sets whose products changed. It gives CardTrader's Cardmarket number for every TCGplayer product
  (`src/services/cross_references.py`, source `tcgtracking`, job `links_tcgtracking`).
- **Linking rules** (`market_links`):
  - a cross reference counts only where Cardmarket's own list has that product for this card in this set; the rest
    are kept as conflicts;
  - two versions named for one product stay open;
  - the last version left is linked by elimination;
  - a stated link always counts more than a price order;
  - a set without a fitting expansion takes the one where CardTrader puts nearly all of its cards (at least 3 cards
    and 90 %);
  - TCGplayer's differing rarity names are matched one to one only.
- **Certainty for every value:** verified, manual, inferred, estimated or unknown. New marks `cross_reference` and
  `by_elimination`; rule `combined-4`, links version 2.
- **Card screen.**
  - The price panel shows certainty, the method in words, the product numbers, and every Cardmarket figure (trend,
    lowest offer, averages) with its date.
  - TCGplayer prices are shown per edition in USD and marked as the English printing for other languages; a
    conversion is shown only for comparison, with rate and date.
  - Card-level prices are kept apart, and there are no $0.00 placeholders.
  - Available Sets shows a value and a status per printing.
- **Lists.** With the day's values, an unknown price is "–" and sorts last, never 0. Without a price book the old
  order applies unchanged.
- **Price review** (`/prices/review`). Owned printings that are not verified, the most valuable first, with every
  candidate product and CardTrader's conflicting claim. Confirm, choose another product, block, or confirm several
  at once. Every decision is a stated link: audited and undoable, also through the API.
- **Coverage report.** `python -m src.tools.price_coverage` is read-only.
- **Statements across languages.** A stated link holds for the same number in other languages, unless two
  statements disagree. A link can be blocked.

## Measurements (Cardmarket list of 22 December 2026)

| | English printings (46,093) | German printings (39,891) |
| --- | --- | --- |
| Confirmed product before | 81.1 % | 87.6 % |
| Confirmed product with this PR | **90.5 %** | **94.0 %** |
| of which verified | 89.5 % | 93.1 % |

Precision was checked with methods that do not use the linking method itself:
- cross references agree with `exact` links in 99.9 % of 26,289 cases;
- in 6,817 version pairs whose US prices differ at least threefold, Cardmarket's prices point the same way in
  99.63 % (95 % interval 99.46–99.75 %; part of the rest are real market differences);
- 26 of 26 links that another project checked by hand are right.

Elimination agreed in only 92 % of 111 such pairs, which is why it is "inferred". Older printings stay lower (80 %
until 2010), because the 25th anniversary reprints share number and rarity with the originals.

## Tests

- Unit: the full suite passes (3,245 tests at the time of preparing). New:
  - `test_market_links_evidence.py` (VASM, MP25, LD10 shapes, conflicts, aliases, voted expansions);
  - `test_cross_references.py` (incremental refresh, last good copy, shrink, switch);
  - `test_price_evidence_values.py` (values, certainty, blocks, review, list prices, coverage report, API undo).
- All data in the tests is invented: no Cardmarket data in the repository.
- Browser: 23/23 against this branch in a Debian 12 container with a real price book built by the scheduler. It
  covers VASM-DE004 Collector's Rare → product 744305, the switch to Super Rare, Available Sets, and the review.

## Performance

- Values job: 5.6 s and about 400 MB in its own process; the cross references add about 2 MB.
- First TCGTracking run: about 680 requests, roughly 12 minutes. Weekly runs ask only for changed sets.
- Lists read one indexed bulk file per version instead of a file per card.

## Migration

None needed. On the first values run after the upgrade the links are rebuilt (links version 2) and values carry
the new marks. The bulk file schema is unchanged; new marks were appended.

## Security and licensing

- Requests go through `SourceClient` (allowed host, pause, honest User-Agent, switch `updates.sources.tcgtracking`).
- TCGTracking publishes **no terms of use**. The source is therefore **opt-in**: off on every installation until the owner
  switches it on in Settings, and an earlier implicit activation does not count. Without it the confirmed share stays
  at the previous level (81.1 % / 87.6 %); with it, 90.5 % / 94.0 %. A permission request to the operator is drafted.
- No data is redistributed.

## Known limitations

See "Coverage" above. TCGplayer prices are of English printings. A CardTrader link is evidence, not proof: about 690
contradict Cardmarket's list and are listed in the review instead of being used.
