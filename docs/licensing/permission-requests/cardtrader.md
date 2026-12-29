# CardTrader (only if needed)

| | |
| --- | --- |
| Recipient | CardTrader (cardtrader.com), source of the Cardmarket product numbers that TCGTracking publishes |
| When to send | **Only if** TCGTracking answers that the CardTrader links are not theirs to permit, or does not answer. If TCGTracking's permission covers them, this request is not needed. |
| Verified contact | **Not verified.** On 27 Dec 2026, cardtrader.com refused automated reading of its API documentation, terms and contact page (HTTP 403), and <https://github.com/CardTrader> has no public repositories or contact. Please open <https://www.cardtrader.com> in a browser yourself and use the contact or support page linked there. Check also whether their API terms already cover this use. |
| Recommended channel | The contact or support form on cardtrader.com (to be confirmed by you in the browser) |
| Status | Waiting: send only after TCGTracking has answered (or if it does not answer). See [Request-log.md](../Request-log.md). No permission given. |

## What the software does (checked against release/2026-12-complete, f22be9ee)

The software never contacts CardTrader. It reads CardTrader's links between TCGplayer products and Cardmarket product
numbers **as TCGTracking publishes them**, and only on servers whose owner switched that source on. It does not use
CardTrader's prices, listings or accounts. For each of the following, `tcgtracking.md` has the details:

- **Downloading and caching on each self-hosted server:** weekly, a few dozen requests to TCGTracking a run.
- **Display to authorized users:** the accounts of that server may see the reason for a match, "CardTrader links this
  printing to the product", and in a price review the products CardTrader names where Cardmarket's list contradicts
  it.
- **REST and MCP:** these reasons per printing through the server's REST API and the MCP tool `prices_value`. No route
  returns the whole mapping.
- **Multiplayer duels:** not used.
- **Private and public installations:** as for every other source, a server may be private or publicly reachable.
- **Whole-server backups:** the mapping is left out of backup files.
- **Redistribution of the complete dataset:** none by the project.

## Permissions needed

1. Use of CardTrader's links between TCGplayer products and Cardmarket product numbers, when they come through
   TCGTracking: downloaded to and cached on each self-hosted server, updated weekly, processed as evidence, and
   **displayed** to that server's authorized users as the reason for a match, also through its REST API and MCP.
2. Whether this also holds for a **publicly accessible** server.
3. That the integration may be **distributed** as part of an MIT-licensed open-source application. Each installation
   would fetch the data itself, and the project would never redistribute it.
4. **Attribution** wanted.

## Features that become eligible for upstream

As for TCGTracking: the cross-reference evidence in **B** and the conflict column in **C**.

## Rights CardTrader cannot grant

Cardmarket's and TCGplayer's own product numbers and data stay theirs. Card data is © Konami.

## Message

**Subject:** Use of your Cardmarket product links (via TCGTracking) in a self-hosted, open-source collection tracker

> Hello,
>
> I maintain a fork of OpenYuGi, an open-source Yu-Gi-Oh! collection tracker (MIT licence):
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
> (original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).
>
> OpenYuGi is a self-hosted web application. Whoever installs it runs a server, which can have several accounts.
> TCGTracking's open API (openapi.tcgtracking.com) publishes, for each TCGplayer product, the Cardmarket product
> number that CardTrader links to it, and says this data comes from you. If a server's owner switches this on (it
> is off by default), the fork uses these links as one piece of evidence for which Cardmarket product a card
> printing is, and only where Cardmarket's own list agrees. It does not contact CardTrader and does not use your
> prices, listings or accounts.
>
> - **Download and caching:** each server fetches the links from TCGTracking weekly and keeps them locally.
> - **Display:** the people with an account on that server may see "CardTrader links this printing to the product"
>   as the reason for a match, and where your link contradicts Cardmarket's list. They can also read this per
>   printing through the server's REST API and an optional MCP server for AI assistants. No route returns the whole
>   mapping.
> - **Private and public servers:** each owner decides whether their server is used only privately or is reachable
>   from the internet; the software allows both.
> - **No redistribution by the project:** the data is not included in the repository, releases or images, and the
>   project does not run a server that offers it.
>
> May a self-hosted, open-source application use your links this way, also on a publicly accessible server? May the
> integration be part of the MIT-licensed original project? Would you like attribution?
>
> The integration code is here:
> https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/cross_references.py
>
> If you would rather it were not used, I will keep it switched off and out of the original project. Thank you.
