"""Roles from card texts and deck profiles: generic, from the cards alone (no lists of archetypes)."""

from types import SimpleNamespace

from src.services.strategy.profile import BASE_WEIGHTS, deck_profile, weights_for
from src.services.strategy.roles import roles_of

MONSTER, EFFECT, TRAP, SPELL, QUICK, SYNCHRO = 0x1, 0x20, 0x4, 0x2, 0x10000, 0x2000


def card(text, kind=MONSTER | EFFECT):
    return SimpleNamespace(desc=text, type=kind)


ASH = card("When a card or effect is activated that includes any of these effects (Quick Effect): You can discard this card; negate that activation.")
TRAP_NEGATE = card("When your opponent Special Summons a monster: Negate the Summon, and if you do, destroy it.", TRAP)
SEARCHER = card("When this card is Normal Summoned: You can add 1 Level 4 monster from your Deck to your hand.")
BURN = card("Inflict 500 damage to your opponent.", SPELL)
EXODIA = card("If you have this card in your hand with the other 4 pieces, you win the Duel.")
DUALITY = card("Excavate the top 3 cards of your Deck, add 1 of them to your hand. You cannot Special Summon for the rest of this turn.", SPELL)


def test_roles_are_read_from_the_text():
    assert {"negate", "quick", "interrupt", "hand_trap"} <= roles_of(ASH)
    assert {"negate", "destroy", "interrupt", "trap"} <= roles_of(TRAP_NEGATE)
    assert "search" in roles_of(SEARCHER) and "interrupt" not in roles_of(SEARCHER)
    assert "burn" in roles_of(BURN) and "win" in roles_of(EXODIA)
    assert "self_restrict" in roles_of(DUALITY) and "lock" not in roles_of(DUALITY)  # a restriction of oneself is no lock
    assert roles_of(None) == frozenset()


def deck(*parts):
    cards, main = {}, []
    for n, (c, count) in enumerate(parts):
        cards[n + 1] = c
        main += [n + 1] * count
    return main, cards.get


def test_profiles_follow_the_cards():
    main, info = deck((EXODIA, 5), (card("Draw 2 cards.", SPELL), 20), (card("A normal monster.", MONSTER | 0x10), 15))
    assert deck_profile(main, [], info)["profile"] == "alt_win"
    main, info = deck((BURN, 14), (card("A normal monster.", MONSTER | 0x10), 26))
    assert deck_profile(main, [], info)["profile"] == "burn"
    main, info = deck((card("A normal monster.", MONSTER | 0x10), 30), (card("Destroy 1 monster.", SPELL), 10))
    assert deck_profile(main, [], info)["profile"] == "beatdown"
    main, info = deck((card("You can Special Summon this card from your hand.", MONSTER | EFFECT), 16), (SEARCHER, 6), (ASH, 3), (card("Destroy 1 monster.", SPELL), 15))
    extra = [99] * 12
    info2 = lambda c: card("Synchro monster", MONSTER | SYNCHRO) if c == 99 else info(c)  # noqa: E731
    assert deck_profile(main, extra, info2)["profile"] == "combo"


def test_every_profile_has_every_term():
    for name in ("beatdown", "combo", "control", "burn", "alt_win", "stall", "unknown"):
        assert set(weights_for(name)) == set(BASE_WEIGHTS)
