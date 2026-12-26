"""Shared strategic knowledge (docs/StrategicAI.md).

One system for every feature that has to judge play: the computer opponent, the Deck Advisor, the Deck Generator,
combo analysis and full-duel simulation. This package holds what is decided in the app (MIT): what cards do (roles,
read from their text), what a deck aims at (profile and the weights of the evaluation), what a player may know
(the information a plan is built from) and how much a decision may cost (budgets). The search itself runs in the
duel engine's worker (``duel_service/strategy``, AGPL, a separate process), which gets these as data.
"""
