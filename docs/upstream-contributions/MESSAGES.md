# Drafted messages (not sent)

Drafts for the fork owner to review, edit and send. Nothing here has been sent.

---

## 1. To the operator of TCGTracking: permission for automatic use of the open API

**Subject:** Permission request: weekly use of the TCGTracking Open API in an open-source collection tracker

Hello,

I maintain a fork of OpenYuGi, an open-source, self-hosted Yu-Gi-Oh! collection tracker (MIT licence,
https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker). Each installation runs privately for one owner.

Cardmarket's product list does not say which product is which rarity of a card. Your Open API includes, for each
TCGplayer product, the Cardmarket product number from CardTrader. Our app uses that as one piece of evidence: it
only counts where Cardmarket's own list agrees. With it, about 90 % instead of 81 % of English printings can be
matched to the right product.

I could not find terms of use for the API, so the feature is **off by default** and each owner has to switch it on.
Before we recommend it, I would like your permission. This is how the app uses the API:

- **Endpoints:** `GET /v1/2/sets`, then `GET /v1/2/sets/{id}/cards` only for sets whose `products_modified` changed.
  Pricing endpoints are not used.
- **Frequency:** once a week per installation. The first run is about 680 requests at one request per second
  (about 12 minutes); later runs ask only for changed sets.
- **Politeness:**
  - an honest User-Agent naming the app and its repository;
  - conditional requests (ETag) for the set list;
  - back-off on errors and on HTTP 429/5xx;
  - the owner can switch it off at any time.
- **Data handling:**
  - only the TCGplayer product ID, the Cardmarket ID, the number and the rarity are kept, locally;
  - nothing is redistributed, shown publicly or sold;
  - no affiliate links are removed or replaced, because the app does not display your links at all.

Questions:
1. May self-hosted installations of this open-source app use the API in this way?
2. Do you prefer a different frequency, a bulk endpoint, an attribution text, or a specific User-Agent?
3. Is there anything about the CardTrader-derived Cardmarket IDs we should not do?

If you prefer that we don't use the API, we will remove the source. Thank you for providing it.

Best regards,
[name]

---

## 2. To the OpenYuGi maintainer: the optional duel engine and its licence

**Subject:** Optional automated duels for OpenYuGi: process-separated AGPL component — would you accept it, or prefer an add-on?

Hi,

before offering the automated-duel feature from my fork, I'd like to ask how you want to handle its licence. Your
project is MIT, and the feature necessarily uses AGPL-licensed code. Here is how it is built and what that means, as
far as I understand it (this is not legal advice).

**Architecture**

- `duel_service/` is a separate Python package under **AGPL-3.0-or-later**, with its own `LICENSE`. It loads Project
  Ignis' engine (`ocgcore`, AGPL) as a shared library and runs CardScripts (AGPL).
- It runs in its **own process**. The app starts it with `python -m duel_service.worker` and talks to it through a
  line-based JSON protocol on stdin/stdout (`docs/DuelProtocol.md`).
- The MIT application (`src/services/duel`, `src/ui/duel_*`) **imports no AGPL code**.
- The engine is **not shipped**. On request (Settings → Duel Engine) a pinned engine commit, the CardScripts and the
  card database are downloaded and built on the user's machine, and the exact source stays next to the build.
- **Without the engine everything else works.** The duel tabs then say how to install it. The Deck Advisor and
  Generator use the engine only if it is present.

**Licence consequences**

- *Confirmed:*
  - MIT code may be combined with AGPL code, because MIT is compatible with the AGPL;
  - every file keeps its notice;
  - the AGPL parts must be passed on with their complete corresponding source;
  - under AGPL §13, someone who modifies the AGPL part and lets others use it over a network must offer them the
    modified source. A public page `/duel/licenses` already names the exact commits and links the source.
- *Not settled by the architecture:* separate processes keep the boundary visible, but do not by themselves decide
  whether app and engine are two programs or one work based on AGPL code. They are made for each other and shipped
  together. In the strict reading, whoever passes on OpenYuGi **including** the duel feature must offer that whole
  under AGPL-compatible terms. That is possible because MIT is compatible, but it is a change in what recipients can
  do with that bundle.
- *Not changed:* OpenYuGi's MIT licence and your copyright notices. Nothing would be relicensed.

**The question for you:** would you accept `duel_service/` as an optional AGPL component inside the repository, with
the documentation and source offer as they are? Or would you prefer it as a separate add-on repository that a
standard OpenYuGi can talk to? The second option needs a small, well-defined plugin interface, and I'm happy to
prepare it. Either way, the other contributions (localized databases, printing-specific prices, Deck Advisor and
Generator) contain no AGPL code and stand on their own.

Thanks,
[name]

---

## 3. To Project Ignis: automatic download and local use of BabelCDB

**Subject:** Question about BabelCDB: automatic download for local use in an open-source app

Hello Project Ignis team,

I'm working on a fork of OpenYuGi, an open-source, self-hosted Yu-Gi-Oh! collection tracker. Its optional
automated-duel feature runs your engine (ygopro-core/ocgcore) and your CardScripts under the AGPL. It also needs the
card database, BabelCDB.

I could not find a licence for BabelCDB, so I don't want to assume anything. This is how it is currently used:

- The repository contains **no** copy of BabelCDB and never bundles one.
- When an owner chooses to install the duel feature, the app downloads the `.cdb` files once from your public
  repository, at a pinned commit, onto that owner's machine. It updates them only when the owner asks.
- The files are used locally by the engine only. They are not redistributed, published, or offered for download.
- The app names the exact commit and links to your repository on its licence page.

Questions:
1. Is this automatic download and local use acceptable to you?
2. Is there a licence or terms that apply to BabelCDB, or a preferred way to obtain it (a release asset, a mirror,
   attribution text)?
3. If you prefer that the app doesn't download it automatically, would a manual step be fine, where the owner
   downloads it from you and points the app to it?

Until we hear from you, we'll keep it a local, on-request download and will not redistribute it. Thank you for your
work on the engine and scripts.

Best regards,
[name]
