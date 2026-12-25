# Strategic AI: one system for judging play

Roadmap phase B. The computer opponent, the Deck Advisor, the Deck Generator, combo analysis and full-duel
simulation judge play with **one** system: the same card roles, deck profiles and evaluation weights, and the same
bounded search in the duel engine. This document describes it, what it can and cannot do, and how it was measured.

## What existing AIs do (investigation, December 2026)

| | WindBot (IceYGO; Project Ignis fork "WindBot Ignite") | ygo-agent (sbl1996) |
|---|---|---|
| Licence | MIT (IceYGO/windbot); AGPL-3.0-or-later (ProjectIgnis/windbot) | MIT |
| How it plays | one hand-written C# *executor* per deck: card ids with conditions (`AddExecutor(ExecutorType.Activate, CardId.X, condition)`); 83 executors upstream, 43 in the Ignite fork, plus a generic `DefaultExecutor` (about 2,600 lines of card-specific defaults) | reinforcement learning (JAX), a neural policy trained by self-play |
| Arbitrary decks | **no**: its README says decks "must be specifically prepared and compiled as individual executors". Another deck falls back to the generic executor, which for the "Test" deck (`DoEverythingExecutor`) activates everything and chooses at random | **no**: training is per card pool ("any combination of cards included in these decks"), on a GPU |
| Engine access | a network client of the YGOPro / EDOPro room protocol; a .NET process per bot | its own environment on ygopro-core |
| Use here | would need a room-protocol bridge and a .NET runtime, and would still not understand other decks | needs GPU training per card pool; nothing usable on 2 CPUs without it |

Conclusion: neither understands arbitrary decks; both rely on work per deck (code or training). Nothing of either
is used or included here. OpenYuGi uses a **generic search over the engine's legal actions** with an evaluation
that depends on the deck's profile; deck-specific knowledge is optional data (roles, later strategy modules), never
required for a deck to be played.

## Architecture

```
app (MIT)                                                 duel engine worker (AGPL, separate process)
src/services/strategy/                                    duel_service/strategy/
  roles.py      what a card does, from its text           determinize.py  duels built from a player's knowledge
  profile.py    what a deck aims at, evaluation weights   evaluate.py     a position's value (weights from the app)
  knowledge.py  what a player may know (the firewall)     planner.py      bounded search of the player's turn
  budgets.py    levels: time, nodes, beam, depth, worlds
src/services/duel/strategic_ai.py  the opponent           worker op "plan"
src/services/duel/planning.py      planner pool, limits
```

The licence boundary is unchanged: the app never imports `duel_service`; it sends JSON to the worker process.

### The information firewall

A plan is made from `knowledge_from_view(view, own deck list)` only. The view is the seat's redacted view (the same a
person in that seat gets: the opponent's hand, set cards, Deck and Extra Deck are hidden); the own deck list is known
to a person at the table too. The planner builds its duels from that knowledge alone:

- the player's known cards where they are; the rest of its Deck shuffled by the planner's own random numbers;
- the opponent's public cards where they are; each hidden card replaced by a stand-in: a face-down monster by a
  vanilla monster of a sampled DEF; a set card, with the probability of the level's *caution*, by a generic trap
  (Mirror Force, Torrential Tribute, Ring of Destruction); a card in the hand, with that probability, by a hand trap
  (generic ones, or one the opponent already showed in this duel), otherwise by a card that does nothing.

So the planner cannot look at hidden cards, even by accident: they are not in its input. `tests/test_strategy_knowledge.py`
checks that two duels which differ only in hidden cards give the same knowledge, and `tests/test_strategic_ai.py`
that the opponent's hand never leaves the app.

### The search

The engine cannot copy a duel, so a line is kept as the responses that lead to it and replayed from the start when
it is extended (a duel to its first decision costs about 8 ms; a search node 10–20 ms). The player is the second
player in the built duel, at the start of its turn 2 (so it may attack), and nobody draws. Main decisions (activate,
summon, set, attack, change phase) are searched in a beam; choices inside an action (search targets, materials,
tributes, position, yes/no, optional triggers, attack targets) branch with a few alternatives; the opponent answers
only with the planted risks. Several *worlds* (samples of the unknown cards) are searched; the first decision with the
best average over them is taken. The rest of the best line is kept, and followed while the real duel goes as
planned; otherwise the opponent plans again.

