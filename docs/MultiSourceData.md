# Multi-source card database

This fork extends OpenYuGi's card databases (YGOPRODeck) with genuine localized
printings and cards from **YAML Yugi**, keeps them up to date automatically and
never loses supplemented or manually corrected data during updates.

## Why

YGOPRODeck's localized endpoints (`?language=de|fr|it|pt`) translate names and
texts but list only **English printings** (`LD10-EN019`), and cards without a
YGOPRODeck translation are missing completely. Measured on 2026-12-17:

| Language | YGOPRODeck cards | YGOPRODeck printings | Localized printing codes |
|---|---:|---:|---|
| EN | 14,178 | 45,048 | – |
| DE | 11,611 | 39,906 | none (all `-EN`) |

Example: *Vulkanischer Soldat* (Volcanic Trooper, password 22411609) did not
exist in the German database at all, and `LD10-DE019` was unknown.

### Result (production data, YGOPRODeck and YAML Yugi of 2026-12-17)

| Language | Cards before → after | Printings before → after | Added cards | Added printings | Unresolved identifiers | Identity conflicts | Unresolved printings |
|---|---|---|---:|---:|---:|---:|---:|
| EN | 14,193 → 14,239 | 45,214 → 46,335 | 46 | 1,121 | 11 | 0 | 68 |
| DE | 11,611 → 14,156 | 39,905 → 80,625 | 2,545 | 40,720 | 9 | 0 | 30 |
| FR | 11,586 → 14,134 | 39,866 → 80,223 | 2,548 | 40,357 | 9 | 0 | 30 |
| IT | 11,538 → 14,086 | 39,815 → 80,169 | 2,548 | 40,354 | 9 | 0 | 31 |
| PT | 10,770 → 13,459 | 38,366 → 69,732 | 2,689 | 31,366 | 9 | 5 | 30 |

("before" = the database after the regular YGOPRODeck refresh of the same run,
i.e. before YAML Yugi; the English baseline file had 14,178 cards / 45,048
printings – YGOPRODeck itself had grown by 15 cards in the meantime.) German LD10:
62/62 genuine `LD10-DE…` codes. Unresolved identifiers are prerelease cards
without password and Konami ID; unresolved printings are almost entirely
preliminary codes (`MZMC-DE0??`), plus one printing without rarity and one
foreign-region code. The 5 Portuguese conflicts are YGOPRODeck PT entries whose
alt-art IDs point at different Konami cards – reported and skipped. 7 cards per
language have localized printings but no translation yet (skipped). A second
update adds 0 cards / 0 printings and produces byte-identical files.

## Sources

| Source | Used for | URL | Licence / terms |
|---|---|---|---|
| YGOPRODeck API v7 | card metadata, types, stats, archetypes, images, English printings, Konami IDs (`misc=yes`), card-level Cardmarket link (`urls=yes`) | `https://db.ygoprodeck.com/api/v7/cardinfo.php` | Free API; cache data locally, do not exceed 20 requests/s. OpenYuGi downloads each language at most once per configured interval (default daily). |
| YAML Yugi | localized names/texts, genuine localized set codes, rarities, Konami IDs, fake passwords | `https://dawnbrandbots.github.io/yaml-yugi/cards.json` | The aggregated data is not part of YAML Yugi's AGPL-3.0 pipeline code, and its maintainer allows all downstream clients to use it ([#436](https://github.com/DawnbrandBots/yaml-yugi/issues/436), [#450](https://github.com/DawnbrandBots/yaml-yugi/issues/450)); OpenYuGi uses only the data, none of the pipeline code. Card texts © Studio Dice/SHUEISHA, TV TOKYO, KONAMI (not covered by that answer). Credited in Settings → About, without implying endorsement or support. Downloaded at runtime into the local `data/` directory, **never redistributed** by this repository. |
| Cardmarket bulk files | product catalog and price guide (see [CardmarketPricing.md](CardmarketPricing.md)) | `downloads.s3.cardmarket.com/productCatalog/...` | Public downloads published by Cardmarket; used locally for personal valuation, never redistributed. |

No data files from these sources are committed to the repository; `data/` is
git-ignored.

