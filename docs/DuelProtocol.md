# Duel service protocol `openyugi-duel/1`

OpenYuGi (MIT) and the duel service (`duel_service/`, AGPL-3.0-or-later) are separate
programs. They communicate only through:

1. **The worker protocol**: newline-delimited JSON on the worker's stdin/stdout (this document).
2. **The resource tool CLI**: `python -m duel_service.resources install|status|verify|rollback|prune|coverage`.
3. **Data files** written by the resource tool: `data/duel/state.json`, `bundles/<id>/manifest.json`,
   the card databases (`cdb/*.cdb`, SQLite) and the script file listing.

The application never imports `duel_service` modules and never loads the native engine library.

## Starting a worker

```
python -m duel_service.worker --bundle <bundle dir> [--script-set official|goat]
```

One worker hosts exactly one duel. The first line it writes is
`{"id":0,"ok":true,"ready":true,"protocol":"openyugi-duel/1"}`, or a fatal error with
`"fatal":true` if the bundle cannot be loaded. The worker exits when stdin closes, when it receives
`shutdown`, or when its parent dies (`PR_SET_PDEATHSIG`). Anything the native engine prints goes to
stderr; stdout carries protocol replies only.

## Requests and replies

Request: `{"id": <int>, "op": "<operation>", ...}` (at most 1 MiB per line).
Reply: `{"id": <same>, "ok": true, ...}` or `{"id": <same>, "ok": false, "error": {"code": "...", "message": "..."}}`.

| op | parameters | reply |
|---|---|---|
| `hello` | – | `protocol`, `engine_api` (e.g. `11.0`), `bundle`, `components`, `script_set`, `pid`, `load_ms` |
| `start` | `config` (below) | step result |
| `respond` | `seq` (prompt sequence number), `choice` (below) | step result |
| `snapshot` | – | step result without new events |
| `record` | – | `record`: replay record (config, raw responses, result, digest) |
| `replay` | `record` | `result`, `applied`, `matches`, `pending`, `snapshot` |
| `card_info` | `codes` (≤ 500) | `cards`: name, type, alias, text |
| `opening_hands` | `deck` (`main` 20–60, `extra` ≤ 15), `seeds` (≤ 400 integers), optional `flags`, `hand` | `hands`: per seed `seed`, `hand`, `summonable`, `spsummonable`, `activatable`, `ssetable` (card codes legal at the first player's first Main Phase); `undetermined` (seeds that did not reach that decision). Only on a worker that hosts no duel. Used by the Deck Advisor. |
| `ping` | – | `pong` |
| `shutdown` | – | acknowledgement, then the worker exits |

Error codes: `bad_request`, `too_large`, `unknown_op`, `bad_config`, `bad_deck`, `unknown_cards`
(with `cards`), `bad_setup`, `engine_init`, `already_started`, `not_started`, `no_prompt`,
`stale_prompt`, `invalid_choice`, `finished`, `engine_loop`, `protocol`, `internal`.

### `config`

```json
{"seed": [u64, u64, u64, u64], "flags": <ocgcore duel option bits>, "lp": 8000, "hand": 5, "draw": 1,
 "decks": [{"main": [codes], "extra": [codes]}, {"main": [...], "extra": [...]}],
 "setup": [{"player": 0, "code": 123, "location": "hand|mzone|szone|grave|removed|deck|extra", "seq": 0, "pos": 1}]}
```

Engine player 0 moves first. `setup` places cards before the duel starts (solo practice and tests only;
OpenYuGi refuses it in multiplayer). All card codes must exist in the bundle's card databases;
unknown codes are reported, never substituted.

### Step result

```json
{"events": [...], "state": {...}, "prompt": {...} | null, "result": {...} | null,
 "diagnostics": ["script errors"], "engine_ms": 1.2}
```

- `events`: decoded engine messages in order (`draw`, `move`, `summoning`, `spsummoning`, `chaining`,
  `chain_solved`, `chain_negated`, `damage`, `recover`, `pay_lp_cost`, `attack`, `battle_result`,
  `new_turn`, `new_phase`, `win`, …). Every decoded message is validated: the decoder must consume
  exactly the message length. Messages without a decoder are reported as `{"type":"raw","msg":id}`.
  Events carry **complete** information; the consumer must redact them per viewer.
- `state`: board snapshot from engine queries. Per player: `lp`, `deck_count`, `extra_p_count`,
  `hand`, `mzone` (7 slots, 5/6 = Extra Monster Zones), `szone` (8 slots, 5 = Field Zone,
  6/7 = separate Pendulum Zones when used), `grave`, `removed`, `extra`; plus `turn`, `turn_player`,
  `phase` and the current `chain`. Deck contents are never queried.
- `prompt`: the pending decision, with `type`, `player`, `seq` and type-specific options. Cards in
  selection lists that are private to the opponent have `code: 0`.
- `result`: `{"winner": 0|1|null, "reason": n, "reason_text": "...", "turns": n}` when the duel ended.

### Choices

| prompt type | choice |
|---|---|
| `idle` | `{"action": "summon|spsummon|repos|mset|sset|activate", "index": i}` or `{"action": "battle|end|shuffle"}` |
| `battle` | `{"action": "activate|attack", "index": i}` or `{"action": "main2|end"}` |
| `effect_yn`, `yes_no` | `{"yes": true|false}` |
| `option` | `{"index": i}` |
| `select_card`, `select_tribute`, `select_sum` | `{"indices": [i, ...]}` or `{"cancel": true}` |
| `select_unselect` | `{"index": i}`, `{"finish": true}` or `{"cancel": true}` |
| `select_chain` | `{"index": i}` or `{"pass": true}` |
| `select_place`, `select_disfield` | `{"places": [[player, location, sequence], ...]}` |
| `select_position` | `{"position": 1|2|4|8}` |
| `sort_card`, `sort_chain` | `{"order": [...]}` or `{"default": true}` |
| `select_counter` | `{"counts": [...]}` |
| `announce_race`, `announce_attrib` | `{"value": bits}` |
| `announce_card` | `{"code": n}` |
| `announce_number` | `{"index": i}` |
| `rps` | `{"value": 1|2|3}` |

The worker checks each choice against the pending prompt (ranges, counts, sums, zones) before passing
it to the engine. If the engine still rejects it (`MSG_RETRY`), the step result contains a `rejected`
event and the same prompt stays pending.

## Versioning

The protocol name changes (`openyugi-duel/2`, …) on any incompatible change. The application refuses
workers that report a different protocol.
