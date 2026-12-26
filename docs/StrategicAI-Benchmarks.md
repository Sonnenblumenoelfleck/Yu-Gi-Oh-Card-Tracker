# Strategic AI: benchmarks

How the computer opponents were compared, and what came out. Only results of played duels count here; a plan's
evaluation score is never taken as evidence of strength.

## Method

- `tools/duel_benchmark/run.py`: real duels through the app's own `DuelSession` (redacted views, the AI loop, the
  planner pool), format "unrestricted" (no ban list, so every deck is played as listed).
- Mirror matches: each deck against itself, so that the opponents' play is compared and not the decks' strength.
- Every seed twice, each side going first once (the first player's advantage cancels out). A duel that reaches turn
  30 is a draw.
- Ten decks (`tools/duel_benchmark/decks.json`): a historical battle deck without Extra Deck (2005), Tribute
  (Monarchs), Synchro (Junk), Fusion (Elemental HERO), Ritual (Demise), Control (Goat), Burn, an alternate win
  condition (Exodia), two modern combo decks (Sky Striker, Salamangreat).
- Official runs only from a frozen checkout of one commit (a separate worktree), never from a tree that changes while
  they run.
- Significance: share of decisive duels won, z against 50 % (normal approximation of the binomial).

## Control: Basic AI against Basic AI

Every deck 4:4 over 8 duels. The setup itself favours neither side.

## Strategic (normal) against the Basic AI

| Deck | v1 (exploratory) | v2 (commit cdfa0c20) |
|---|---|---|
| Beatdown 2005 (no Extra Deck) | 6:2 | 8:4 |
| Monarch (Tribute) | 2:3, 3 draws | 5:5, 2 draws |
| Junk (Synchro) | 5:3 | 7:4, 1 draw |
| Elemental HERO (Fusion) | 5:3 | 7:5 |
| Demise (Ritual) | 5:3 | 7:4, 1 draw |
| Goat (Control) | 5:3 | 8:2, 2 draws |
| Burn | 3:5 | 4:8 |
| Exodia (alternate win) | 6:1, 1 draw | 7:3, 2 draws |
| Sky Striker (modern) | 2:5, 1 draw | 10:0, 2 draws |
| Salamangreat (modern) | 8:0 | 9:0, 3 draws |
| **All** | **47:29, 5 draws** (62 %, z ≈ 2.1) | **72:35, 13 draws** (67 %, z ≈ 3.6, p < 0.001) |

v1 was exploratory: its code changed while it ran (see the method). Between v1 and v2:

- the deck-out risk is felt from ten cards on, not five (Sky Striker had lost twice by decking out);
- in its own turn the opponent no longer chains effects the plan did not foresee into nothing (it keeps interruptions);
- in the opponent's turn it answers attacks;
- built duels can no longer end in phases already over in the real duel (the burn deck's Lava Golem).

What the numbers do **not** show:
- **Burn (4:8) and Monarch (5:5): no improvement shown.** Neither result is significant on its own (12 duels;
  burn p ≈ 0.39). In the burn mirror the AI's hand was empty when it ended its turns, and it kept a Wave-Motion Cannon
  for later, which is correct; the duels are close damage races.
- Per deck, 12 duels are too few for a claim; the claim is the total.
- The opponent's own turn is not searched (see the limits in docs/StrategicAI.md); strength against human players is
  not measured.

## v3 and the levels (commit 33c23da0)

After the fixes of a Monarch's targets (the planner destroyed its own monster) and of material choice:

| | Wins : losses (draws) | Share of decided | z |
|---|---|---|---|
| normal against Basic | 78:34 (8) | 70 % | 4.2 |
| easy against Basic | 73:41 (6) | 64 % | 3.0 |
| easy against Basic, before the target fix (v2) | 68:43 (9) | 61 % | 2.4 |
| **hard against normal** | **8:42 (10)** | **16 %** | **−4.8** |

Per deck in v3 (normal against Basic) every deck won more than it lost: Burn 8:4 (4:8 in v2), Monarch 6:5,
Sky Striker 10:2, Salamangreat 12:0.

Hard losing clearly to normal was a defect, not a property of more planning. One change at a time against normal
(commit 877caf0a, 40 duels each, every deck twice from both sides):

| Variant | Wins : losses (draws) |
|---|---|
| normal with the opponent's next turn (`reply`) | **2:28 (10)** |
| hard without the opponent's next turn | 17:21 (2) |
| normal with hard's caution (0.25) | 16:21 (3) |

The opponent's next turn as modelled was the cause (see docs/StrategicAI.md); it is off for every level now. Without
it, hard's larger budget is not measurably stronger than normal (17:21 is within chance). **Hard therefore costs more
time without a proven gain**; the engine page says what each level costs, not that it plays better.

### The opponent's turn, looked at closer (26 December, commit b0e0d6ed)

Two causes were suspected and measured, each against level normal (40 duels, every deck twice from both sides):

| Variant of the modelled opponent's turn | Wins : losses (draws) |
|---|---|
| a stand-in summoned from the hand, then every monster attacks (as before) | 2:28 (10) |
| only the monsters the opponent really has attack (`reply_summon=0`) | 9:24 (7) |
| the same with twice the budget (nodes and seconds) | 15:23 (2), z ≈ −1.3 |

Both suspicions hold: the invented summon made the planner too defensive, and judging every line after an extra turn
costs so much that fewer lines are searched in the same budget. Even without the summon and with twice the budget the
modelled turn is not better than no modelled turn at all. It stays off for every level; `reply_summon` remains as an
option for measuring. Making multi-turn planning pay off needs a model of the opponent's turn that is closer to how
opponents really play, and more budget than a decision on a small server can afford.

## Cost and resources

Decision latency at level normal, as measured in the benchmark: the slowest decision per duel had a median of 1.51 s
and a maximum of 1.56 s (budget 1.5 s plus the worker's answer). Of 3,171 plans one failed (it was answered by the
Basic AI).

Under load in a container with 2 CPUs, 4 GB and no swap (`~/oy-memtest/run_ai_load.sh`): three accounts browse, build
decks, start generator runs and ask the advisor for four minutes. In the second run, two strategic AI duels run at the
same time in the same container, with the default of one planner for two CPUs.

| | without AI | with two AI duels |
|---|---|---|
| Browsing p50 / p95 | 16 / 333 ms | 24 / 374 ms |
| Saving a deck p95 | 640 ms | 738 ms |
| Advisor p95 | 521 ms | 650 ms |
| Memory peak (anon) | 714 MB | 813 MB |
| Out of memory | no | no |
| Slowest AI decision | — | 754 ms (580 ms per plan) |

The collection stays usable while the computer plans: p95 latencies rise by 10–25 %, nothing waits for a plan. A
planner worker holds about 27 MB. Most of the extra memory is the benchmark's own process, which hosts the duels in
this measurement; in the server they are the server's.
