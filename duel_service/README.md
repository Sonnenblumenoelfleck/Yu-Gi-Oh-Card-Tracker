# OpenYuGi duel service

A standalone host process for the [Project Ignis](https://github.com/ProjectIgnis) duel engine
(`ocgcore`), used by OpenYuGi for automated duels.

**License: GNU Affero General Public License v3.0 or later** (see `LICENSE` in this directory).
The rest of the OpenYuGi repository keeps its MIT license; see `docs/DuelEngine-Licensing.md` for
how the two parts relate and for the open licensing questions of the combined application.

## Components (downloaded and built at install time, never committed)

| Component | Source | License |
|---|---|---|
| ygopro-core (`ocgcore`) | https://github.com/edo9300/ygopro-core | AGPL-3.0-or-later (contains MIT-licensed code from Fluorohydride/ygopro-core) |
| Lua 5.4 (engine submodule) | bundled with ygopro-core | MIT |
| CardScripts | https://github.com/ProjectIgnis/CardScripts | AGPL-3.0-or-later |
| BabelCDB card databases | https://github.com/ProjectIgnis/BabelCDB | no license stated; downloaded for local use only, never redistributed |
| strings.conf | https://github.com/ProjectIgnis/Distribution | AGPL-3.0 |

The exact commits are pinned in `resources.py` (`PINNED`) and recorded in each bundle's
`manifest.json`. Every bundle also keeps the exact engine source it was built from in
`src/ygopro-core/`, so the corresponding source of the running engine is always available.

## Usage

```bash
python -m duel_service.resources install          # pinned, tested versions
python -m duel_service.resources install --latest # newest upstream, validated before activation
python -m duel_service.resources status | verify | rollback | prune | coverage
python -m duel_service.worker --bundle data/duel/bundles/<id>
```

Build requirements: `git`, `meson`, `ninja`, a C++17 compiler (`apt install git meson ninja-build g++`).

The worker protocol is documented in `docs/DuelProtocol.md`.
