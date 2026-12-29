Hello,

my fork (https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker) has an optional duel engine:
edo9300's ygopro-core with Project Ignis' CardScripts, both AGPL-3.0. Before preparing any pull request for it, I
would like to know whether you would accept an AGPL component in OpenYuGi at all, and on which terms. I saw that
#636 ended with removing Ultralytics (2c23d4ca), so "no" is a perfectly fine answer.

**How it is built in the fork**

- The engine runs only in a separate process, `duel_service/`. That folder is our own code, licensed
  AGPL-3.0-or-later. The web server never loads the engine; they talk over a small documented protocol.
- Nothing is downloaded unless the server's owner installs the engine. Installing fetches and builds pinned commits.
  Updates fetch the current upstream state, either by hand or automatically every 7 or 30 days if the owner enables
  it (off by default). Each update is checked with a test duel, and the previous version is kept for a rollback.
- Nothing from the engine is committed or included in release archives. Frozen builds would not contain it.
- OpenYuGi is a self-hosted web app with several accounts, and duel rooms can be joined by guests through a link.
  We therefore treat the AGPL's network clause (§13) as applicable. Every user, guests included, is shown the exact
  source and commits at `/duel/licenses` without signing in. This is our own reading and has not been reviewed by a
  lawyer, so I do not claim that it settles every AGPL question.
- The engine is also reachable through the REST API and an MCP tool for simulations.
- The MIT licence of the existing code stays as it is.

The fork's notes on this, including the conservative reading that an installation with the engine may be one AGPL
work as a whole, are here:
https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/docs/DuelEngine-Licensing.md

The card databases (Project Ignis' BabelCDB) state no licence. I am asking Project Ignis separately, and would not
submit anything that depends on them without their answer.

If you would rather keep OpenYuGi free of AGPL components, the engine stays in my fork, and I will only offer
engine-free parts. Thank you!
