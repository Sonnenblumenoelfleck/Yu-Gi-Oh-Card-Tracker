"""Structured analysis of English card text (Problem-Solving Card Text) for the Deck Advisor.

The parser never executes anything and never infers rules: it recognises the standard
card-text grammar so that relationships can be *explained*:

* quoted terms are masked first, then resolved to card names or archetypes using the
  card database (``"Volcanic" card`` = archetype, ``"Volcanic Shell"`` = card);
* each sentence is split into activation condition (before ``:``), cost / targeting
  (between ``:`` and ``;``) and effect (after ``;``), so a card that *costs* a discard
  is distinguished from one that *benefits* from being discarded;
* verbs with an object and a location ("add ... from your Deck to your hand") become
  actions with a *predicate* describing which cards they can affect;
* Special Summon restrictions ("You cannot Special Summon from the Extra Deck, except
  FIRE monsters, the turn you activate this card") become restrictions with a scope and
  a duration.

Anything the grammar does not cover is simply not reported; the advisor treats parsed
evidence as lower confidence than explicit metadata.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from . import vocab as V

# ----------------------------------------------------------------------------- predicates
# A predicate is a hashable tuple so that identical object descriptions share one entry:
#   ("self",)                                      this card
#   ("any", alt1, alt2, ...)                        OR of simple predicates
#   ("p", names, arch, mentions, attrs, races, kinds, req, excl, lv_lo, lv_hi, except_names, whose,
#    atk_lo, atk_hi, def_lo, def_hi)
# names/arch/mentions/except_names are sorted tuples; kinds = any-of bits (0 = any card),
# req = all-of bits, excl = none-of bits, lv_lo/lv_hi = 0..13 (0/0 = no constraint), whose = 'you'|'opp'|'',
# atk/def ranges use -1 for "no bound".
Pred = tuple
SELF: Pred = ("self",)


def simple_pred(names=(), arch=(), mentions=(), attrs=0, races=0, kinds=0, req=0, excl=0, lv_lo=0, lv_hi=0,
                except_names=(), whose="", atk_lo=-1, atk_hi=-1, def_lo=-1, def_hi=-1) -> Pred:
    return ("p", tuple(sorted(set(names))), tuple(sorted(set(arch))), tuple(sorted(set(mentions))), attrs, races,
            kinds, req, excl, lv_lo, lv_hi, tuple(sorted(set(except_names))), whose, atk_lo, atk_hi, def_lo, def_hi)


def pred_is_generic(p: Pred) -> bool:
    """True if the predicate names no card, archetype or mention (attribute/type-level support only)."""
    if p[0] == "self":
        return False
    if p[0] == "any":
        return all(pred_is_generic(a) for a in p[1:])
    return not (p[1] or p[2] or p[3])


@dataclass
class Action:
    code: int
    part: int
    pred: Pred
    loc: int = 0           # source location bits (where the cards come from)
    opp: bool = False      # affects the opponent's cards
    text: str = ""         # short source snippet (English) for evidence


@dataclass
class Restriction:
    scope: int
    pred: Pred             # what remains allowed ("except ...")
    temporal: int
    text: str = ""


@dataclass
class Material:
    pred: Pred
    min: int
    max: int               # 0 = no upper bound stated


@dataclass
class CardAnalysis:
    actions: List[Action] = field(default_factory=list)
    restrictions: List[Restriction] = field(default_factory=list)
    materials: List[Material] = field(default_factory=list)
    mentions: Set[int] = field(default_factory=set)       # explicitly named cards (not itself)
    arch_refs: Set[str] = field(default_factory=set)      # archetypes named in the text
    flags: int = 0


# ----------------------------------------------------------------------------- vocabulary regexes
_ATTR_RE = re.compile(r"\b(EARTH|WATER|FIRE|WIND|LIGHT|DARK|DIVINE)\b")
_RACE_RE = re.compile(r"\b(" + "|".join(re.escape(r) for r in sorted(V.RACE_LIST, key=len, reverse=True)) +
                      r")(?:-Type)?\b")
_Q = "\u27e6"   # ⟦n⟧ placeholders for quoted terms
_QEND = "\u27e7"
_PLACEHOLDER_RE = re.compile(_Q + r"(\d+)" + _QEND)
_KIND_PATTERNS: List[Tuple[re.Pattern, int, int, int]] = [
    # (pattern, any-of kinds, all-of req, excl)
    (re.compile(r"\bContinuous Spells?/Traps?\b|\bContinuous Spell/Trap Cards?\b"), V.SPELL | V.TRAP, V.S_CONT, 0),
    (re.compile(r"\bContinuous Spells?\b(?! ?/)"), V.SPELL, V.S_CONT, 0),
    (re.compile(r"\bContinuous Traps?\b"), V.TRAP, V.S_CONT, 0),
    (re.compile(r"\bQuick-Play Spells?\b"), V.SPELL, V.S_QUICK, 0),
    (re.compile(r"\bField Spells?\b"), V.SPELL, V.S_FIELD, 0),
    (re.compile(r"\bEquip Spells?\b"), V.SPELL, V.S_EQUIP, 0),
    (re.compile(r"\bRitual Spells?\b"), V.SPELL, V.S_RITUAL, 0),
    (re.compile(r"\bNormal Spells?\b"), V.SPELL, V.S_NORMAL, 0),
    (re.compile(r"\bNormal Traps?\b"), V.TRAP, V.S_NORMAL, 0),
    (re.compile(r"\bCounter Traps?\b"), V.TRAP, V.T_COUNTER, 0),
    (re.compile(r"\bSpells?(?: Cards?)?/Traps?\b|\bSpell/Trap\b|\bSpells/Traps\b|\bSpell or Trap\b"),
     V.SPELL | V.TRAP, 0, 0),
    (re.compile(r"\bSpells?\b(?! ?/)"), V.SPELL, 0, 0),
    (re.compile(r"\bTraps?\b(?! Monster)"), V.TRAP, 0, 0),
    (re.compile(r"\bNormal Monsters?\b"), V.MONSTER, V.NORMAL, 0),
    (re.compile(r"\bEffect Monsters?\b"), V.MONSTER, V.EFFECT, 0),
    (re.compile(r"\bnon-Tuners?\b"), V.MONSTER, 0, V.TUNER),
    (re.compile(r"(?<!non-)\bTuners?\b"), V.MONSTER, V.TUNER, 0),
    (re.compile(r"\bFusion Monsters?\b"), V.MONSTER, V.FUSION, 0),
    (re.compile(r"\bSynchro Monsters?\b"), V.MONSTER, V.SYNCHRO, 0),
    (re.compile(r"\bXyz Monsters?\b"), V.MONSTER, V.XYZ, 0),
    (re.compile(r"\bLink Monsters?\b"), V.MONSTER, V.LINK, 0),
    (re.compile(r"\bRitual Monsters?\b"), V.MONSTER, V.RITUAL, 0),
    (re.compile(r"\bPendulum Monsters?\b"), V.MONSTER, V.PENDULUM, 0),
    (re.compile(r"\bFlip monsters?\b|\bFlip Monsters?\b"), V.MONSTER, V.FLIP, 0),
    (re.compile(r"\bGemini monsters?\b"), V.MONSTER, V.GEMINI, 0),
    (re.compile(r"\bUnion monsters?\b"), V.MONSTER, V.UNION, 0),
    (re.compile(r"\bSpirit monsters?\b"), V.MONSTER, V.SPIRIT, 0),
    (re.compile(r"\bToon monsters?\b"), V.MONSTER, V.TOON, 0),
    (re.compile(r"\bTokens?\b"), V.MONSTER, V.TOKEN, 0),
    (re.compile(r"\bmonsters?\b|\bMonsters?\b"), V.MONSTER, 0, 0),
]
_ARCH_NOUN_RE = re.compile(
    r"^\s*(?:(?:Normal|Effect|Fusion|Synchro|Xyz|Link|Ritual|Pendulum|Tuner|non-Tuner|Continuous|Quick-Play|Field|"
    r"Equip|Counter|Flip|Gemini|Union|Spirit|Toon|LIGHT|DARK|FIRE|WATER|EARTH|WIND|DIVINE)\s+)*"
    r"(?:monsters?|Monsters?|cards?|Cards?|Spells?|Traps?|Spell/Traps?|Spells/Traps|Tuners?|Tokens?|"
    r"Spell Cards?|Trap Cards?)\b")
_LEVEL_LOW_RE = re.compile(r"\b(?:Level|Rank) (\d+) or (?:lower|less)\b")
_LEVEL_HIGH_RE = re.compile(r"\b(?:Level|Rank) (\d+) or (?:higher|more)\b")
_LEVEL_EQ_RE = re.compile(r"\b(?:Level|Rank) (\d+)\b(?! or)")
_QTY_RE = re.compile(r"^(?:up to |exactly |any number of |all |each |both |the |another |other |)"
                     r"(?:\d+|a|an|one|two|three|four|five)?\s*", re.I)
_EXCEPT_RE = re.compile(r",?\s*(?:except|other than|besides)\s+((?:" + _Q + r"\d+" + _QEND + r"(?:,? (?:or|and) )?)+)")
_MENTIONS_RE = re.compile(r"\b(?:that|which) (?:mentions?|lists?|has) ((?:" + _Q + r"\d+" + _QEND +
                          r"(?:,? (?:or|and) )?)+|it|them)")
_ALT_SPLIT_RE = re.compile(r",? or (?=(?:\d+|a|an|one) )")

ParseCtx = Dict[str, object]


@dataclass
class Resolver:
    """Resolves quoted terms to card ids / archetype keys."""
    name_to_id: Dict[str, int]
    archetypes: Set[str]

    def classify(self, term: str, following: str) -> Tuple[Optional[int], Optional[str]]:
        is_noun = bool(_ARCH_NOUN_RE.match(following))
        card = self.name_to_id.get(term)
        arch = term if term in self.archetypes else None
        if arch and (is_noun or card is None):
            return None, arch
        if card is not None:
            return card, None
        return None, arch


class _Text:
    """Card text with quoted terms replaced by placeholders."""

    def __init__(self, raw: str):
        text = raw.replace("\r", "").replace("\u201c", '"').replace("\u201d", '"').replace("''", '"')
        text = re.sub(r"\bGraveyard\b", "GY", text)
        text = re.sub(r"\bgraveyard\b", "GY", text)
        text = text.replace("Spell Card", "Spell").replace("Trap Card", "Trap").replace("Spell/Trap Card", "Spell/Trap")
        text = text.replace("(s)", "s").replace("Monster Card", "monster")
        self.quotes: List[str] = []

        def repl(m: re.Match) -> str:
            self.quotes.append(m.group(1))
            return f"{_Q}{len(self.quotes) - 1}{_QEND}"

        self.text = re.sub(r'"([^"\n]{1,80})"', repl, text)

    def quoted(self, s: str) -> List[Tuple[int, str]]:
        return [(int(m.group(1)), self.quotes[int(m.group(1))]) for m in _PLACEHOLDER_RE.finditer(s)]


def _split_top(text: str, seps: Tuple[str, ...]) -> List[str]:
    out, cur, i = [], [], 0
    while i < len(text):
        for sep in seps:
            if text.startswith(sep, i):
                out.append("".join(cur))
                cur = []
                i += len(sep)
                break
        else:
            cur.append(text[i])
            i += 1
    out.append("".join(cur))
    return [s.strip() for s in out if s.strip()]


def _sentences(text: str) -> List[Tuple[str, bool]]:
    """(sentence, is_bullet) in reading order."""
    out: List[Tuple[str, bool]] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        bullet = line.startswith("\u25cf") or line.startswith("*")
        if bullet:
            line = line.lstrip("\u25cf* ").strip()
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(\u27e6])", line)
        for i, p in enumerate(parts):
            p = p.strip()
            if p:
                out.append((p, bullet and i == 0))
    return out


class CardTextParser:
    def __init__(self, resolver: Resolver):
        self.r = resolver
        self._target: Optional[Tuple[Pred, str]] = None

    # ------------------------------------------------------------------ objects
    def parse_object(self, phrase: str, t: _Text, own_id: int = 0, pronoun_names: Iterable[int] = ()) -> Optional[Pred]:
        phrase = phrase.strip().rstrip(",")
        if not phrase:
            return None
        low = phrase.lower()
        if low.startswith("this card") or low.startswith("this face-up card") or low == "itself":
            return SELF
        if re.match(r"^(?:it|them|that card|that monster|those cards|those monsters|the targets?|that target|"
                     r"1 of them|one of them|the revealed card|the excavated card|that face-up card)\b", low):
            return None
        alts = _ALT_SPLIT_RE.split(phrase)
        if len(alts) > 1:
            preds = [p for p in (self._simple(a, t, own_id, pronoun_names) for a in alts) if p]
            if not preds:
                return None
            return preds[0] if len(preds) == 1 else ("any",) + tuple(sorted(set(preds)))
        return self._simple(phrase, t, own_id, pronoun_names)

    def _simple(self, phrase: str, t: _Text, own_id: int, pronoun_names: Iterable[int]) -> Optional[Pred]:
        whose = ""
        if re.search(r"your opponent(?:'s| controls)|opponent's|your opponent has", phrase):
            whose = "opp"
        elif re.search(r"\byou control\b|\byour\b", phrase):
            whose = "you"
        excepts: List[int] = []
        m = _EXCEPT_RE.search(phrase)
        if m:
            for _, term in t.quoted(m.group(1)):
                cid = self.r.name_to_id.get(term)
                if cid:
                    excepts.append(cid)
            phrase = phrase[:m.start()] + phrase[m.end():]
        mentions: List[int] = []
        m = _MENTIONS_RE.search(phrase)
        if m:
            if m.group(1) in ("it", "them"):
                mentions.extend(pronoun_names)
            else:
                for _, term in t.quoted(m.group(1)):
                    cid = self.r.name_to_id.get(term)
                    if cid:
                        mentions.append(cid)
            phrase = phrase[:m.start()]
        names: List[int] = []
        arch: List[str] = []
        for m in _PLACEHOLDER_RE.finditer(phrase):
            term = t.quotes[int(m.group(1))]
            cid, a = self.r.classify(term, phrase[m.end():m.end() + 40])
            if cid is not None and cid != own_id:
                names.append(cid)
            elif cid == own_id and cid is not None:
                names.append(cid)
            elif a:
                arch.append(a)
        bare = _PLACEHOLDER_RE.sub(" ", phrase)
        stats = {"ATK": [-1, -1], "DEF": [-1, -1]}
        for m in re.finditer(r"(\d+) or (more|higher|less|lower) (ATK|DEF)", bare):
            v, d, st = int(m.group(1)), m.group(2), m.group(3)
            stats[st][0 if d in ("more", "higher") else 1] = v
        for m in re.finditer(r"\bwith (\d+) (ATK|DEF)\b|\band (\d+) (ATK|DEF)\b", bare):
            v = int(m.group(1) or m.group(3))
            st = m.group(2) or m.group(4)
            stats[st] = [v, v]
        bare = re.sub(r"\bwith (?:\d+ or (?:less|more|higher|lower) |)(?:ATK|DEF)\b.*$|\bwith \d+ (?:ATK|DEF)\b.*$|"
                      r"\bwith (?:\d+ |)(?:or (?:less|more) )?(?:original )?(?:ATK|DEF).*$|\bwith \d+ or (?:less|more) .*$",
                      "", bare)
        attrs = V.bits_of(_ATTR_RE.findall(bare), V.ATTRIBUTES)
        races = V.bits_of((r.replace("-Type", "") for r in _RACE_RE.findall(bare)), V.RACES)
        kinds = req = excl = 0
        rest = bare
        for pat, any_of, all_of, none_of in _KIND_PATTERNS:
            if pat.search(rest):
                if any_of == V.MONSTER and kinds and not (kinds & V.MONSTER):
                    pass
                else:
                    kinds |= any_of
                req |= all_of
                excl |= none_of
                rest = pat.sub(" ", rest)
        if req & (V.SPELL | V.TRAP | V.MONSTER):
            req &= ~(V.SPELL | V.TRAP | V.MONSTER)
        lo = hi = 0
        m = _LEVEL_LOW_RE.search(bare)
        if m:
            lo, hi = 1, int(m.group(1))
        else:
            m = _LEVEL_HIGH_RE.search(bare)
            if m:
                lo, hi = int(m.group(1)), 13
            else:
                m = _LEVEL_EQ_RE.search(bare)
                if m:
                    lo = hi = int(m.group(1))
        has_stats = any(v != -1 for pair in stats.values() for v in pair)
        if lo or attrs or races or has_stats:
            kinds |= V.MONSTER if not kinds else 0
        if not (names or arch or mentions or attrs or races or kinds or req or excl or lo):
            if re.search(r"\bcards?\b", bare):
                return simple_pred(whose=whose, except_names=excepts)
            return None
        return simple_pred(names, arch, mentions, attrs, races, kinds, req, excl, lo, hi, excepts, whose,
                           stats["ATK"][0], stats["ATK"][1], stats["DEF"][0], stats["DEF"][1])

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _loc(text: str) -> int:
        loc = 0
        for word, bit in V.LOCATION_WORDS:
            if word in text:
                loc |= bit
                text = text.replace(word, " ")
        return loc

    _PRONOUN_RE = re.compile(r"^(?:it|them|that card|that monster|those cards|those monsters|the targets?|"
                             r"that target|that face-up card)\b")

    def _obj(self, obj: str) -> str:
        """Object text with a pronoun replaced by the targeted object (for side checks)."""
        if self._target is not None and self._PRONOUN_RE.match(obj.strip()):
            return self._target[1]
        return obj

    def _add(self, out: CardAnalysis, code: int, part: int, obj: str, t: _Text, own_id: int, src: str = "",
             opp: Optional[bool] = None, snippet: str = "", pron: Iterable[int] = ()) -> Optional[Pred]:
        pred = self.parse_object(obj, t, own_id, pron)
        if pred is None and self._target is not None and self._PRONOUN_RE.match(obj.strip()):
            pred, tobj = self._target
            if opp is None:
                opp = "opponent" in tobj
        if pred is None:
            return None
        if opp is None:
            opp = bool(re.search(r"opponent", obj + " " + src)) and not re.search(r"\byour (?:Deck|GY|hand)\b", src)
        out.actions.append(Action(code, part, pred, self._loc(src), opp, _restore(snippet or obj, t)[:160]))
        return pred

    # ------------------------------------------------------------------ main entry
    def analyse(self, card_id: int, name: str, desc: str, kind: int) -> CardAnalysis:
        out = CardAnalysis()
        t = _Text(desc or "")
        text = t.text
        own_names = {cid for cid in [self.r.name_to_id.get(name)] if cid}
        own_id = card_id
        # explicit mentions: quoted card names other than itself
        for idx, term in enumerate(t.quotes):
            cid = self.r.name_to_id.get(term)
            following = text.split(f"{_Q}{idx}{_QEND}", 1)[-1][:40]
            c2, a = self.r.classify(term, following)
            if a:
                out.arch_refs.add(a)
            if cid and term != name and cid not in own_names and c2 is not None:
                out.mentions.add(cid)
        sections = re.split(r"\[\s*(?:Pendulum Effect|Monster Effect|Flavor Text)\s*\]", text)
        body = " \n".join(s for s in sections if s.strip())
        # Extra Deck / Ritual materials on the first line
        if kind & (V.FUSION | V.SYNCHRO | V.XYZ | V.LINK):
            first, _, rest = body.strip().partition("\n")
            if not rest and "." in first:
                # older texts: materials then sentence(s) on one line
                m = re.match(r"^([^.]*?(?:monsters?|Monsters?|" + _Q + r"\d+" + _QEND + r"))(?:\s|$)", first)
                first, rest = (m.group(1), first[m.end():]) if m else (first, "")
            self._materials(out, first, t, own_id)
            body = rest
        if re.search(r"Cannot be Normal Summoned/Set", body):
            out.flags |= V.F_CANNOT_NS
        if re.search(r"(?:must|Must) (?:first )?be (?:Special Summoned|Fusion Summoned|Ritual Summoned)"
                     r"[^.]*?(?:by|with)", body) and kind & V.FUSION and not re.search(r"Polymerization|Fusion Summon",
                                                                                      body.split(".")[0]):
            out.flags |= V.F_CONTACT_FUSION
        if kind & V.NORMAL and not kind & V.EFFECT:
            out.flags |= V.F_NO_EFFECT
            return out
        describing = False
        for sentence, bullet in _sentences(body):
            if not bullet:
                describing = bool(re.search(r"any of these effects|includes? (?:any|one) of", sentence))
            elif describing:
                continue   # bullet list describes what is negated, not what this card does
            self._sentence(out, sentence, bullet, t, own_id, kind)
        # derived flags
        codes = {a.code for a in out.actions}
        if V.R_HAND_TRAP in codes:
            out.flags |= V.F_HAND_TRAP
        if kind & V.S_FIELD:
            out.flags |= V.F_FIELD_UNIQUE
        if kind & (V.TRAP | V.S_QUICK) or out.flags & V.F_QUICK:
            out.flags |= V.F_TRAP_SPEED
        gy = sum(1 for a in out.actions if a.code in (V.E_GY_EFFECT, V.A_REVIVE, V.A_SALVAGE, V.E_SENT_GY,
                                                       V.E_IN_GY, V.A_COST_BANISH_GY))
        if gy >= 2:
            out.flags |= V.F_GY_RELIANT
        return out

    def _materials(self, out: CardAnalysis, line: str, t: _Text, own_id: int) -> None:
        line = line.strip().rstrip(".")
        if not line or len(line) > 220:
            return
        including = None
        m = re.search(r",\s*including (?:at least )?(.+)$", line)
        if m:
            including = m.group(1)
            line = line[:m.start()]
        comps = _split_top(line, (" + ", ", ", " and "))
        if including:
            comps.append(including)
        for comp in comps:
            m = re.match(r"^(\d+)(\+)?(?:\s*-\s*(\d+))?\s+(.*)$", comp)
            if m:
                lo = int(m.group(1))
                hi = 0 if m.group(2) else int(m.group(3) or m.group(1))
                desc = m.group(4)
            else:
                lo, hi, desc = 1, 1, comp
            if not re.search(r"monster|Monster|Tuner|" + _Q, desc):
                continue
            pred = self.parse_object(desc if re.search(r"monster|Monster|Tuner", desc) else desc + " monster", t,
                                     own_id)
            if pred and pred != SELF:
                out.materials.append(Material(pred, lo, hi))

    def _sentence(self, out: CardAnalysis, s: str, bullet: bool, t: _Text, own_id: int, kind: int) -> None:
        # Split condition / cost / effect on top-level ':' and ';'
        cond, cost, eff = "", "", s
        if ":" in s and not s.lower().startswith(("(this card", "this card's name")):
            head, _, tail = s.partition(":")
            if len(head) < 260:
                cond, eff = head, tail
        if ";" in eff:
            a, _, b = eff.partition(";")
            cost, eff = a, b
        if bullet and not cond and not cost:
            pass
        quick = "(Quick Effect)" in s
        if quick:
            out.flags |= V.F_QUICK
        self._target = None
        tm = re.search(r"\b[Tt]arget (?P<obj>[^;]+)", cost)
        if tm:
            tobj = re.split(r",? and (?=\d|a |an )", tm.group("obj"))[0]
            tpred = self.parse_object(tobj, t, own_id)
            if tpred is not None:
                self._target = (tpred, tobj)
        # ---------------------------------------------------- triggers / conditions
        self._conditions(out, cond, s, t, own_id)
        # ---------------------------------------------------- costs (targets are not costs)
        if cost:
            cost_only = re.split(r"\bthen target\b|\b(?:You can )?target\b", cost)[0]
            self._verbs(out, cost_only, V.P_COST, t, own_id, kind, cond)
            if re.search(r"\bdiscard this card\b|\bsend this card from your hand to the GY\b|"
                         r"\breveal this card in your hand\b|\bbanish this card from your hand\b", cost) and (
                    quick or re.search(r"opponent|either player|When a card or effect is activated", cond)):
                out.actions.append(Action(V.R_HAND_TRAP, V.P_COST, SELF, V.L_HAND, False, _restore(cost, t)[:160]))
            if re.search(r"\b(?:discard this card|send this card (?:from your hand |from the field )?to the GY|"
                         r"Tribute this card)\b", cost):
                out.actions.append(Action(V.A_SELF_GY, V.P_COST, SELF, V.L_HAND, False, _restore(cost, t)[:160]))
            if re.search(r"banish this card from your GY", cost):
                out.actions.append(Action(V.E_GY_EFFECT, V.P_COST, SELF, V.L_GY, False, _restore(cost, t)[:160]))
        # ---------------------------------------------------- effects
        part = V.P_EFF if (cond or cost or bullet) else V.P_CONT
        self._verbs(out, eff, part, t, own_id, kind, cond)
        self._restrictions(out, s, t, own_id, kind, cond or cost)
        if re.search(r"activate this card from your hand", s) and kind & V.TRAP:
            out.actions.append(Action(V.R_HAND_TRAP, V.P_CONT, SELF, V.L_HAND, False, _restore(s, t)[:160]))

    def _conditions(self, out: CardAnalysis, cond: str, s: str, t: _Text, own_id: int) -> None:
        c = cond
        sn = _restore(cond or s, t)[:160]

        def add(code: int, pred: Pred = SELF, loc: int = 0) -> None:
            out.actions.append(Action(code, V.P_COND, pred, loc, False, sn))

        if re.search(r"If this card is (?:sent|sent from [^:,]*?) to the GY(?! as)", c) or \
                re.search(r"If this card is sent to the GY(?:,| by| because)", c):
            if re.search(r"sent from the hand to the GY|sent from your hand to the GY", c):
                add(V.E_DISCARDED, SELF, V.L_HAND)
            loc = V.L_DECK if re.search(r"sent from (?:your|the) Deck to the GY", c) else 0
            add(V.E_SENT_GY, SELF, loc)
        if re.search(r"If this card is discarded", c):
            add(V.E_DISCARDED, SELF, V.L_HAND)
        if re.search(r"If this card (?:in your possession |you control |on the field |in your [^:]*? )?"
                     r"is destroyed|If this card is destroyed", c):
            add(V.E_DESTROYED)
        if re.search(r"If this card is banished", c):
            add(V.E_BANISHED)
        if re.search(r"If this card is Tributed", c):
            add(V.E_TRIBUTED)
        if re.search(r"If this card is (?:sent to the GY|banished|detached|used) as (?:\w+ )?[Mm]aterial|"
                     r"if this card is (?:sent to the GY|banished) as (?:\w+ )?[Mm]aterial|"
                     r"If this card is used as material", c):
            add(V.E_MATERIAL)
        if re.search(r"this card is in your GY|this card is in the GY|while this card is in your GY", c):
            add(V.E_GY_EFFECT, SELF, V.L_GY)
        if re.search(r"If this card is Normal Summoned(?! or)(?!/)", c) and not re.search(
                r"Normal or Special Summoned|Normal Summoned or Special|Summoned or flipped", c):
            add(V.E_NORMAL_SUMMONED)
        if re.search(r"If this card is (?:Normal or Special|Special) Summoned|If this card is Summoned|"
                     r"If this card is Normal or Flip Summoned", c):
            add(V.E_SUMMONED)
        if re.search(r"^FLIP\b", s):
            add(V.E_FLIPPED)
        for m in re.finditer(r"(?:If|When|Each time) (?:a |an |1 |another |one or more |a face-up |your |any )?"
                             r"(?P<obj>(?:(?!this card)[^:,])+?) (?:is|are|is/are) "
                             r"(?P<ev>sent (?:from [^:,]*? )?to (?:your|the) GY|destroyed|banished|Normal Summoned|"
                             r"Special Summoned|Summoned|discarded|Tributed)", c):
            ev = m.group("ev")
            code = (V.E_OTHER_SENT_GY if "GY" in ev else V.E_OTHER_DESTROYED if ev == "destroyed" else
                    V.E_OTHER_BANISHED if ev == "banished" else V.E_OTHER_SUMMONED if "Summoned" in ev else
                    V.E_OTHER_SENT_GY)
            obj = m.group("obj")
            if "opponent" in obj:
                continue
            pred = self.parse_object(obj, t, own_id)
            if pred and pred != SELF and not pred_is_trivial(pred):
                add(code, pred)
        for m in re.finditer(r"(?:If|While|while|if) you control (?:a |an |\d+ or more |another |a face-up )?"
                             r"(?P<obj>[^:,]+?)(?=:|,| and | or | while| in |$)", c):
            if re.match(r"no\b|\d+ or (?:fewer|less)", m.group("obj")) or re.search(
                    r"you control no |control no |you control fewer", m.group(0)):
                continue
            pred = self.parse_object(m.group("obj"), t, own_id)
            if pred and pred != SELF and not pred_is_trivial(pred):
                add(V.E_CONTROL, pred)
        for m in re.finditer(r"(?:If|While|if|while) (?:there (?:is|are) )?(?:\d+ or more )?(?P<obj>[^:,]+?) "
                             r"(?:is|are) in your GY", c):
            if "this card" in m.group("obj"):
                continue
            pred = self.parse_object(m.group("obj"), t, own_id)
            if pred and pred != SELF and not pred_is_trivial(pred):
                add(V.E_IN_GY, pred, V.L_GY)
        if re.search(r"(?:Each time|If|When) (?:you |a player |your opponent |either player )?(?:activates? )?"
                     r"(?:a |an )?(?:Normal |Quick-Play |Continuous |Field |Equip )?(?:Spell|Trap|Spell/Trap)s?"
                     r"(?: or effect)? (?:is |are )?(?:activated|resolves)", cond or s):
            add(V.E_SPELL_ACT)

    def _verbs(self, out: CardAnalysis, part_text: str, part: int, t: _Text, own_id: int, kind: int,
               cond: str) -> None:
        if not part_text:
            return
        p = part_text
        pron = [cid for _, term in t.quoted(p) for cid in [self.r.name_to_id.get(term)] if cid]
        # search / salvage
        for m in re.finditer(r"\b[Aa]dd (?P<obj>.+?) from (?P<src>(?:your|the|either player's) [^;]*?) "
                             r"to (?:your|the|their) hand", p):
            src = m.group("src")
            if "opponent" in src:
                continue
            code = V.A_TOHAND_EXTRA if "Extra Deck" in src else V.A_SEARCH if "Deck" in src else V.A_SALVAGE
            self._add(out, code, part, m.group("obj"), t, own_id, src, False, m.group(0), pron)
            if "Deck" in src and code != V.A_TOHAND_EXTRA and re.search(r"\bGY\b|banish", src):
                self._add(out, V.A_SALVAGE, part, m.group("obj"), t, own_id, src, False, m.group(0), pron)
        if re.search(r"\b(?:excavate|[Ll]ook at|reveal) the top", p) or re.search(r"\bthe top \d+ cards of your Deck", p):
            m = re.search(r"\breveal (?P<obj>.+?) among them", p)
            if m:
                self._add(out, V.A_SEARCH, part, m.group("obj"), t, own_id, "Deck", False, m.group(0), pron)
            m = re.search(r"\badd (?P<obj>.+?) (?:among them |from among them )?to (?:your|the) hand", p)
            if m and "Deck" in p:
                self._add(out, V.A_SEARCH, part, m.group("obj").replace("among them", ""), t, own_id, "Deck",
                          False, m.group(0), pron)
        # Special Summon
        for m in re.finditer(r"\bSpecial Summon (?P<obj>.+?)(?: (?:directly )?from (?P<src>(?:your|the|either "
                             r"player's|your opponent's) [^,;.]*?))?(?=,|;|\.|$| in (?:Attack|Defense|face)| to "
                             r"(?:your|either|its owner's|your opponent's) field| ignoring| but| and | that )", p):
            obj = m.group("obj")
            src = m.group("src") or ""
            if re.search(r"\bTokens?\b", _restore(obj, t)):
                self._add(out, V.R_TOKEN, part, obj, t, own_id, src, "opponent" in obj, m.group(0), pron)
                continue
            if obj.startswith("this card") or obj == "itself":
                loc = self._loc(src)
                if not loc:
                    if re.search(r"this card is in your GY|this card in your GY|from your GY", cond + " " + p):
                        loc = V.L_GY
                    elif re.search(r"in your hand|from your hand|this card in your hand", cond + " " + p):
                        loc = V.L_HAND
                    elif re.search(r"\bbanished\b", cond):
                        loc = V.L_BANISHED
                if loc & V.L_HAND:
                    out.flags |= V.F_SELF_SS_HAND
                if loc & (V.L_GY | V.L_BANISHED):
                    out.flags |= V.F_SELF_SS_GY
                continue
            if "opponent" in src:
                continue
            loc = self._loc(src)
            if not loc:
                continue
            for code, bit in ((V.A_RECRUIT, V.L_DECK), (V.A_REVIVE, V.L_GY | V.L_BANISHED),
                              (V.A_SS_HAND, V.L_HAND), (V.A_SS_EXTRA, V.L_EXTRA)):
                if loc & bit:
                    self._add(out, code, part, obj, t, own_id, src, False, m.group(0), pron)
        # Summon procedures in effects
        for verb, code in (("Fusion Summon", V.A_FUSION), ("Synchro Summon", V.A_SYNCHRO), ("Xyz Summon", V.A_XYZ),
                           ("Link Summon", V.A_LINK), ("Ritual Summon", V.A_RITUAL)):
            for m in re.finditer(r"\b" + verb + r" (?P<obj>(?:\d+|a|an|one|any|that|this card)[^;.]*?)"
                                 r"(?= from your Extra Deck| from your hand| using| by|,|;|\.|$| with)", p):
                obj = m.group("obj")
                if obj.startswith("this card"):
                    continue
                self._add(out, code, part, obj, t, own_id, "Extra Deck", False, m.group(0), pron)
        m = re.search(r"(?:This card is used to|can be used to) Ritual Summon (?P<obj>[^.]+)", p)
        if m:
            self._add(out, V.A_RITUAL, part, m.group("obj"), t, own_id, "hand", False, m.group(0), pron)
        # send to GY
        for m in re.finditer(r"\bsend (?P<obj>.+?) from (?P<src>(?:your|the) [^;.]*?) to the GY", p):
            obj, src = m.group("obj"), m.group("src")
            if obj.startswith("this card"):
                continue
            loc = self._loc(src)
            code = V.A_MILL if loc & (V.L_DECK | V.L_EXTRA) else V.A_DUMP
            self._add(out, code, part, obj, t, own_id, src, False, m.group(0), pron)
        for m in re.finditer(r"\bsend (?P<obj>(?:\d+|all|a|an)[^;.]*?) to the GY", p):
            obj = m.group("obj")
            if " from " in obj:
                continue
            if "opponent" in obj:
                self._add(out, V.R_SEND_OPP, part, obj, t, own_id, "field", True, m.group(0), pron)
            elif "you control" in obj or "your " in obj:
                self._add(out, V.A_DUMP, part, obj, t, own_id, "field", False, m.group(0), pron)
        # discard
        for m in re.finditer(r"\b[Dd]iscard (?P<obj>(?:\d+|a|an|one|this card|your entire hand|that card)[^;.]*?)"
                             r"(?=,|;|\.|$| and | then| to )", p):
            obj = m.group("obj")
            if obj.startswith("this card"):
                continue
            if obj.startswith("your entire hand"):
                obj = "1 card"
            self._add(out, V.A_DISCARD, part, obj, t, own_id, "hand", False, m.group(0), pron)
        # gerund costs of summoning procedures ("by banishing 3 Pyro monsters from your GY")
        for m in re.finditer(r"\bby (?P<verb>banishing|sending|Tributing|discarding|shuffling|returning) "
                             r"(?P<obj>[^;.]+?)(?: from (?P<src>[^;.]*?))?(?=,|;|\.|$| to | and | into )", p):
            verb = m.group("verb")
            code = {"banishing": V.A_BANISH_OWN, "sending": V.A_DUMP, "Tributing": V.A_TRIBUTE,
                    "discarding": V.A_DISCARD, "shuffling": V.A_SHUFFLE_BACK,
                    "returning": V.A_SHUFFLE_BACK}[verb]
            self._add(out, code, V.P_COST, m.group("obj"), t, own_id, m.group("src") or "", False, m.group(0), pron)
        # banish
        for m in re.finditer(r"\b[Bb]anish (?P<obj>(?:\d+|a|an|one|all|up to|any number|this card|that card|"
                             r"cards|monsters|it|them|the top)[^;.]*?)(?: from (?P<src>(?:your|the|either player's|"
                             r"your opponent's) [^,;.]*?))?(?=,|;|\.|$| and | then| face-down| until)", p):
            obj, src = m.group("obj"), m.group("src") or ""
            if obj.startswith("this card"):
                continue
            o2 = self._obj(obj)
            if "opponent" in o2 or "opponent" in src or "on the field" in o2 or "either player" in src:
                self._add(out, V.R_BANISH_OPP, part, obj, t, own_id, src, True, m.group(0), pron)
            else:
                self._add(out, V.A_BANISH_OWN, part, obj, t, own_id, src, False, m.group(0), pron)
                if part == V.P_COST and "GY" in src:
                    self._add(out, V.A_COST_BANISH_GY, part, obj, t, own_id, src, False, m.group(0), pron)
        # destroy
        for m in re.finditer(r"\b[Dd]estroy (?P<obj>(?:\d+|a|an|one|all|up to|that|those|it|them|both|as many|"
                             r"Spells|Traps|Spells/Traps|monsters|cards|face-up|face-down)"
                             r"[^;.]*?)(?=,|;|\.|$| and | then)", p):
            obj = m.group("obj")
            o2 = self._obj(obj)
            if re.search(r"opponent|on the field|either", o2) or (o2 == obj and obj.startswith(
                    ("that", "it", "them", "those", "both"))):
                self._add(out, V.R_DESTROY_OPP, part, o2 if ("opponent" in o2 or "field" in o2) else "1 card",
                          t, own_id, "field", True, m.group(0), pron)
            elif "you control" in o2 or "your hand" in o2 or "your Deck" in o2:
                self._add(out, V.A_DESTROY_OWN, part, obj, t, own_id, "field", False, m.group(0), pron)
        # Tribute (cost)
        for m in re.finditer(r"\bTribute (?P<obj>(?:\d+|a|an|one|this card)[^;.]*?)(?=,|;|\.|$| and | then| to )",
                             p):
            if m.group("obj").startswith("this card"):
                continue
            self._add(out, V.A_TRIBUTE, part, m.group("obj"), t, own_id, "field", False, m.group(0), pron)
        # negate
        if re.search(r"\bnegate (?:the activation|that activation|the effects?|its effects?|that effect|that card's "
                     r"effect|the Summon|that Summon|their effects|the activated effects?|that monster's effects?|"
                     r"the effects of|any effects)", p) and not re.search(r"negate the attack\b", p):
            out.actions.append(Action(V.R_NEGATE, part, simple_pred(whose="opp"), 0, True, _restore(p, t)[:160]))
        # bounce / spin / control
        for m in re.finditer(r"\breturn (?P<obj>[^;.]+?) to the hand", p):
            o2 = self._obj(m.group("obj"))
            if "opponent" in o2 or "on the field" in o2:
                self._add(out, V.R_BOUNCE_OPP, part, m.group("obj"), t, own_id, "field", True, m.group(0), pron)
        for m in re.finditer(r"\bshuffle (?P<obj>[^;.]+?) into the (?:Main )?Deck", p):
            obj = self._obj(m.group("obj"))
            if "opponent" in obj or "on the field" in obj:
                self._add(out, V.R_SPIN_OPP, part, obj, t, own_id, "field", True, m.group(0), pron)
            elif re.search(r"\byour (?:GY|banished)|from your GY|banished", obj):
                self._add(out, V.A_SHUFFLE_BACK, part, obj, t, own_id, obj, False, m.group(0), pron)
        if re.search(r"\btake control of\b|\bgain control of\b", p):
            out.actions.append(Action(V.R_CONTROL_OPP, part, simple_pred(whose="opp"), 0, True, _restore(p, t)[:160]))
        m = re.search(r"\bdraw (\d+|a|one|two|three) cards?", p)
        if m:
            out.actions.append(Action(V.R_DRAW, part, simple_pred(), V.L_DECK, False, _restore(m.group(0), t)))
        # place / Set from Deck
        for m in re.finditer(r"\b(?:[Pp]lace|Set) (?P<obj>(?:\d+|a|an|one)[^;.]*?) (?:directly )?from "
                             r"(?P<src>your [^,;.]*?)(?: face-up| face-down|,|;|\.|$| in | on | to )", p):
            self._add(out, V.A_PLACE, part, m.group("obj"), t, own_id, m.group("src"), False, m.group(0), pron)
        for m in re.finditer(r"\b[Ee]quip (?P<obj>(?:\d+|a|an|one)[^;.]*?) from (?P<src>your [^,;.]*?) to", p):
            self._add(out, V.A_EQUIP, part, m.group("obj"), t, own_id, m.group("src"), False, m.group(0), pron)
        for m in re.finditer(r"\battach (?P<obj>(?:\d+|a|an|one)[^;.]*?)(?: from (?P<src>your [^,;.]*?))? to "
                             r"(?:this card|it|1|a|an|that)", p):
            self._add(out, V.A_ATTACH, part, m.group("obj"), t, own_id, m.group("src") or "", False, m.group(0), pron)
        for m in re.finditer(r"\breveal (?P<obj>(?:\d+|a|an|one)[^;.]*?) in your hand", p):
            self._add(out, V.A_REVEAL, part, m.group("obj"), t, own_id, "hand", False, m.group(0), pron)
        # protection
        for m in re.finditer(r"(?P<obj>(?:[^.;:,]*?)) (?:cannot be (?:destroyed|targeted)|are unaffected|is "
                             r"unaffected|cannot be (?:Tributed|banished|returned))", p):
            obj = m.group("obj").strip()
            obj = re.sub(r"^(?:Once per turn|Monsters?|During [^,]+|While [^,]+|If [^,]+|the first time )?,?\s*", "",
                         obj) or m.group("obj")
            if re.search(r"\bthis card\b", m.group("obj")) and not re.search(r"monsters|cards", m.group("obj")):
                out.actions.append(Action(V.R_PROTECT_SELF, part, SELF, 0, False, _restore(m.group(0), t)[:160]))
            elif "opponent" not in obj:
                self._add(out, V.R_PROTECT, part, m.group("obj"), t, own_id, "field", False, m.group(0), pron)
        if re.search(r"\binflict (?:\d+ )?damage\b|\binflict damage\b", p):
            out.actions.append(Action(V.R_BURN, part, simple_pred(whose="opp"), 0, True, ""))
        # floodgates
        if re.search(r"(?:any|Any) (?:card|monster)s? sent to (?:the|your opponent's|either player's) GY "
                     r"(?:is|are) banished instead|banish all cards in (?:both|each|your) GY|cards in the GY cannot|"
                     r"neither player can activate[^.]*GY|cannot activate[^.]*effects? in the GY", p):
            out.actions.append(Action(V.R_GY_HATE, part, simple_pred(), V.L_GY, True, _restore(p, t)[:160]))
        if re.search(r"Neither player can Special Summon|neither player can Special Summon", p):
            out.actions.append(Action(V.R_SS_FLOODGATE, part, simple_pred(), 0, True, _restore(p, t)[:160]))
        if re.search(r"(?:gains?|loses?) (?:\d+ )?ATK|ATK becomes", p):
            out.actions.append(Action(V.R_ATK_MOD, part, simple_pred(), 0, False, ""))

    def _restrictions(self, out: CardAnalysis, s: str, t: _Text, own_id: int, kind: int, has_activation: str) -> None:
        for m in re.finditer(r"(?:[Yy]ou|[Yy]ou also) cannot Special Summon(?: any)?(?: monsters?)?(?P<extra> from the "
                             r"Extra Deck)?(?P<turn1>(?: for the rest of this turn| the turn you [^,]*?| this turn))?,? "
                             r"except (?P<obj>.+?)(?P<tail>(?:,[^.]*)?(?:\.|$))", s):
            obj = m.group("obj")
            obj = re.sub(r",? (?:the turn you|for the rest of this turn|during the turn).*$", "", obj)
            pred = self.parse_object(obj if re.search(r"monster|Monster|" + _Q, obj) else obj + " monsters", t,
                                     own_id)
            if pred is None or pred == SELF:
                continue
            scope = V.S_SS_EXTRA if m.group("extra") else V.S_SS_ALL
            out.restrictions.append(Restriction(scope, pred, self._temporal(s, kind, has_activation),
                                                _restore(m.group(0), t)[:200]))
        for m in re.finditer(r"[Yy]ou cannot Special Summon monsters from the Extra Deck(?P<rest>[^.]*?), except "
                             r"(?P<obj>[^,.]+)", s):
            if any(r.text.startswith(_restore(m.group(0), t)[:40]) for r in out.restrictions):
                continue
            pred = self.parse_object(m.group("obj"), t, own_id)
            if pred and pred != SELF and not any(r.pred == pred and r.scope == V.S_SS_EXTRA
                                                 for r in out.restrictions):
                out.restrictions.append(Restriction(V.S_SS_EXTRA, pred, self._temporal(s, kind, has_activation),
                                                    _restore(m.group(0), t)[:200]))
        for m in re.finditer(r"[Yy]ou cannot activate (?:monster effects|the effects of monsters|cards or effects|"
                             r"the effects of monsters you control)[^.]*?, except (?:the effects of |those of )?"
                             r"(?P<obj>[^,.]+)", s):
            pred = self.parse_object(m.group("obj"), t, own_id)
            if pred and pred != SELF:
                out.restrictions.append(Restriction(V.S_ACTIVATE, pred, self._temporal(s, kind, has_activation),
                                                    _restore(m.group(0), t)[:200]))
        if re.search(r"[Yy]ou cannot Special Summon(?: monsters)?(?: for the rest of this turn)?(?:\.|$| the turn)", s) \
                and "except" not in s:
            out.restrictions.append(Restriction(V.S_SS_ALL, simple_pred(names=(-1,)),
                                                self._temporal(s, kind, has_activation), _restore(s, t)[:200]))
        if re.search(r"[Yy]ou cannot conduct your Battle Phase", s):
            out.restrictions.append(Restriction(V.S_ATTACK, simple_pred(names=(-1,)),
                                                self._temporal(s, kind, has_activation), _restore(s, t)[:200]))

    @staticmethod
    def _temporal(s: str, kind: int, has_activation: str) -> int:
        if re.search(r"the turn you|for the rest of this turn|this turn|during the turn|until the end of (?:this|the)"
                     r" turn|until the end of your opponent's turn|until the end of the next turn", s):
            return V.T_TURN
        if re.search(r"\bwhile\b|\bWhile\b", s):
            return V.T_WHILE
        if not has_activation and kind & (V.S_CONT | V.S_FIELD | V.MONSTER):
            return V.T_WHILE
        if re.search(r"Must be|must be|Cannot be Special Summoned", s):
            return V.T_PERMANENT
        return V.T_UNKNOWN


def pred_is_trivial(p: Pred) -> bool:
    return p[0] == "p" and not any(p[1:12]) and all(v == -1 for v in p[13:17])


def _restore(s: str, t: _Text) -> str:
    return _PLACEHOLDER_RE.sub(lambda m: '"' + t.quotes[int(m.group(1))] + '"', s).strip()


def make_parser(name_to_id: Dict[str, int], archetypes: Iterable[str]) -> CardTextParser:
    return CardTextParser(Resolver(name_to_id, set(archetypes)))


def kind_for_card(type_str: str, frame: str, race: str, typeline: Optional[List[str]] = None) -> int:
    k = V.kind_from_api(type_str, frame, race)
    if typeline and k & V.MONSTER:
        tl = set(typeline)
        if "Effect" in tl:
            k |= V.EFFECT
            k &= ~V.NORMAL
        elif k & (V.FUSION | V.SYNCHRO | V.XYZ | V.LINK | V.RITUAL) and "Normal" not in tl:
            k &= ~V.EFFECT
        if "Tuner" in tl:
            k |= V.TUNER
    return k


PredicateMatcher = Callable[[Pred], object]