## Supported languages

English, German, French, Italian and Portuguese (`en`, `de`, `fr`, `it`, `pt`).
Accepted printing regions per language (no blind `EN`→`DE` rewriting):

| Language | Region codes accepted |
|---|---|
| en | `EN`, `E`, `AE`, `A`, no region (`SDY-006`), any code that is not another language's region |
| de | `DE`, `G` (legacy, e.g. `LOB-G020`) |
| fr | `FR`, `F`, `C` (legacy French-Canadian, `LDD-C014`) |
| it | `IT`, `I` |
| pt | `PT`, `P` |

Adding a language = one entry in `SUPPORTED_LANGUAGES` and `LANGUAGE_REGION_CODES`
(`src/services/multisource/yaml_yugi.py`).

## Update pipeline

```
Settings / DB editor / scheduler
        │
DataUpdateManager (one job at a time: in-process lock + data/.update.lock)
        │  spawns
update worker process (python -m src.services.update_worker)
        │
  YugiohService.fetch_card_database(lang)
    1. download YGOPRODeck (timeout, retries, misc=yes&urls=yes for EN)
    2. shrink guard (reject truncated responses)
    3. regular merge with the local database (keeps local printings/cards)
    4. post-merge hook: CardDatabaseUpdater.supplement(lang)
         - YAML Yugi: conditional download -> validation in a child process
           -> compact cache (data/sources/yaml_yugi/cards.compact.json)
         - LocalizedDatabaseMerger
    5. backup of the previous file (data/backups/card_db, newest 3)
    6. atomic replacement of data/db/card_db[_lang].json
        │
server reloads databases, mapping, prices and source state
```

Every step that can fail leaves the last-known-good files in place: downloads
are validated before replacing cached copies, a failed YGOPRODeck download
aborts before anything is written, an unreachable YAML Yugi falls back to its
cached copy, and a crashed worker cannot leave a half-written database
(replacement is atomic and happens last).

### Worker process

Parsing the API responses needs several hundred MB temporarily; CPython keeps
most of that heap after the objects are freed. Measured in-process, the server
stayed at ~1.0–1.1 GB after one update. Update jobs therefore run in a
short-lived child interpreter; the server holds the lock, streams progress,
reloads the written files and stays small. Frozen (PyInstaller) builds, or
`OPENYUGI_UPDATE_IN_PROCESS=1`, run the jobs in-process instead. Cancelling a
job (e.g. server shutdown) kills its worker.

## Identity resolution (YAML Yugi card → OpenYuGi card id)

1. Printed password (numeric, so leading zeros such as `00473469` are handled),
   also matched against YGOPRODeck alt-art image IDs.
2. Konami database ID, verified against YGOPRODeck `misc_info.konami_id`.
   Localized YGOPRODeck entries inherit the Konami ID of the English entry with
   the same ID/alt-art ID (YGOPRODeck sometimes uses the alt-art password as
   main ID, e.g. Cyber Dragon Infinity 10443958 vs printed 10443957).
3. YGOPRODeck "fake password" for cards without a printed password
   (Egyptian Gods, …).
4. Existing local entry first (collections reference its ID), then the English
   reference. If the identifiers point to different cards, the entry is
   reported as an **identity conflict** and skipped – never guessed.
5. Cards unknown to YGOPRODeck keep their printed password as ID; cards without
   any password get the deterministic synthetic ID `1_000_000_000 + konami_id`.
6. Cards created earlier by the Yugipedia importer (random IDs 900,000,000+)
   are recognised by exact normalized name, so no duplicate is created.

## Merge rules

* Existing entries are never changed or removed: names, texts, manual set
  corrections, custom variants, artwork IDs, `cardmarket_url`, pinned
  `cardmarket_product_id`. Only *missing* identifiers (`konami_id`, `name_en`,
  `alt_ids`) are filled.
* New printings get `variant_id = generate_variant_id(card, set_code, rarity,
  image_id)` – the same ID the UI already generated for collection entries
  created with the old EN→DE code transformation, so **existing collection
  references start resolving to real printings** without changing collections.
