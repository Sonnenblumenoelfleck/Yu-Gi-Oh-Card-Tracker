# Sharing and social features (fork)

Branch `feature/user-sharing-and-social`, built on the multi-user branch ([MultiUser](MultiUser.md)). Everything here
is between accounts of one server; nothing leaves it.

## Principles

- **Private by default.** Nothing of an account is visible to another until its owner shares it explicitly, with named
  accounts or with its friends; read-only unless stated otherwise; every share can be taken back at once.
- **No directory of accounts.** A user finds another account only by its exact user name (to send a friend request).
  Administrators see the account list as before.
- **Blocking wins.** A blocked account cannot send requests, invitations, shares or trade proposals to the one that
  blocked it, and sees nothing of it; existing friendship and shares end.
- **The server checks every access.** A share is checked when its content is read, not only when it is listed.
- **What is private stays private.** A shared collection shows cards and counts; purchase prices and storage places
  only if the owner says so for that share.
- **Changes need the owner.** Trades change two collections only after both accounts confirmed, once, atomically, with
  Undo for each side (the operations journal).

## Data

| What | Where | Why there |
| --- | --- | --- |
| Friend requests, friendships, blocks | `data/social/relations.json` | between two accounts: neither folder alone |
| Notifications | `data/social/notifications/<account id>.json` | written by another account's action, read by its owner only |
| Privacy settings | `data/social/relations.json` | read by others' requests |
| Shares (decks, collections) | `data/social/shares.json` | the owner's decision, read by the other side |
| Trade lists and proposals | `data/social/trades.json`, the account's collection | between accounts; the cards stay in the collections |

Account ids only, never user names, name the accounts in these files (names can change). A deleted account's
relations, shares, notifications and open proposals are removed with it; its quarantine keeps its own data only.

## Stages

1. **Friends and notifications**: requests by user name (accept, decline, withdraw), friends (remove), blocking,
   privacy ("who may send me requests": everybody or nobody), notifications (read, mark as read), direct duel
   invitations to friends (a room's link).
2. **Deck sharing**: share selected decks with named accounts or all friends, read-only; revoke; the recipient copies
   one into its own decks, compares it with its own collection (missing cards) and sees the cost with its own pricing.
3. **Collection sharing**: per collection, with named accounts or friends; cards and counts, optionally prices paid
   and storage places; revoke.
4. **Trading**: mark owned copies as for trade; compare duplicates and wish lists (decks' missing cards); exact
   printing, rarity, language, condition; reference values; proposals (accept, decline, cancel) with confirmation by
   both, no double acceptance, no over-allocation, transfers as one recoverable operation per side.
