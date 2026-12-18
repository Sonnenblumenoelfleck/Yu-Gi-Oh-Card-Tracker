"""Monster classification and Summoning-mechanic constraints for the Deck Generator / Advisor.

Classifications are independent flags, so hybrids are handled consistently:
an "Effect Synchro Pendulum" monster is excluded when *any* of Effect, Synchro or Pendulum is
forbidden. Normal and Effect Monsters can be allowed or forbidden; Ritual, Fusion, Synchro,
Xyz, Pendulum and Link can additionally be *required*.

Monster classification is kept separate from *summoning focus* preferences (Normal Summon,
Tribute Summon, Special Summon, ...), which only influence optimisation weights.

A required mechanic must be meaningfully usable (see :func:`requirement_report`), not just
represented by one monster.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np

from . import vocab as V

CLASSES = ["normal", "effect", "ritual", "fusion", "synchro", "xyz", "pendulum", "link"]
ADVANCED = ["ritual", "fusion", "synchro", "xyz", "pendulum", "link"]
CLASS_BITS = {"normal": V.NORMAL, "effect": V.EFFECT, "ritual": V.RITUAL, "fusion": V.FUSION,
              "synchro": V.SYNCHRO, "xyz": V.XYZ, "pendulum": V.PENDULUM, "link": V.LINK}
CLASS_LABELS = {"normal": "Normal Monsters", "effect": "Effect Monsters", "ritual": "Ritual Monsters",
                "fusion": "Fusion Monsters", "synchro": "Synchro Monsters", "xyz": "Xyz Monsters",
                "pendulum": "Pendulum Monsters", "link": "Link Monsters"}
FOCUS = {"normal_summon": "Normal Summon-focused", "tribute": "Tribute Summon-focused",
         "special": "Special Summon-focused", "ritual": "Ritual-focused", "fusion": "Fusion-focused",
         "synchro": "Synchro-focused", "xyz": "Xyz-focused", "pendulum": "Pendulum-focused", "link": "Link-focused"}
# Spells/Traps that only serve one mechanic (e.g. Ritual Spells, Fusion Spells) are judged by
# the optimiser (dead-card penalty), not removed by the classification filter.
FIRST_MECHANIC_ERA = {"synchro": "5D's", "xyz": "ZEXAL", "pendulum": "ARC-V", "link": "VRAINS"}


@dataclass
class MechanicRules:
    states: Dict[str, str] = field(default_factory=lambda: {c: "allowed" for c in CLASSES})
    extra_deck: str = "auto"            # auto | none | max
    extra_max: int = 15
    focus: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "MechanicRules":
        d = dict(d or {})
        states = {c: "allowed" for c in CLASSES}
        for k, v in (d.get("states") or {}).items():
            if k in states and v in ("allowed", "required", "forbidden"):
                if v == "required" and k not in ADVANCED:
                    v = "allowed"
                states[k] = v
        r = cls(states=states, extra_deck=d.get("extra_deck", "auto"), extra_max=int(d.get("extra_max", 15)),
                focus=[f for f in d.get("focus") or [] if f in FOCUS])
        if r.extra_deck == "none":
            for c in ("fusion", "synchro", "xyz", "link"):
                if r.states[c] == "required":
                    r.states[c] = "allowed"   # reported as a conflict by validate()
        return r

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def forbidden_bits(self) -> int:
        bits = 0
        for c, st in self.states.items():
            if st == "forbidden":
                bits |= CLASS_BITS[c]
        if self.extra_deck == "none":
            bits |= V.EXTRA
        return bits

    def required(self) -> List[str]:
        return [c for c in ADVANCED if self.states.get(c) == "required"]

    def extra_limit(self) -> int:
        if self.extra_deck == "none":
            return 0
        return max(0, min(15, int(self.extra_max)))

    def validate(self) -> List[str]:
        errs = []
        if self.extra_deck == "none":
            for c in ("fusion", "synchro", "xyz", "link"):
                if (self.states.get(c) == "required"):
                    errs.append(f"{CLASS_LABELS[c]} are required but the Extra Deck is disabled.")
        if self.states.get("normal") == "forbidden" and self.states.get("effect") == "forbidden" and \
                all(self.states.get(c) == "forbidden" for c in ADVANCED):
            errs.append("Every monster classification is forbidden.")
        return errs

    def allowed_mask(self, kind: np.ndarray) -> np.ndarray:
        """True for cards permitted by the classification rules (Spells/Traps always pass)."""
        bits = self.forbidden_bits()
        monster = (kind & V.MONSTER) != 0
        return ~monster | ((kind & bits) == 0)


def classes_of(kind: int) -> List[str]:
    if not kind & V.MONSTER:
        return []
    return [c for c in CLASSES if kind & CLASS_BITS[c]]


def requirement_report(rules: MechanicRules, ix, pool_idx: np.ndarray, copies: np.ndarray) -> Dict[str, Any]:
    """Can each required mechanic be meaningfully used with this pool? (before generation)."""
    out: Dict[str, Any] = {}
    kind = ix.kind[pool_idx]
    level = ix.level[pool_idx]
    main = (kind & V.MONSTER) != 0
    main &= (kind & V.EXTRA) == 0
    for mech in rules.required():
        bit = CLASS_BITS[mech]
        members = pool_idx[(kind & bit) != 0]
        info: Dict[str, Any] = {"cards": int(members.size), "ok": False, "reason": ""}
        if members.size == 0:
            era = FIRST_MECHANIC_ERA.get(mech)
            info["reason"] = (f"No eligible {CLASS_LABELS[mech]} in the selected pool"
                              + (f" (the mechanic was introduced in the {era} era)" if era else "") + ".")
            out[mech] = info
            continue
        if mech == "synchro":
            tuners = int(copies[main & ((kind & V.TUNER) != 0)].sum())
            info["tuners"] = tuners
            info["ok"] = tuners >= 3 and members.size >= 2
            if not info["ok"]:
                info["reason"] = f"{members.size} Synchro Monster(s) and {tuners} Tuner copies; at least 2 and 3 needed."
        elif mech == "xyz":
            best = 0
            for r in set(int(x) for x in ix.level[members]):
                best = max(best, int(copies[main & (level == r)].sum()))
            info["matching_level_copies"] = best
            info["ok"] = best >= 6 and members.size >= 2
            if not info["ok"]:
                info["reason"] = f"Best Rank has {best} same-Level monster copies; at least 6 and 2 Xyz Monsters needed."
        elif mech == "fusion":
            enablers = 0
            for i in pool_idx.tolist():
                rows = ix.card_actions[i]
                if any(int(ix.a_code[r]) == V.A_FUSION for r in rows.tolist()):
                    enablers += 1
            contact = int(((ix.flags[members] & V.F_CONTACT_FUSION) != 0).sum())
            info["enablers"], info["contact"] = enablers, contact
            info["ok"] = (enablers >= 1 or contact >= 1) and members.size >= 1
            if not info["ok"]:
                info["reason"] = "No Fusion Spell or other Fusion enabler and no contact Fusion Monster in the pool."
        elif mech == "ritual":
            spells = [i for i in pool_idx.tolist() if any(int(ix.a_code[r]) == V.A_RITUAL for r in ix.card_actions[i])
                      and not ix.kind[i] & V.MONSTER]
            info["ritual_spells"] = len(spells)
            info["ok"] = bool(spells) and members.size >= 1
            if not info["ok"]:
                info["reason"] = "Ritual Monsters need a Ritual Spell; none is in the pool."
        elif mech == "pendulum":
            n = int(copies[np.isin(pool_idx, members)].sum())
            info["copies"] = n
            info["ok"] = n >= 4
            if not info["ok"]:
                info["reason"] = f"{n} Pendulum Monster copies; at least 4 needed for two Pendulum Scales and a Summon."
        elif mech == "link":
            info["ok"] = members.size >= 2
            if not info["ok"]:
                info["reason"] = "At least 2 Link Monsters are needed."
        out[mech] = info
    return out
