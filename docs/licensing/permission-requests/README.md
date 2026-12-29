# Permission requests

**Status (29 Dec 2026):** 1, 2 and 6 were submitted as GitHub issues; 1 (YAML Yugi) and 2 (YGOJSON) are answered and
resolved within the maintainers' answers, 6 is open; 3 and 4 wait for the owner to send them
by hand (Discord, contact form); 5 waits for TCGTracking's answer. What was sent and every answer:
[../Request-log.md](../Request-log.md).

Prepared on 27 December 2026, and revised the same day against the consolidated release
(`release/2026-12-complete`, f22be9ee), for the owner of the fork. **No permission has been granted.** Until a written answer allows a use, the features that depend on it stay in the
fork and are not offered upstream ([Upstream-contributions.md](../Upstream-contributions.md)).

This is a technical description of what the software does with each resource. It is not legal advice.

Fork: <https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker>. The consolidated release holds every
integration named below: <https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/tree/release/2026-12-complete>.
Original project (MIT): <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker>.

| # | File | Recipient | Channel | Needed for |
| --- | --- | --- | --- | --- |
| 1 | [yaml-yugi.md](yaml-yugi.md) | DawnbrandBots (YAML Yugi) | GitHub issue | A: card texts in more languages |
| 2 | [ygojson.md](ygojson.md) | iconmaster5326 (YGOJSON) | GitHub issue | I: historical card pools (release dates per region) |
| 3 | [project-ignis.md](project-ignis.md) | Project Ignis (BabelCDB, LFLists) | Discord (as their READMEs ask) | duel engine, engine facts for the advisor, historical ban lists |
| 4 | [tcgtracking.md](tcgtracking.md) | TCGTracking LLC | contact form | B/C: one piece of evidence for which Cardmarket product a printing is |
| 5 | [cardtrader.md](cardtrader.md) | CardTrader | only if TCGTracking's answer requires it | as 4 |
| 6 | [upstream-agpl-acceptance.md](upstream-agpl-acceptance.md) | DJ-Cat-N-Cheese (original project) | GitHub issue | any contribution that integrates an AGPL component (the duel engine) |

## What OpenYuGi is, for these requests

OpenYuGi is a **self-hosted web application**. Whoever installs it runs a server, on a home server, a NAS or a
rented machine, and people use it in a browser, also from other devices. In the consolidated release:

- A server can have **several accounts**. The owner makes them, invites people, or opens registration, which is off
  by default.
- **Multiplayer duels:** an account can invite another person to a duel room by link. That person can take part as a
  **guest without an account**.
- **REST API and MCP:** accounts can make API keys (`read`, `write`, `admin`). An optional MCP server lets an AI
  assistant use the REST API with such a key.
- Each owner decides whether a server is used **privately** (by one person or a household, for example) or is
  **publicly reachable** on the internet. The software allows both, including open registration and duel rooms whose
  link is shared publicly. The project does not run a public instance.

## Terms used in every request

| Term | Meaning here |
| --- | --- |
| Downloading and caching on a self-hosted server | Each server fetches the data from the provider itself and keeps it, or a reduced extract, in its own `data/` folder. Requests carry the User-Agent `OpenYuGi/1.0 (+fork URL)`; where a request says so, they are also conditional. Nothing is fetched from a server run by the project. |
| Automated updates | The server fetches again on a schedule. Each request gives the default and how to switch it off. `OPENYUGI_AUTO_UPDATES=off` stops every automatic request. |
| Processing | The server parses, reduces and merges the data. |
| Display to authorized users | People signed in to that server see individual card information (a card, a search result, a list) in their browser. |
| Display in multiplayer duels | Both players of a duel see the cards in play, including a guest without an account who joined through the room's link. |
| REST and MCP access | Anyone with an account and an API key of sufficient scope can read the same information as the pages. Some routes return a whole table at once; each request says which. |
| Private installation | A server used only by its owner and the people they give an account. |
| Publicly accessible installation | A server its owner exposes to the internet. These requests ask whether that is allowed as well, and the answer may differ. |
| Redistribution of complete datasets | Passing on the provider's dataset as a whole: in the repository, in release archives or container images, or as a download offered by the project. **The project does not do this and does not intend to.** Within a server, authorized users can still reach the information through the application, and the requests say where that comes close to a whole dataset. |
| Distributing the integration | Publishing the source code that downloads and processes the data, as part of an open-source application: the fork, and the original project if accepted. |
| Whole-server backups | An administrator of a server can download a backup of that server. The requests say whether it contains the data. It stays the owner's; the project never receives or publishes it. |

## Rights nobody here can grant

- **Konami** (and Studio Dice/SHUEISHA, TV TOKYO) holds the rights in card names, texts and artwork. No data project
  can license those, and none of these requests claims more than the recipient's own rights.
- **Yugipedia** content is CC BY-SA. YGOJSON and YAML Yugi draw on it in part, and they cannot waive its attribution
  and share-alike terms.
- **TCGplayer, CardTrader, Manapool**: TCGTracking names them as its data sources. TCGTracking cannot grant rights
  that those companies hold.
- **AGPL-3.0 obligations** of ygopro-core (edo9300), CardScripts and Distribution (Project Ignis) apply as written,
  also to network use (§13). No permission is needed to use them under the AGPL, and none can remove its conditions.

## Not covered by these six requests

The fork also uses sources that the original project uses: the YGOPRODeck API and pictures, Yugipedia,
artworks.ygoresources.com, the Cardmarket price files, TCGCSV, the ECB exchange rates and yugioh-card.com. **That the
original project uses them does not establish permission for the fork's use**, and their terms were not reviewed for
this set of requests. Two of these uses go beyond the original's. The fork has multiplayer duels with guests, and guests without an
account see card pictures from the server's YGOPRODeck picture cache (`/api/v1/duel-public/rooms/{code}/cards/{card}`, only cards the guest may see).
The fork also shows prices per account. Checking these sources' terms against the fork's multi-user, multiplayer, REST and MCP use
is an open item. These six requests do not cover it.

ygopro-core, CardScripts and Distribution are used under the AGPL, so no permission is asked of their authors. Bringing
them into the original project needs the maintainer's acceptance (request 6). WindBot was looked at and is not used.
