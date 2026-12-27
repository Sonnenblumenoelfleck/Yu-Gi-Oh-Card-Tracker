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

## Built and tested (25 December 2026)

All four stages are built: `src/services/social.py`, `src/services/sharing.py`, `src/services/trading.py`,
`src/api/routes_social.py`, Settings → Friends (requests, friends, privacy, blocking, notifications, shares, trading),
"Invite a friend" in an engine duel room.

### Decisions

- **No reservation of offered copies.** An offer is a mark, not a hold: the copies stay usable in the owner's
  collection. Whether they are still there is checked when a trade runs, inside that account's operation, so a copy can
  never be traded twice or traded after it was sold: the first accepted proposal wins, any later one that needed the
  same copies fails and changes nothing.
- **"Not a friend" answers as "nothing there" (404)**, so that nobody learns whether an account exists or has offers.
- **A blocked account loses everything at once**: friendship, open requests both ways, named shares, the duel
  invitations sent to it (and a room's guest token, if nobody joined yet); friends' shares follow by themselves, as
  their audience is worked out at each read.
- **Deactivated accounts** are hidden in friends, shares, offers and notifications, and cannot take part in a trade.
- **Deleted accounts**: their relations, notifications, shares and offers go with them, and their open proposals are
  cancelled. Trades already done stay done in the other account's collection and history; duels with them stay in the
  other participants' own histories.

### Security tests

`tests/test_social.py`, `tests/test_sharing.py`, `tests/test_trading.py`, `tests/test_social_audit.py`, and the leak
scans of `tests/test_user_leak_scan.py` (the shared files of social features are written only with the writer's own
entries): requests (accept, decline, withdraw, both asking, no account enumeration), blocking (requests, shares,
notifications, duel links), notifications (only one's own; a revoked share leaves no name), sharing (named accounts,
friends, revoke, no access for others, the same answer as for nothing, no path the reader names, prices and storage
only when allowed), trading (both confirm, the same proposal accepted twice at once trades once, two proposals for one
copy accepted at once trade it once, the second side failing undoes the first, a trade cut off between its sides is
finished at the next start, nobody trades into or out of another account's collection), deactivation and deletion.