* The artwork of a new localized printing is taken from the English printing
  with the same set number and rarity; otherwise the card's default artwork.
* Excluded and reported: preliminary codes (`MZMC-DE0??`), codes of another
  region, printings without rarity, untranslated cards, unofficial translations
  (opt-in via `allow_unofficial_translations`).
* Rarity spellings are canonicalized (`UR` → `Ultra Rare`, `PLatinum Secret
  Rare` → `Platinum Secret Rare`). *Quarter Century Secret Rare* printings are
  imported even though YGOPRODeck provides an empty rarity abbreviation.
* New cards with an English YGOPRODeck entry copy its technical metadata (type,
  attribute, stats, images, archetype); localized name/text come from YAML
  Yugi. Cards without YGOPRODeck entry are built from YAML Yugi metadata with
  YGOPRODeck type strings learned from the English database; no images.
* The merge is deterministic and idempotent: repeated updates add nothing and
  produce identical results.

Each printing records `source` (`ygoprodeck`, `yaml_yugi`) and
`print_language`; each card records `source`, `konami_id`, `name_en`, `alt_ids`
and the YGOPRODeck card-level `cardmarket_ref_url`. Older databases without
these fields load unchanged.

## Search

All search boxes (quick jump, Bulk Add library and collection, Browse Sets set
detail, collection, deck builder, storage, DB editor, scanner list) match:
localized and English names (accent/punctuation-insensitive), passwords with or
without leading zeros, alt-art/beta/fake passwords, Konami IDs and set codes.
`LD10-DE019` selects exactly the German printing; `LD10-EN019` the English one.

## Automatic updates

The scheduler starts with the application, needs no browser client and checks
every 15 minutes whether a source is due (defaults: card databases daily, YAML
Yugi daily, Cardmarket catalog and price guide daily). Languages updated
automatically: English, the UI language and every language with an existing
database file. Configuration: *Settings → Data sources & automatic updates*
(stored in `config.json`).

| Setting (`config.json`) | Default | Meaning |
|---|---|---|
| `auto_update_enabled` | `true` | background updates on/off |
| `auto_update_db_hours` | 24 | YGOPRODeck interval |
| `auto_update_yaml_yugi_hours` | 24 | YAML Yugi interval |
| `auto_update_prices_hours` | 24 | Cardmarket interval |
| `source_yaml_yugi_enabled` | `true` | use YAML Yugi supplements |
| `pricing_metric` | `trend` | `trend`, `low`, `avg`, `avg1`, `avg7`, `avg30` |
| `pricing_metric_fallback` | `false` | use another metric if the chosen one is missing |
| `pricing_stale_days` | 3 | prices older than this are flagged stale |
| `cardmarket_reprint_policy` | `skip` | `earliest` = opt-in, unverified heuristic for reprint expansions |

| Environment variable | Effect |
|---|---|
| `OPENYUGI_HOST`, `OPENYUGI_PORT`, `OPENYUGI_SHOW_BROWSER` | server address / disable browser auto-open (service use) |
| `OPENYUGI_DISABLE_SCHEDULER=1` | no background updates |
| `OPENYUGI_SCHEDULER_DELAY`, `OPENYUGI_SCHEDULER_TICK` | first-check delay / check interval in seconds |
| `OPENYUGI_UPDATE_IN_PROCESS=1` | run update jobs inside the server process |

## Files

| Path | Content |
|---|---|
| `data/db/card_db[_lang].json` | card databases |
| `data/backups/card_db/` | previous database files (newest 3 per language) |
| `data/sources/state.json` | per-source status shown in Settings |
| `data/sources/merge_reports.json` | last merge report per language incl. unresolved samples |
| `data/sources/yaml_yugi/` | YAML Yugi bulk file, metadata (ETag), compact cache |
| `data/sources/cardmarket/` | Cardmarket catalog, price guide, binary price cache |
| `data/prices/` | mapping, manual mappings, legacy prices, valuation history |
| `data/backups/cardmarket_overrides/` | manual mapping backups (newest 20) |

`python -m src.tools.validate_data` checks all of these read-only (counts,
duplicate printings, unresolved collection references, unreadable files).
