# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 OpenYuGi duel service contributors
"""Planning from a position the player knows (docs/StrategicAI.md).

``determinize`` turns a player's knowledge (built by the app from that player's redacted view) into duels the engine
can run: the known cards where they are, the unknown ones sampled. ``planner`` searches the player's own decisions
in those duels within a budget, and ``evaluate`` judges the positions with weights the app sends. The engine only
ever offers legal actions, so every line found is one the rules allow.
"""
