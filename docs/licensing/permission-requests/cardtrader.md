# CardTrader (only if needed)

| | |
| --- | --- |
| Recipient | CardTrader (cardtrader.com), source of the Cardmarket product numbers that TCGTracking publishes |
| When to send | **Only if** TCGTracking answers that the CardTrader links are not theirs to permit, or does not answer. If TCGTracking's permission covers them, this request is not needed. |
| Verified contact | **Not verified.** On 27 Dec 2026, cardtrader.com refused automated reading of its API documentation, terms and contact page (HTTP 403), and <https://github.com/CardTrader> has no public repositories or contact. Please open <https://www.cardtrader.com> in a browser yourself and use the contact or support page linked there. Check also whether their API terms already cover this use. |
| Recommended channel | The contact or support form on cardtrader.com (to be confirmed by you in the browser) |
| Status | Not sent. No permission given. |

## What the fork does

The fork does not contact CardTrader. It reads CardTrader's links between TCGplayer products and Cardmarket product
numbers **as published by TCGTracking**. For everything else (download, caching, updates, processing, display, no
redistribution) see `tcgtracking.md`. CardTrader's prices, listings and accounts are not used.

## Permissions needed

1. That the links between TCGplayer products and Cardmarket product numbers that CardTrader keeps may be **used**,
   when they come through TCGTracking's Open TCG API: downloaded, cached locally, updated weekly, processed as evidence,
   and **displayed** as the reason for a match ("CardTrader links this printing to the product").
2. That the integration may be **distributed** as part of an MIT-licensed open-source application. Each installation
   would fetch the data itself, and the data would never be redistributed.
3. **Attribution** wanted.

## Features that become eligible for upstream

As for TCGTracking: the cross-reference evidence in **B** and the conflict column in **C**.

## Rights CardTrader cannot grant

Cardmarket's and TCGplayer's own product numbers and data stay theirs. Card data is © Konami.

## Message

**Subject:** Use of your Cardmarket product links (via TCGTracking) in an open-source collection tracker

> Hello,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker (MIT licence):
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
>
> TCGTracking's open API (openapi.tcgtracking.com) publishes, for each TCGplayer product, the Cardmarket product
> number that CardTrader links to it. TCGTracking says this data comes from you, so I would like to ask you too. The
> fork can use these links, but only after the user switches this on, and only as one piece of evidence for which
> Cardmarket product a card printing is. It uses a link only where Cardmarket's own list agrees. It does not contact
> CardTrader directly and does not use your prices, listings or accounts.
>
> - **Download:** each user's installation fetches the data from TCGTracking, weekly, a few dozen requests a run.
> - **Local caching:** the links are kept in the user's local data folder.
> - **Display:** the user may see "CardTrader links this printing to the product" as the reason for a match.
> - **No redistribution:** the data is never committed to a repository, included in a release or served to others.
>
> May an open-source application use your links this way, and may the integration be part of the MIT-licensed
> original project? Would you like attribution?
>
> The integration code is here:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/main/src/services/cross_references.py
>
> If you would rather it were not used, I will keep it switched off and out of the original project. Thank you.
