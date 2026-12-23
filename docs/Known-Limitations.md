# Known limitations

Status 22 December 2026, for the consolidated fork (main = `feature/multi-source-database-and-pricing`).

## Prices

- **Cardmarket values are per product.** They do not tell languages, conditions or editions apart. A German
  first-edition Mint copy gets the same reference value as an English played one. No adjustment is invented.
- **Coverage is not complete.** The share of printings with a confirmed product is 90.5 % in English and 94.0 % in
  German, and 89.5 % / 93.1 % counting verified links only.
  - The gap is mostly printings whose product cannot be told from number and rarity. The 25th anniversary reprints
    of LOB, MRD, PSV, DCR and others share both with the originals; older English printings reach only 80 %.
  - Printings with no Cardmarket product make up the rest: Duel Terminal, tournament and demo packs.
  - Such printings show the range of the possible products and count the lowest. Choose the right product in the
    price review.
- **Inferred links are less certain than verified ones.**
  - Elimination agreed with independent price evidence in 92 % of 111 checked pairs, and links by price order are
    wrong about 1 time in 80.
  - Both are "inferred", and Strict mode leaves them out.
- **The precision estimate has limits.**
  - The precision of verified cross references (at least 99.46 % in the price-consistency check, 95 % interval) was
    measured with prices as an independent signal, plus 26 of 26 links that were checked by hand elsewhere.
  - A larger hand-checked sample would narrow the interval.
- **TCGplayer prices are of English printings.** For other languages they are shown, marked as such, and never added
  to euro values.
- **CardTrader links are someone else's data.** About 690 of them contradict Cardmarket's own list and are left
  out; they are listed in the price review. TCGTracking publishes no terms of use, so it is off unless the owner switches it on; without it the confirmed share is
  about 81 % (English) and 88 % (German) (see
  [Licensing-Audit.md](Licensing-Audit.md)).
- **The first price collection takes time and memory.** It takes about 35 minutes, and upstream's price collection
  briefly needs about 1.4 GB in the server process. Until it has run, the screens use the older mapping and say so.

## Deck Advisor and Deck Generator

- **Scores are heuristics.** Scores, coherence measures and engine-measured opening lines describe how well cards
  fit together. They do **not** establish competitive play strength. Engine-measured strength of generated decks was
  not significantly better than the first generator version; only coherence was.
- **Self-restrictions are missed.** The static conflict model does not see cards such as Pot of Duality ("you cannot
  Special Summon this turn").
- **One latency check was flaky.** The advisor's "latency after an edit" check in the browser suite used to fail in
  about 60 % of runs, because of contention with the Deck Builder's save. Since the change "one recomputation after
  adding several copies" it passed in 4 of 4 runs on 22 December 2026. That is too few runs to call it fixed.

## Duel engine

- **Optional, and needs build tools.** It needs git, meson, ninja and a C++ compiler for its one-time build. Without
  it, the duel tabs say so and everything else works.
- **Deployment licensing.** A deployment with the duel feature is offered under AGPL terms as a whole; see
  [Licensing-Audit.md](Licensing-Audit.md). Open questions there need a human decision.

## Platforms

- **Windows and macOS were not tested.** Tested: Linux (Manjaro, Python 3.14 tools with the app's Python 3.11 venv)
  and Debian 12 with Python 3.11 in a container limited to 2 CPUs and 4 GB, for a fresh installation, an upgrade from
  upstream data and the documented upgrade from `12e7c1d`. Upstream's CI builds Windows and macOS packages, but they
  were not run for this release. The duel engine build is documented for Debian only.
- **NiceGUI logs one harmless message on fast navigation.** When pages are switched within a second, NiceGUI can log
  "JavaScript did not respond within 1.0 s". It has no effect.
