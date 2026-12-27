# Permission requests (prepared, not sent)

Prepared on 27 December 2026 for the owner of the fork to send by hand. **None of them has been sent, and no
permission has been granted.** Until a written answer allows a use, the features that depend on it stay in the fork
and are not offered upstream (`docs/licensing/Upstream-contributions.md`).

This is a technical description of what the fork does with each resource. It is not legal advice.

Fork: <https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker> (branch `release/2026-12-complete` holds every
integration named below). Original project (MIT): <https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker>.

| # | File | Recipient | Channel | Needed for |
| --- | --- | --- | --- | --- |
| 1 | [yaml-yugi.md](yaml-yugi.md) | DawnbrandBots (YAML Yugi) | GitHub issue | A: card texts in more languages |
| 2 | [ygojson.md](ygojson.md) | iconmaster5326 (YGOJSON) | GitHub issue | I: historical card pools (release dates per region) |
| 3 | [project-ignis.md](project-ignis.md) | Project Ignis (BabelCDB, LFLists) | Discord (as their READMEs ask) | duel engine, engine facts for the advisor, historical ban lists |
| 4 | [tcgtracking.md](tcgtracking.md) | TCGTracking LLC | contact form | B/C: one piece of evidence for which Cardmarket product a printing is |
| 5 | [cardtrader.md](cardtrader.md) | CardTrader | only if TCGTracking's answer requires it | as 4 |
| 6 | [upstream-agpl-acceptance.md](upstream-agpl-acceptance.md) | DJ-Cat-N-Cheese (original project) | GitHub issue | any contribution that integrates an AGPL component (the duel engine) |

## Terms used in every request

| Term | Meaning here |
| --- | --- |
| Downloading | Each installation fetches the data from the provider's own server, with an identifying User-Agent (`OpenYuGi/1.0 (+fork URL)`) and conditional requests (`If-None-Match` / `If-Modified-Since`). |
| Local caching | The installation keeps a copy, or a reduced extract, in its own `data/` folder, which is never committed to a repository. |
| Automated updates | The installation fetches again on a schedule (the interval is given in each request); the owner can switch it off. |
| Processing | The data is parsed, reduced and merged with other data on the user's machine. |
| Displaying | The user of that installation sees the data, or values derived from it, in the app. |
| Redistribution | Passing the data itself on to others: in the repository, in release archives, or from a server. **The fork does not do this**, and no request asks for it unless it says so. |
| Distributing the integration | Publishing the source code that downloads and processes the data, as part of an open-source application (the fork; upstream, if accepted). |

## Rights nobody here can grant

- **Konami** (and Studio Dice/SHUEISHA, TV TOKYO) holds the rights in card names, texts and artwork. No data project
  can license those. The original project already shows card data from YGOPRODeck; these requests do not change that
  position, and none of them claims more.
- **Yugipedia** content is CC BY-SA. YGOJSON and YAML Yugi draw on it in part, and they cannot waive its attribution
  and share-alike terms.
- **TCGplayer, CardTrader, Manapool**: TCGTracking names them as its data sources. TCGTracking cannot grant rights
  that those companies hold.
- **AGPL-3.0 obligations** of ygopro-core (edo9300), CardScripts and Distribution (Project Ignis) apply as written.
  No permission is needed to use them under the AGPL, and none can remove its conditions.

## No request needed

| Resource | Why |
| --- | --- |
| YGOPRODeck API and pictures, Yugipedia, artworks.ygoresources.com, Cardmarket price files, TCGCSV, ECB rates, yugioh-card.com | Already used by the original project in the same way; the fork adds no new use. |
| ygopro-core (edo9300), CardScripts, Distribution `strings.conf` | AGPL-3.0: used under its terms (`docs/DuelEngine-Licensing.md`). Integration upstream needs the original project's acceptance (request 6), not the authors' permission. |
| WindBot | Looked at only; not used. |
