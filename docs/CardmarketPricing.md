# Cardmarket pricing and collection valuation

> **Since phase 5 every value comes from the price book** ([Prices.md](Prices.md)): one value with its certainty for
> all screens, totals, the advisor and the generator. What follows describes the older mapping of this fork. It is
> only used when the price book has no values yet (first start, automatic updates off). Its manual mappings and
> blocks were carried over once into stated links of the price book (`data/prices/recorded_links.json`); the old file
> stays unchanged, and new mappings from the dialog go to both. The old "ambiguous" status no longer hides a value
> found by the price book (VASM-DE004 Collector's Rare was shown as "Ambiguous Cardmarket product").

## Data

OpenYuGi uses the two public Cardmarket bulk downloads for Yu-Gi-Oh! (game 3).
No Cardmarket account, API key or page scraping is required:

| File | Content |
|---|---|
| `products_singles_3.json` | ~88,000 single products: `idProduct`, `name`, `idExpansion`, `idMetacard`, `dateAdded` – **no set code, no rarity, no expansion name** |
| `price_guide_3.json` | ~91,000 entries per `idProduct`: `trend`, `low`, `avg`, `avg1`, `avg7`, `avg30` (EUR) |

Both are downloaded conditionally (ETag/Last-Modified), schema- and
size-validated, and only then replace the cached copies. Prices are kept in a
compact binary table (`price_guide_3.json.table`).

**Prices are reference market prices per Cardmarket product.** Cardmarket's
public guide does not separate language, condition or edition; OpenYuGi does
not pretend otherwise. A German and an English copy of the same printing get
the same reference price.

## Investigation: is there an authoritative printing → product mapping?

Checked in December 2026; none provides product-level links:

| Source | Finding |
|---|---|
| YGOJSON (iconmaster5326) | Schemas for cards/sets/printings contain YGOPRODeck and Yugipedia IDs only – no Cardmarket or TCGplayer IDs. Last release April 2026. |
| YAML Yugi | No Cardmarket references (repository code search: 0 hits). |
| Cardmarket S3 | Only the two files above are public; bucket listing denied; no expansion metadata file. |
| YGOPRODeck `urls=yes` | One **card-level** Cardmarket URL per card, pointing at an arbitrary product of that card – for Volcanic Trooper the OCG *Duelist Pack: Duelists of Explosion V1 Super Rare*, not LD10. Unusable as a price mapping, but its slug carries Cardmarket's official **expansion name**, used as verification evidence (below). |
| YGOPRODeck printings | No product IDs; `set_price` is a TCGplayer-based USD figure. |
| Existing OpenYuGi data | `ApiCardSet.cardmarket_url` (manual, slug only, no ID) and `cardmarket_product_id` (pins – honoured). |

## Mapping strategy (strict, default)

A **printing slot** is `card identity | set prefix | set number | rarity`
(language independent: `LD10-DE019` and `LD10-EN019` Ultra Rare share it).
Card identity is the Konami database ID where known.

1. **Metacard → card**: all product names of a metacard must resolve to exactly
   one card identity (normalized English name; `""A""` escaping and
   `(Skill)` suffixes handled). Name collisions stay unresolved.
2. **Expansion → set**: score = (card-list Jaccard + slot-structure fit) / 2;
   only mutual best matches are linked.
3. **Reprints**: if several expansions have (nearly) the same card list as a
   set (≥ 90 % Jaccard – 25th Anniversary and other reprint runs), the set is
   *contested* and not priced – unless exactly one of those expansions carries
   the set's official Cardmarket name (from the card-level URLs). Official
   names that contradict a structural match veto it.
4. **Product → printing**: only when the card has exactly one product **and**
   one printing slot in the linked pair.

Never used: cheapest/most expensive/earliest candidate (`earliest` is an
explicit, unverified opt-in), other rarities, other expansions, OCG products for
TCG printings, interchangeable artworks, name-only matching.

Regression fixture: LD10-EN019 / LD10-DE019 *Volcanic Trooper* Ultra Rare →
product **725364** (expansion 5338). Expansion 5361 (OCG Duelist Pack with three
Volcanic Trooper products) is rejected.

## Coverage (measured 2026-12-17/18, strict policy)

Three different numbers – do not mix them up:

| Metric | Definition | Value |
|---|---|---|
| **Product mapping coverage** | English printing slots with a verified product | 25,309 / 44,131 = **57.35 %** (expansions: 478 mapped, 151 of them confirmed by Cardmarket's official name) |
| **Price availability** | mapped slots whose product has a value for the metric | trend: 25,237 / 25,309 = **99.72 %** of mapped slots = **57.19 %** of all slots (low: 99.68 %, avg30: 99.72 %) |
| **Collection pricing coverage** | share of *your* cards (by quantity) with a price | per collection on the dashboard, collection page and in *Settings → Data sources* |

A mapped product without a value for the selected metric is still unpriced.

Unresolved printing slots by reason:

| Reason | Slots | Resolution |
|---|---:|---|
| multiple rarities of the card in one expansion | 8,933 | catalog has no rarity → manual assignment |
| reprint runs with identical card lists | 6,602 | print run not identifiable from collection data → manual assignment, or opt-in `earliest` |
| set has no Cardmarket expansion association | 1,059 | promos/sets not sold or named differently → manual |
| several products for one printing (alt art / print variants) | 928 | manual |
| ambiguous expansion match | 896 | manual |
| more printings than products | 324 | manual |
| card name unresolved (tokens, Rush, name variants) | 72 | manual |
| missing product in a mapped expansion | 8 | manual |

Categories from the investigation that need no separate handling: alternative
passwords and historical German codes (`LOB-G001`) are resolved through card
identity and language-independent slots; products without market prices are
the "no market data" status (72 mapped slots for trend).

The 90–95 % target is **not achievable automatically** without violating the
accuracy rules: the dominant categories need information (rarity per product,
print run per copy) that no available machine-readable source contains.

## Manual product assignment

*DB Editor → Cardmarket Mapping* lists printings (default: unresolved printings
you own) with their status: automatic (structural), automatic (confirmed by
official expansion name), manually verified, blocked, unresolved + reason. For
a printing it shows every Cardmarket product of the card with expansion,
matched set and status, date added, current trend/low/avg30, a product link and
a Cardmarket search link. Actions: *Use this product*, *Remove manual mapping*,
*Mark automatic mapping as wrong* (block), *Refresh prices*. A compact form is
also available under *Settings → Manual Cardmarket product mapping*.

Manual mappings are stored in `data/prices/cardmarket_overrides.json` with
product, expansion, card id, set code, rarity, variant id, note, source and
verification time. They are applied after every automatic rebuild, so they
survive database updates, price updates and restarts, can never be overwritten
automatically, and take effect immediately (the automatic candidate is kept for
comparison). Every change is backed up to `data/backups/cardmarket_overrides/`
(newest 20) and can be restored in Settings. A pinned
`ApiCardSet.cardmarket_product_id` in a database is honoured as well.

## Collection valuation

`value = Σ quantity × price(exact printing)` with price resolution:

1. pinned / manual product, 2. verified automatic mapping, 3. a legacy price
imported earlier for exactly this `variant_id`.

Each owned printing is classified as **known**, **stale** (price guide older
than `pricing_stale_days`, legacy imports older than 14 days), **ambiguous
product**, **no market data** (mapped, but no value for the metric) or
**unknown** (no mapping). Only known and stale prices are summed; stale ones are
flagged.

**A missing price is not a value of €0.** Unpriced cards are counted and shown
separately (dashboard: *Known Market Value* with coverage, *Unpriced Cards*,
*Stale Prices*, *Pricing Coverage*). The old hard-coded €0.02 fallback was
removed.

### Optional fallback price for unpriced cards

*Settings → Data sources & automatic updates*: **Use fallback price for unpriced
cards** (`use_unpriced_card_fallback`, default `false`) and **Fallback price per
card (€)** (`unpriced_card_fallback_price`, default `0.02`; must be a finite
amount ≥ 0, the input is disabled while the toggle is off).

* Off (default): unpriced cards contribute nothing; only known market prices
  are summed.
* On: every unpriced card (unknown, ambiguous product, no market data) adds the
  fallback price × quantity to a separate **Estimated Fallback Value**. Cards
  with a market price keep it – even if it is below the fallback.
* Fallback-valued cards still count as **unpriced**; pricing coverage is never
  increased by the fallback, and ambiguous/unresolved mappings stay classified
  as such.
* The fallback is never written to any price file; as soon as a real price is
  available (price update or manual mapping) it replaces the estimate
  automatically.
* Dashboard: *Known Market Value*, *Estimated Fallback Value*, *Combined
  Collection Value*, *Unpriced Cards*, *Pricing Coverage*. Collection page:
  *Known Market Value* plus *Incl. Fallback Estimate*.
* Daily snapshots store known value, fallback value, combined value and the
  fallback configuration in effect at the time; changing the settings later
  does not alter existing snapshots.

The value is recalculated on every page load and live on the dashboard and collection page
(5-second check) when prices or mappings change – adding/removing cards,
changing quantities or variants, importing collections, price updates, metric
changes, fallback settings and mapping corrections are reflected without restarting the server.

Each price update stores one snapshot per collection and day in
`data/prices/valuation_history.json` (value, stale value, priced/total quantity,
coverage, metric, price date; 2-year retention). The dashboard charts value and
coverage together. Owned printings' prices are also appended to the existing
per-variant price history (`daily_card_pricing.json`) used by the card charts.
