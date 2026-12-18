"""Hidden-information redaction, card identity mapping and deck validation."""
import json
from types import SimpleNamespace

import pytest

from src.services.duel.decks import DeckList, load_banlist, owned_counter, parse_ydk, to_ydk, validate_deck
from src.services.duel.engine_cards import EngineCard
from src.services.duel.formats import FORMATS
from src.services.duel.identity import IdentityResolver, parse_card_id
from src.services.duel.visibility import redact_event, redact_prompt, redact_snapshot

HAND, MZONE, SZONE, GRAVE, REMOVED, EXTRA, DECK = 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x01
FU_ATK, FD_ATK, FU_DEF, FD_DEF = 1, 2, 4, 8


def card(code, con, loc, seq=0, pos=FD_DEF, **kw):
    return {"code": code, "con": con, "loc": loc, "seq": seq, "pos": pos, "atk": 1000, "name": "x", **kw}


def snapshot():
    p0 = {"lp": 8000, "deck_count": 30, "hand": [card(111, 0, HAND)],
          "mzone": [card(112, 0, MZONE, pos=FD_DEF)] + [None] * 6,
          "szone": [card(113, 0, SZONE, pos=FD_DEF)] + [None] * 7, "grave": [card(114, 0, GRAVE, pos=FU_ATK)],
          "removed": [card(115, 0, REMOVED, pos=FD_ATK), card(116, 0, REMOVED, pos=FU_ATK)],
          "extra": [card(117, 0, EXTRA, pos=FD_DEF), card(118, 0, EXTRA, pos=FU_DEF)]}
    p1 = {"lp": 8000, "deck_count": 30, "hand": [card(211, 1, HAND), card(212, 1, HAND, public=True)],
          "mzone": [card(213, 1, MZONE, pos=FU_ATK)] + [None] * 6, "szone": [None] * 8, "grave": [], "removed": [],
          "extra": []}
    return {"turn": 1, "players": [p0, p1], "chain": []}


def codes(cards):
    return [c["code"] for c in cards if c]


def test_opponent_private_cards_redacted():
    v = redact_snapshot(snapshot(), viewer=1)
    p0 = v["players"][0]
    assert codes(p0["hand"]) == [0]
    assert codes(p0["mzone"]) == [0] and codes(p0["szone"]) == [0]
    assert codes(p0["grave"]) == [114]
    assert codes(p0["removed"]) == [0, 116]
    assert codes(p0["extra"]) == [0, 118]          # face-up Pendulum in the Extra Deck is public
    assert all(set(c) <= {"code", "con", "loc", "seq", "pos", "hidden", "overlay_count"}
               for c in p0["hand"] + p0["extra"] if c["code"] == 0)
    assert codes(v["players"][1]["hand"]) == [211, 212]


def test_owner_sees_own_private_cards_and_public_reveals():
    v = redact_snapshot(snapshot(), viewer=0)
    assert codes(v["players"][0]["hand"]) == [111]
    assert codes(v["players"][0]["mzone"]) == [112]
    assert codes(v["players"][0]["extra"]) == [117, 118]
    assert codes(v["players"][1]["hand"]) == [0, 212]  # revealed card stays visible


def test_observer_sees_only_public_information():
    v = redact_snapshot(snapshot(), viewer=None)
    assert codes(v["players"][0]["hand"]) == [0]
    assert codes(v["players"][1]["hand"]) == [0, 212]
    assert "211" not in json.dumps(v) and "111" not in json.dumps(v)


def test_redaction_never_mutates_server_state():
    s = snapshot()
    redact_snapshot(s, 1)
    assert s["players"][0]["hand"][0]["code"] == 111


@pytest.mark.parametrize("event,viewer,visible", [
    ({"type": "draw", "player": 0, "cards": [{"code": 5, "pos": FD_DEF}]}, 1, False),
    ({"type": "draw", "player": 0, "cards": [{"code": 5, "pos": FD_DEF}]}, 0, True),
    ({"type": "draw", "player": 0, "cards": [{"code": 5, "pos": FU_ATK}]}, 1, True),
])
def test_draw_events(event, viewer, visible):
    out = redact_event(event, viewer)
    assert (out["cards"][0]["code"] == 5) is visible