**The opponent's next turn (multi-turn, first step; measured harmful, off).** With the budget option `reply` a line that ends the turn
is played on into the opponent's next turn by a simple model: it summons the strongest monster it can (its hand holds
the stand-ins, an "average" threat), attacks with everything that can attack (directly or into the weakest monster)
and uses the risks planted for its unknown cards; the player answers with its interruptions. The line is judged at the
start of the player's next turn, and then only whole turns count: a position in the middle of a turn was not answered.
So a monster that would be attacked goes into defense, and a blocker is kept (`tests/test_strategy_planner.py`).
Measured in whole duels it made the opponent much weaker (2 wins, 28 losses against the same level without it;
docs/StrategicAI-Benchmarks.md): the model of the opponent's turn summons a stand-in from the hand and attacks with
everything every turn, which no real opponent does, so the planner became too defensive, and at low life points every
line lost to it alike. It is therefore off for every level; a line lost in the reply is now graded (a smaller defeat
scores better) and the life points cannot end the built duel there. A better model of the opponent's turn (from
the public information only) is the next step of multi-turn planning; until it is measured to help, it stays off.

**Choices inside an action.** Targets of harmful effects are tried from the opponent's strongest cards on (the hint
of the selection says destroy, banish, return...), own cards otherwise in the prompt's order; tributes from the
weakest; materials by a sum of levels (Synchro, Ritual) in several valid combinations. Each level tries a number of
alternatives (`sub`), attack targets all of them.

What the built duel cannot hold, and the plan therefore does not know: Xyz materials, counters, effects already used
this turn (the real prompt never offers them, so the first decision is always legal; later steps may assume one),
how a monster was summoned (properly or not), continuous effects of the past. The opponent's own turn is not searched;
there the strategic opponent responds by rules: it interrupts (negation first, then removal) when the opponent is
activating something or a threatening monster is on the field, and keeps its interruptions otherwise.

### Whole duels: simulation

`src/services/strategy/simulation.py` plays whole duels between computer opponents through the app's `DuelSession`
(`play`) and judges a deck against opponents, every seed from both sides (`simulate`), with win rates and their 95 %
Wilson interval. It is the one way features judge a deck by playing it: the benchmark tool uses it, and the Deck
Generator's simulation-driven optimisation (roadmap phase C) will. Limits: `OPENYUGI_SIMULATIONS` at a time for the
server (default one), inside the memory budget's slot for expensive work, one per account; progress, stop at any time
(it returns what it measured), a failing duel is counted and the rest goes on.

### Levels and limits

| Level | beam | depth | branch | sub | worlds | seconds | nodes | caution | reply |
|---|---|---|---|---|---|---|---|---|---|
| easy | 2 | 6 | 6 | 1 | 1 | 0.6 | 60 | 0 | no |
| normal | 3 | 10 | 10 | 2 | 2 | 1.5 | 180 | 0.15 | no |
| hard | 4 | 14 | 14 | 3 | 3 | 4.0 | 500 | 0.25 | no |

- `OPENYUGI_AI_MAX_LEVEL` caps the level a server offers (and the choice on the engine page); in Low Memory mode
  every plan uses "easy". `OPENYUGI_AI_REPLY=on|off` switches the opponent's next turn for every level (to measure it).
- `OPENYUGI_AI_PLANNERS` workers plan at a time for the whole server (default one; two with more than two CPUs),
  each account one plan at a time. Planners run at nice 10, below the server and the duels themselves; one that was
  idle for two minutes ends, one that made 400 plans is replaced. A plan that does not come in time is no plan: the
  opponent plays that decision as the Basic AI does, and the duel goes on. Planning never runs in the event loop.

## Benchmarks

`tools/duel_benchmark/run.py` plays real duels through the app's own `DuelSession` (redacted views, the AI loop,
the planner pool), mirror matches by default (each deck against itself, so that the opponents' play is compared, not
the decks), every seed with each side going first once, a draw after 30 turns. The decks (`tools/duel_benchmark/decks.json`,
card names only) cover Synchro, Fusion, Ritual, Tribute, Control, Burn, two modern combo decks, a historical
battle deck without Extra Deck and an alternate win condition (Exodia). Results are in
`docs/StrategicAI-Benchmarks.md`; a higher evaluation score alone is never taken as more strength: only results of
played duels count.
