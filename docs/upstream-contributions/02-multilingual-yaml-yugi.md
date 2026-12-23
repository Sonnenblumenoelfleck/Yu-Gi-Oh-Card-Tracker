# PR 2: Localized databases from YAML Yugi, kept current by the update scheduler

Branch `contrib/multilingual-yaml-yugi`, based on upstream `2d29e78`. 24 files, +2,950 / −21. No new dependency.

## Motivation

YGOPRODeck's German, French, Italian and Portuguese databases lack many genuine localized printings: LD10-DE019
*Vulkanischer Soldat* is missing, and so is the whole German LD10 list. They also miss some cards. YAML Yugi publishes
names, texts and printings per language with Konami IDs.

## What it does

- **YAML Yugi reader** (`src/services/multisource/`). The 110 MB file is checked and reduced to a compact file in a
  separate process. The merge resolves identities by Konami ID and English name, applies region rules per language,
  and writes merge reports.
- **Supplements on every catalog change.** `CardDatabaseUpdater.supplement` is the post-merge hook of `ygo_service`:
  every catalog download and raw refresh adds the localized printings and cards. `apply_supplements` adds them
  without downloading YGOPRODeck again. A download that would shrink a database by more than 20 % is refused.
- **Scheduler job.** The job `yaml_yugi` downloads through `SourceClient` (new source `yaml_yugi`: allowed host, 2 s
  pause, honest User-Agent, switch, ETag). It follows the `catalog` switch. The hook only reads the local copy and
  never the network.
- **Data model.** Card fields `name_en`, `konami_id`, `alt_ids` and `source`; printing fields `source` and
  `print_language`. All optional, so old databases still load.
- **Search.** Konami IDs and alternative passwords; English names in every language; card text in Bulk Add, Browse
  Sets and the scanner's manual search.
- The reviewed automatic catalog updates never remove a printing, and the one-time overlay migration does not treat
  supplements as local edits (tests included).

## Tests

- Unit: the full suite passes (3,247 at the time of preparing). New or changed:
  - `test_localized_data.py`: conditional download, a check before the swap, a refused file keeps the old one, the
    hook never uses the network, the switch, absolute paths;
  - `test_localized_merge.py`;
  - `test_multilang_search_and_migration.py`;
  - `test_upstream_integration.py` (overlay migration).
- Real file in a Debian 12 container, 2 CPUs and 4 GB, with a database created by upstream:
  - the first run added 47 cards and 1,104 printings to English;
  - the second request answered 304;
  - peak 709 MB.

## Migration

None. The first run downloads about 110 MB once. Afterwards only a conditional request is made daily.

## Security and licensing

- YAML Yugi's pipeline is AGPL-3.0; card texts are © Konami et al. Nothing is redistributed: the file is downloaded
  at run time into `data/`.
- Requests go through `SourceClient`.

## Known limitations

- The reduction to a compact file runs in a child process and needs about 1 GB there for a moment.
- Unresolved YAML Yugi IDs (11 cards, 68 printings at the time) are reported, not guessed.
