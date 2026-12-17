"""Multi-source data integration for OpenYuGi.

This package contains the source-agnostic building blocks used to keep the
local card databases and Cardmarket pricing data up to date automatically:

* :mod:`downloader` – conditional, validated, atomic downloads with
  last-known-good preservation.
* :mod:`state` – persisted per-source status (last success/attempt, errors,
  statistics) surfaced in the web interface.
* :mod:`yaml_yugi` – YAML Yugi bulk card data (localized names, texts and
  set codes).
* :mod:`localized_merge` – deterministic, idempotent merging of YAML Yugi
  printings into the YGOPRODeck based card databases.
"""