def mv(src_con, src_loc, src_pos, dst_con, dst_loc, dst_pos):
    return {"type": "move", "code": 77, "from": {"con": src_con, "loc": src_loc, "seq": 0, "pos": src_pos},
            "to": {"con": dst_con, "loc": dst_loc, "seq": 0, "pos": dst_pos}, "reason": 0}


@pytest.mark.parametrize("event,viewer,visible", [
    (mv(0, DECK, FD_DEF, 0, HAND, FD_DEF), 1, False),        # search: opponent must not learn the card
    (mv(0, DECK, FD_DEF, 0, HAND, FD_DEF), 0, True),
    (mv(0, HAND, FD_DEF, 0, GRAVE, FU_ATK), 1, True),        # discard is public
    (mv(0, HAND, FD_DEF, 0, SZONE, FD_DEF), 1, False),       # set from hand
    (mv(0, MZONE, FU_ATK, 0, DECK, FD_DEF), 1, True),        # was public on the field
    (mv(0, HAND, FD_DEF, 0, DECK, FD_DEF), 0, False),        # shuffled into own deck: not shown in the log
    (mv(0, DECK, FD_DEF, 0, REMOVED, FD_ATK), 1, False),     # banished face-down
])
def test_move_events(event, viewer, visible):
    assert (redact_event(event, viewer)["code"] == 77) is visible


def test_selection_hints_and_prompts_are_private():
    assert redact_event({"type": "hint", "hint": 3, "player": 0, "data": 1}, 1) is None
    assert redact_event({"type": "hint", "hint": 3, "player": 0, "data": 1}, 0) is not None
    assert redact_event({"type": "raw", "msg": 200}, 0) is None
    prompt = {"type": "idle", "player": 0, "seq": 3}
    assert redact_prompt(prompt, 0) == prompt
    assert redact_prompt(prompt, 1) is None and redact_prompt(prompt, None) is None


def test_shuffle_and_set_events():
    assert redact_event({"type": "shuffle_hand", "player": 0, "codes": [1, 2]}, 1)["codes"] == [0, 0]
    assert redact_event({"type": "set", "code": 9, "con": 0, "loc": SZONE, "seq": 0, "pos": FD_DEF}, 1)["code"] == 0
    assert redact_event({"type": "set", "code": 9, "con": 0, "loc": SZONE, "seq": 0, "pos": FD_DEF}, 0)["code"] == 9


# ------------------------------------------------------------------ identity
class FakeIndex:
    def __init__(self, cards, scripts):
        self.cards = {c.code: c for c in cards}
        self.by_name = {}
        for c in cards:
            self.by_name.setdefault(c.name.casefold(), []).append(c.code)
        self.scripts = scripts

    def get(self, code):
        return self.cards.get(int(code))

    def playable(self, code):
        c = self.get(code)
        return bool(c) and (not c.needs_script or f"c{c.base_code}.lua" in self.scripts)


def ec(code, name, ctype=0x21, alias=0):
    return EngineCard(code, alias, ctype, name, 3, 4, 1000, 1000, 0, 0, "")


@pytest.fixture
def index():
    return FakeIndex([ec(14558127, "Ash Blossom & Joyous Spring"), ec(14558128, "Ash Blossom & Joyous Spring",
                                                                       alias=14558127),
                      ec(89631139, "Blue-Eyes White Dragon", 0x11), ec(41463181, "Salamangreat Heatleo", 0x4000021),
                      ec(55555555, "Unscripted Card")],
                     {"c14558127.lua", "c41463181.lua"})


def test_parse_card_id_handles_leading_zeros_and_junk():
    assert parse_card_id("0089631139") == 89631139
    assert parse_card_id(89631139) == 89631139
    for bad in ("", "abc", "-5", None, True, 0, "12a"):
        assert parse_card_id(bad) is None


