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

## Source

| Source | Used for | Licence / terms |
|---|---|---|
| YAML Yugi (`https://dawnbrandbots.github.io/yaml-yugi/cards.json`) | localized names and texts, genuine localized set codes and rarities, Konami IDs | Pipeline code AGPL-3.0; card texts © Studio Dice/SHUEISHA, TV TOKYO, KONAMI. Downloaded at run time into the local, git-ignored `data/`, **never redistributed**. |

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

## Updates

- The update scheduler's job `yaml_yugi` (see [Updates.md](Updates.md)) asks once a day, through `SourceClient`
  (allowed host, pauses, honest User-Agent, switch `updates.sources.yaml_yugi`) and with `If-None-Match`, so an
  unchanged file is not downloaded again. It follows the `catalog` switch like the other catalog jobs.
- A new file (about 110 MB) is checked in a separate Python process before it replaces the last good copy, and reduced
  there to a compact file of the fields the merge needs. The server never parses the full file.
- After a new file the localized printings and cards are added to every language database (`apply_supplements`),
  without downloading YGOPRODeck again.
- Every catalog download and raw refresh adds them as well (the post-merge hook). The hook only reads the local copy
  and never asks the network.
- A download that would shrink a database by more than 20 % is refused and the existing database is kept.
- The reviewed automatic catalog updates never remove a printing, so the added printings stay. The one-time overlay
  migration (#591) does not treat them as local edits.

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

## Files

`data/sources/yaml_yugi/cards.json` (+ `.meta.json`, compact `cards.compact.json`), `data/sources/state.json`,
`data/sources/merge_reports.json`. All of them can be deleted; they are downloaded or built again.
