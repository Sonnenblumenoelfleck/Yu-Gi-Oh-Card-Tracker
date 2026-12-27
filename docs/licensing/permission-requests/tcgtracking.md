# TCGTracking (Open TCG API)

| | |
| --- | --- |
| Recipient | TCGTracking LLC, operator of <https://openapi.tcgtracking.com/> |
| Verified contact | Contact form <https://tcgtracking.com/contact.php>; choose **"Developer Request"**. The Terms (<https://tcgtracking.com/terms.php>, last updated 15 Dec 2026, section 9) name it as "Online Support". No email address is published. Postal address in the Terms: TCGTracking LLC, PO Box 50957, Greenwood, SC 29649. |
| Recommended channel | Contact form, type "Developer Request" |
| Status | Not sent. No permission given. In the fork, the source is **off by default** (opt-in); this is not permission either. |

## What we found (27 Dec 2026)

- The API page says: "Free, open access - no API key needed", and recommends "Cache static product data locally (7+
  days)". Its footer says: "Data from TCGPlayer, Manapool (Magic), & CardTrader".
- The Terms do not mention the Open TCG API, caching or reuse of its data. Section 5 says: "All software, website
  content, designs, and branding on TCGTracking.com are the property of TCGTracking LLC or its licensors and may not be
  copied, modified, or redistributed without prior written permission."
- Whether API responses count as "website content" under section 5 is not clear. That is why we ask.

## What the fork does

- **Downloading:** the Yu-Gi-Oh! category's set list and, per set, its products with the Cardmarket product number that
  CardTrader links to each TCGplayer product. No key, with conditional requests (ETag) and a User-Agent naming the fork.
- **Automated updates:** weekly. Only sets whose products changed are asked again, a few dozen requests a run. The
  owner must switch the source on.
- **Local caching:** `data/sources/tcgtracking_links.json.gz`. For each set, rows of (TCGplayer id, Cardmarket id,
  number, rarity). Never committed.
- **Processing:** this is one piece of evidence for which Cardmarket product a printing is. It counts only where
  Cardmarket's own list agrees. Prices are not taken from TCGTracking.
- **Displaying:** the user may see that "CardTrader links this printing to the product" as the reason for a match, and
  a conflict, in a price review.
- **Redistribution:** none. Affiliate links are not used or shown.

Code: [cross_references.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/cross_references.py),
[market_links.py](https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/market_links.py).

## Permissions needed

1. That an open-source application may **download** from the Open TCG API at run time and **cache** the product
   mappings locally.
2. That it may **update** weekly by itself, with the request volume above.
3. That it may **process** the mappings as evidence and **display** the derived match and its reason to the user.
4. That the code may be **distributed** as part of an MIT-licensed open-source application, which many people
   install. Each installation would download for itself.
5. Whether the CardTrader-derived links may be used under TCGTracking's permission, or whether CardTrader must agree
   as well (request 5).
6. **Attribution** wanted, and any limits on request rate.

Not asked: redistribution of the data.

## Features that become eligible for upstream

- **B — prices per printing:** the CardTrader cross-reference as one more piece of evidence when a Cardmarket
  product is matched to a printing. Without it, the other evidence still works, and B is already prepared without it.
- **C — price review:** showing where CardTrader's link contradicts Cardmarket's list. Without it, C is offered
  without that column.

## Rights TCGTracking cannot grant

The mappings come from TCGplayer and CardTrader (as its footer says). TCGTracking can only grant what it holds itself,
or what those companies allow it to pass on. Card data is © Konami.

## Message (contact form, "Developer Request")

**Subject:** Open TCG API: permission for use in an open-source collection tracker

> Hello,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker (MIT licence):
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
>
> The fork can read the Open TCG API (openapi.tcgtracking.com) for the Yu-Gi-Oh! category, but only after the user
> switches it on. It reads the set list and, per set, the products with the Cardmarket product number from CardTrader.
> The app uses that number only as one piece of evidence for which Cardmarket product a printing is, and only where
> Cardmarket's own list agrees. It takes no prices from you and shows no affiliate links.
>
> - **Download:** from each user's own installation, without a key, with ETag and a User-Agent naming the project.
> - **Automated updates:** weekly. Only changed sets are asked again, a few dozen requests a run.
> - **Local caching:** the mappings are kept in the user's local data folder.
> - **Display:** the user may see "CardTrader links this printing to the product" as the reason for a match.
> - **No redistribution:** the data is never committed to a repository, included in a release or served to others.
>
> Your Terms (section 5) do not mention the API, so I would like to ask before offering this to the original project:
>
> 1. May an open-source application download, cache, update weekly, process and display the data this way?
> 2. May the integration be distributed as part of an MIT-licensed application that anyone can install, each
>    installation downloading for itself?
> 3. Are the CardTrader links yours to permit, or should I also ask CardTrader?
> 4. Do you want attribution, and are there rate limits we should respect?
>
> The integration code is here:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/cross_references.py
>
> If you would rather it were not used this way, I will keep it switched off and out of the original project. Thank
> you for making the API available.