def test_exact_alt_art_artwork_name_and_missing(index):
    api = {
        1000001: SimpleNamespace(id=1000001, name="Blue-Eyes White Dragon", name_en=None, card_images=[], alt_ids=[]),
        2000002: SimpleNamespace(id=2000002, name="Vulkanischer Soldat", name_en="Volcanic Trooper",
                                 card_images=[], alt_ids=[]),
        3000003: SimpleNamespace(id=3000003, name="X", name_en=None, card_images=[SimpleNamespace(id=89631139)],
                                 alt_ids=[]),
    }
    r = IdentityResolver(index, api_lookup=api.get)
    assert r.resolve(14558128).to_dict()["method"] == "exact"         # alternate artwork kept
    assert r.resolve(14558128).playable                                  # uses the base card's script
    assert r.resolve("0089631139").engine_code == 89631139
    a = r.resolve(3000003)
    assert a.method == "artwork" and a.engine_code == 89631139
    n = r.resolve(1000001)
    assert n.method == "name" and n.engine_code == 89631139
    m = r.resolve(2000002)
    assert m.method == "missing" and m.engine_code is None              # never substituted
    assert r.resolve(424242).method == "missing"
    assert not r.resolve(55555555).playable                              # no script -> not playable


def test_validate_deck_reports_missing_banned_and_misplaced(index, tmp_path):
    (tmp_path / "TCG_2026-10-19.json").write_text(json.dumps({"cards": {"14558127": "Limited"}}))
    ban = load_banlist("TCG", str(tmp_path))
    assert ban == {14558127: 1}
    deck = DeckList("t", main=[14558127, 14558128] + [89631139] * 3 + [41463181] + [424242], extra=[89631139])
    rep = validate_deck(deck, FORMATS["tcg"], index, IdentityResolver(index), banlist=ban)
    text = " | ".join(rep.errors)
    assert not rep.ok
    assert "not in the duel database" in text                        # 424242
    assert "Ash Blossom & Joyous Spring: 2 copies (limited to 1)" in text   # alt art counted as the same card
    assert "Blue-Eyes White Dragon: 4 copies" in text
    assert "belongs in the Extra Deck" in text and "cannot be in the Extra Deck" in text
    assert "Main Deck must have 40-60" in text


def test_validate_deck_ok_and_ownership_restriction(index):
    deck = DeckList("t", main=[89631139] * 3 + [14558127] * 3, extra=[41463181])
    fmt = FORMATS["unrestricted"]
    rep = validate_deck(deck, fmt, index, IdentityResolver(index))
    assert rep.ok and rep.main == [89631139] * 3 + [14558127] * 3 and rep.extra == [41463181]
    coll = SimpleNamespace(cards=[SimpleNamespace(card_id=89631139, variants=[
        SimpleNamespace(entries=[SimpleNamespace(quantity=2)])])])
    rep2 = validate_deck(deck, fmt, index, IdentityResolver(index), owned_counts=owned_counter(coll))
    assert not rep2.ok and rep2.ownership["lacking"][0] == {"card_id": 89631139, "need": 3, "have": 2}


def test_ownership_counts_alternate_artwork_as_base_card():
    coll = SimpleNamespace(cards=[SimpleNamespace(card_id=14558127, variants=[
        SimpleNamespace(entries=[SimpleNamespace(quantity=1), SimpleNamespace(quantity=2)])])])
    count = owned_counter(coll, normalize=lambda cid: 14558127 if cid in (14558127, 14558128) else cid)
    assert count(14558128) == 3 and count(1) == 0


def test_ydk_roundtrip():
    text = "#created by x\n#main\n0089631139\n14558127\n#extra\n41463181\n!side\n14558128\n"
    d = parse_ydk(text, "x")
    assert d.main == [89631139, 14558127] and d.extra == [41463181] and d.side == [14558128]
    assert parse_ydk(to_ydk(d)).main == d.main
