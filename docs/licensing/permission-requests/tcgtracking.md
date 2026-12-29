# TCGTracking (Open TCG API)

| | |
| --- | --- |
| Recipient | TCGTracking LLC, operator of <https://openapi.tcgtracking.com/> |
| Verified contact | Contact form <https://tcgtracking.com/contact.php>; choose **"Developer Request"**. The Terms (<https://tcgtracking.com/terms.php>, last updated 15 Dec 2026, section 9) name it as "Online Support". No email address is published. Postal address in the Terms: TCGTracking LLC, PO Box 50957, Greenwood, SC 29649. |
| Recommended channel | Contact form, type "Developer Request" |
| Status | Not submitted: needs the contact form in a browser, which Claude Code cannot use. Manual steps in [Request-log.md](../Request-log.md). No permission given. |

## What we found (27 Dec 2026)

- The API page says: "Free, open access - no API key needed", and recommends "Cache static product data locally (7+
  days)". Its footer says: "Data from TCGPlayer, Manapool (Magic), & CardTrader".
- The Terms do not mention the Open TCG API, caching or reuse of its data. Section 5 says: "All software, website
  content, designs, and branding on TCGTracking.com are the property of TCGTracking LLC or its licensors and may not be
  copied, modified, or redistributed without prior written permission." Whether API responses are "website content"
  is not clear, which is why we ask.

## What the software does (checked against release/2026-12-complete, f22be9ee)

- **Downloading and caching on a self-hosted server:** only after the server's owner switches the source on (opt-in).
  The server reads the Yu-Gi-Oh! category's set list and, per set, its products with the Cardmarket product number
  that CardTrader links to each TCGplayer product. No key; requests use ETag and the fork's User-Agent. They are
  cached in `data/sources/tcgtracking_links.json.gz`: per set, rows of (TCGplayer id, Cardmarket id, number, rarity).
- **Automated updates:** once switched on, weekly by itself. Only sets whose products changed are asked again, a few
  dozen requests a run. `OPENYUGI_AUTO_UPDATES=off` stops it, as does switching the source off.
- **Processing:** this is one piece of evidence for which Cardmarket product a printing is. It counts only where
  Cardmarket's own list agrees. Prices are not taken from TCGTracking.
- **Display to authorized users:** accounts on that server may see the reason for a match, "CardTrader links this
  printing to the product, and Cardmarket lists it for this card and set". In the price review they see which
  products CardTrader names where Cardmarket's list contradicts it. Affiliate links are not used or shown.
- **Multiplayer duels:** not used.
- **REST and MCP:** the same reasons through `GET /api/v1/prices/value` (also the MCP tool `prices_value`). The price
  review conflicts through `GET /api/v1/prices/review`. A single row is never the whole mapping table, and no route
  returns the table.
- **Private and public installations:** each owner decides whether their server is used only privately or is
  reachable from the internet; the software allows both. On a reachable server, anyone with an account has the access
  above.
- **Whole-server backups:** the cached mapping (`data/sources/`) is left out of backup files. Restoring a backup keeps
  the copy the server already has.
- **Redistribution of the complete dataset:** the project never redistributes the mapping in the repository, releases
  or images, and does not intend to.
- **Distributing the integration:** the code is public in the fork, and would be offered to the original project (MIT).

Code: [cross_references.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/cross_references.py),
[market_links.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/market_links.py),
[routes_price_review.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/api/routes_price_review.py).

## Permissions needed

1. **Download** from the Open TCG API to each self-hosted server that switches the source on, and **cache** the
   product mappings there.
2. **Update** weekly by itself, with the request volume above.
3. **Process** the mappings as evidence, and **display** the derived match, its reason and conflicts to the
   authorized users of that server, also through its REST API and MCP.
4. Whether 1–3 also hold for a **publicly accessible** server.
5. That the code may be **distributed** as part of an MIT-licensed open-source application that anyone can install,
   each installation downloading for itself.
6. Whether the CardTrader-derived links may be used under TCGTracking's permission, or whether CardTrader must agree
   as well (request 5).
7. **Attribution** wanted, and any limits on request rate.

Not asked: redistribution of the complete dataset by the project.

## Features that become eligible for upstream

- **B — prices per printing:** the CardTrader cross-reference as one more piece of evidence when a Cardmarket product
  is matched to a printing. Without it, the other evidence still works, and B is prepared without it.
- **C — price review:** the column that shows where CardTrader's link contradicts Cardmarket's list. Without it, C is
  offered without that column.

## Rights TCGTracking cannot grant

The mappings come from TCGplayer and CardTrader, as its footer says. TCGTracking can only grant what it holds itself,
or what those companies allow it to pass on. Card data is © Konami.

## Message (contact form, "Developer Request")

Narrowed on 29 Dec 2026 after reviewing the API page, the Terms and the Disclaimer (see [Request-log.md](../Request-log.md),
section 4).

**Subject:** Open TCG API: showing CardTrader's Cardmarket IDs in an open-source app

> Hi,
>
> I maintain a fork of OpenYuGi, an open-source, self-hosted Yu-Gi-Oh! collection tracker (MIT): https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
>
> If a server's owner switches it on, the app reads your Open TCG API for Yu-Gi-Oh! once a week (set list and per-set products, with ETag, no key), as your API page describes. It uses the CardTrader Cardmarket ID only as one piece of evidence for which Cardmarket product a printing is, and only where Cardmarket's own list agrees. No prices from you, no affiliate links. The people using that server may see "CardTrader links this printing to the product" as the reason for a match, or a conflict in a price review, also through the app's API.
>
> Your API page covers fetching and caching, but your Terms (section 5) say content may not be copied or redistributed without permission, and they don't mention the API. So two questions:
>
> 1. Is it fine to show these derived links to an app's users like this?
> 2. Is the CardTrader data yours to allow this for, or should I ask CardTrader as well?
>
> Happy to add attribution if you'd like. Code: https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/cross_references.py
>
> Thanks!
