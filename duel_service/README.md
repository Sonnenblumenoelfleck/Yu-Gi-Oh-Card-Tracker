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
python -m duel_service.card_facts --out data/advisor/card_facts.json [--if-bundle-changed]
```

`card_facts` writes static card facts for the Deck Advisor (setcodes, CardScripts `listed_names` /
`listed_series`, named materials, declared categories). It scans scripts as text and never runs them.

Build requirements: `git` and a C++17 compiler (`apt install git g++ python3-venv`). A system `meson` >= 1.3 and
`ninja` are used when present; otherwise (Debian 12 ships meson 1.0.1, which ygopro-core's build rejects) the
tool installs meson and ninja with pip into the private environment `data/duel/.buildtools`. Verified on
Debian 12.12 / Python 3.11 / g++ 12.2: build in about 30 s, all real-engine tests pass.

The worker protocol is documented in `docs/DuelProtocol.md`.
