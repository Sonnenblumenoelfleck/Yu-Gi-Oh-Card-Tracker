"""Collection-wide strategy discovery.

Finds strategies the eligible card pool can actually support — named archetypes, but also
Type-, Attribute- and Level/Rank-based plans, Summoning mechanics (Synchro, Fusion, Ritual,
Xyz, Pendulum, Link, Tribute), Normal Monster beatdown, burn, control and Graveyard themes —
and ranks them by core size and available copies, internal relationships, support cards,
materials, starters, finishers and interaction, negative synergy and missing critical cards.
Every strategy carries the reasons it is or is not buildable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np

from src.services.advisor import vocab as V
from src.services.advisor.mechanics import MechanicRules

from .relations import ROLES, Pool, Relations

MIN_DISTINCT = 3


@dataclass
class Strategy:
    key: str
    name: str
    kind: str                    # archetype | type | attribute | rank | mechanic | theme | mixed
    core: List[int]              # pool positions, most central first
    score: float
    buildable: bool
    reasons: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)
    missing: List[int] = field(default_factory=list)       # named card ids referenced by the core, not available
    mechanic: Optional[str] = None
    archetypes: List[str] = field(default_factory=list)
    members: List[int] = field(default_factory=list)        # all pool positions that define the strategy

    def as_dict(self, pool: Pool) -> Dict[str, Any]:
        return {"key": self.key, "name": self.name, "kind": self.kind, "score": round(self.score, 3),
                "buildable": self.buildable, "reasons": self.reasons, "metrics": self.metrics,
                "core": [pool.card_id(p) for p in self.core[:12]], "missing": self.missing[:12],
                "mechanic": self.mechanic, "archetypes": self.archetypes}


def _main_mask(pool: Pool) -> np.ndarray:
    return ~pool.is_extra


def _role(rel: Relations, name: str) -> np.ndarray:
    return rel.R[:, ROLES.index(name)] > 0


def evaluate_core(pool: Pool, rel: Relations, members: np.ndarray, support: Optional[np.ndarray] = None
                  ) -> Dict[str, Any]:
    """Metrics of a candidate core (pool positions)."""
    ix = pool.ix
    main = members[~pool.is_extra[members]]
    copies = int(pool.avail[main].sum())
    inner = rel.M[np.ix_(members, members)]
    internal = float(inner.sum() / max(1, members.size))
    connected = float((inner.sum(axis=1) > 0.5).mean()) if members.size else 0.0
    starters = int(pool.avail[main][_role(rel, "starter")[main]].sum())
    searchers = int(pool.avail[main][_role(rel, "searcher")[main]].sum())
    inter = int(pool.avail[_role(rel, "interruption") | _role(rel, "removal")].sum())
    bosses = int((_role(rel, "boss")[members]).sum())
    conflicts = float(rel.C[np.ix_(members, members)].sum())
    dead = int((rel.needs_target[members] & ~rel.T[np.ix_(members, members)].any(axis=1)).sum())
    sup = int(support.size) if support is not None else 0
    return {"distinct": int(members.size), "main_copies": copies, "internal_synergy": round(internal, 3),
            "connected": round(connected, 3), "starters": starters, "searchers": searchers,
            "interaction_in_pool": inter, "bosses": bosses, "conflicts": round(conflicts, 2),
            "dead_in_core": dead, "support_cards": sup}


def _score(m: Dict[str, Any], prefer: float = 1.0) -> float:
    s = (min(1.0, m["main_copies"] / 24) * 2.0 + min(1.0, m["internal_synergy"] / 6) * 2.0 + m["connected"]
         + min(1.0, m["starters"] / 8) + min(1.0, m["searchers"] / 6) * 0.5 + min(1.0, m["bosses"] / 3) * 0.5
         + min(1.0, m["support_cards"] / 8) * 0.5 - min(1.0, m["conflicts"] / 4) - 0.1 * m["dead_in_core"])
    return max(0.0, s) * prefer


def discover(pool: Pool, rel: Relations, rules: MechanicRules, goal: str = "balanced",
             archetype: Optional[str] = None, mechanic: Optional[str] = None, limit: int = 40) -> List[Strategy]:
    ix = pool.ix
    kind = pool.kind
    main = _main_mask(pool)
    monster = (kind & V.MONSTER) != 0
    out: List[Strategy] = []
    all_pos = np.arange(pool.n)

    def central(members: np.ndarray) -> List[int]:
        if members.size == 0:
            return []
        inner = rel.M[np.ix_(members, members)].sum(axis=1) + 0.05 * rel.degree[members]
        order = np.argsort(-inner, kind="stable")
        return members[order].tolist()

    def support_for(members: np.ndarray) -> np.ndarray:
        if members.size == 0:
            return members
        rel_to = rel.M[:, members].sum(axis=1)
        rel_to[members] = 0
        return np.flatnonzero(rel_to >= 0.8)

    def add(key, name, kindname, members, prefer=1.0, mech=None, archs=(), reasons=None, force_ok=None):
        members = np.unique(np.asarray(members, dtype=np.int64))
        if members.size == 0:
            return
        sup = support_for(members)
        m = evaluate_core(pool, rel, members, sup)
        reasons = list(reasons or [])
        ok = m["distinct"] >= MIN_DISTINCT and m["main_copies"] >= 8
        if force_ok is not None:
            ok = ok and force_ok
        if m["distinct"] < MIN_DISTINCT:
            reasons.append(f"only {m['distinct']} different cards available")
        if m["main_copies"] < 8:
            reasons.append(f"only {m['main_copies']} Main Deck copies available")
        if ok:
            reasons.insert(0, f"{m['distinct']} cards ({m['main_copies']} Main Deck copies), {m['starters']} starter "
                              f"copies, {m['support_cards']} supporting cards in the pool")
        # named cards the core relies on but that are not available
        missing = []
        for p in members.tolist()[:30]:
            for target, _src in ix.mentions.get(int(pool.idx[p]), ()):
                t = ix.idx(target)
                if t is not None and t not in pool.pos and int(ix.ids[t]) not in missing:
                    missing.append(int(ix.ids[t]))
        out.append(Strategy(key, name, kindname, central(members) + [p for p in sup.tolist()
                                                                     if p not in set(members.tolist())][:8],
                            _score(m, prefer), ok, reasons, m, missing, mech, list(archs), members.tolist()))

    # ---- archetypes
    goal_arch = (archetype or "").strip()
    for ai, members in rel.arch_members.items():
        name = ix.arch_names[ai]
        if ix.arch_members[ai].size > 400:
            continue
        mm = members[main[members] | pool.is_extra[members]]
        if (main[mm].sum() < 2) and name != goal_arch:
            continue
        prefer = 3.0 if goal_arch and name == goal_arch else 1.0
        add(f"arch:{name}", f'"{name}"', "archetype", mm, prefer, archs=[name])
    # ---- Types / Attributes (generic strategies that need no named archetype). Cards of an
    # archetype that forms its own engine in this pool belong to that archetype's strategy, not
    # to a type pile (otherwise "Winged Beast monsters" would silently merge two engines).
    race = ix.race[pool.idx]
    attr = ix.attr[pool.idx]
    engine_archs = {ai for ai, members in rel.arch_members.items()
                    if ix.arch_members[ai].size <= 400 and int(main[members].sum()) >= MIN_DISTINCT}
    in_engine = np.asarray([bool(set(ix.card_arch[int(r)]) & engine_archs) for r in pool.idx.tolist()], dtype=bool)
    type_ok = ~in_engine
    for bit, rname in V.RACE_NAMES.items():
        mem = np.flatnonzero(monster & main & type_ok & ((race & bit) != 0))
        if pool.avail[mem].sum() < 12:
            continue
        add(f"race:{rname}", f"{rname} monsters", "type", mem, 0.9)
    for bit, aname in V.ATTRIBUTE_NAMES.items():
        mem = np.flatnonzero(monster & main & type_ok & ((attr & bit) != 0))
        if pool.avail[mem].sum() < 14:
            continue
        add(f"attr:{aname}", f"{aname} monsters", "attribute", mem, 0.8)
    level = ix.level[pool.idx]
    # ---- Xyz ranks
    if rules.states["xyz"] != "forbidden" and rules.extra_limit() > 0:
        for rank in range(1, 13):
            xyz = np.flatnonzero(((kind & V.XYZ) != 0) & (level == rank))
            mats = np.flatnonzero(monster & main & ((kind & V.LINK) == 0) & (level == rank))
            if xyz.size == 0 or pool.avail[mats].sum() < 8:
                continue
            add(f"rank:{rank}", f"Rank {rank} Xyz", "rank", np.concatenate([mats, xyz]),
                1.6 if mechanic == "xyz" or rules.states["xyz"] == "required" else 1.0, mech="xyz",
                reasons=[f"{int(pool.avail[mats].sum())} Level {rank} monster copies, {xyz.size} Rank {rank} Xyz"])
    # ---- Synchro
    if rules.states["synchro"] != "forbidden" and rules.extra_limit() > 0:
        tuners = np.flatnonzero(monster & main & ((kind & V.TUNER) != 0))
        syn = np.flatnonzero((kind & V.SYNCHRO) != 0)
        if tuners.size and syn.size:
            non = np.flatnonzero(monster & main & ((kind & V.TUNER) == 0) & (level <= 4) & (level > 0))
            ts = np.concatenate([tuners, syn])
            link_to = rel.M[np.ix_(non, ts)].sum(axis=1) if non.size else non
            Ts = rel.Ts if rel.Ts is not None else rel.T
            spec = (Ts[np.ix_(non, ts)].any(axis=1) | Ts[np.ix_(ts, non)].any(axis=0)) if non.size else non.astype(bool)
            ts_archs = {a for p in ts.tolist() for a in ix.card_arch[int(pool.idx[p])]}
            same_arch = np.asarray([bool(set(ix.card_arch[int(pool.idx[p])]) & ts_archs) for p in non.tolist()], bool)
            no_arch = np.asarray([not ix.card_arch[int(pool.idx[p])] for p in non.tolist()], bool)
            # non-Tuners that belong with these Tuners / Synchros: a specific link, the same
            # archetype, or an archetype-free body with a real relation - not another engine's monsters
            ok = spec | same_arch | (no_arch & (link_to >= 0.3))
            order = np.argsort(-link_to, kind="stable")
            non = non[order][ok[order]][:12]
            add("mech:synchro", "Synchro", "mechanic", np.concatenate([tuners, syn, non]),
                1.6 if mechanic == "synchro" or rules.states["synchro"] == "required" else 1.0, mech="synchro",
                reasons=[f"{int(pool.avail[tuners].sum())} Tuner copies, {syn.size} Synchro Monsters"],
                force_ok=bool(pool.avail[tuners].sum() >= 3 and syn.size >= 2))
    # ---- Fusion / Ritual (enablers + their targets)
    for mech, code, bit in (("fusion", V.A_FUSION, V.FUSION), ("ritual", V.A_RITUAL, V.RITUAL)):
        if rules.states[mech] == "forbidden":
            continue
        enablers = [p for p in all_pos.tolist() if code in {int(c) for c in ix.a_code[ix.card_actions[int(pool.idx[p])]]}]
        targets = np.flatnonzero(((kind & bit) != 0) & monster)
        if not enablers or targets.size == 0:
            continue
        reach = np.flatnonzero(rel.T[enablers].any(axis=0) & ((kind & bit) != 0))
        if reach.size == 0:
            continue
        mats = np.flatnonzero(rel.M[:, reach].sum(axis=1) > 0.3)
        add(f"mech:{mech}", mech.capitalize(), "mechanic", np.concatenate([enablers, reach, mats[:20]]),
            1.6 if mechanic == mech or rules.states[mech] == "required" else 1.0, mech=mech,
            reasons=[f"{len(enablers)} {mech.capitalize()} enabler(s) reaching {reach.size} monster(s)"])
    # ---- Link / Pendulum
    if rules.states["link"] != "forbidden" and rules.extra_limit() > 0:
        links = np.flatnonzero((kind & V.LINK) != 0)
        if links.size >= 2:
            mats = np.flatnonzero((rel.M[:, links].sum(axis=1) > 0.3) & main)
            add("mech:link", "Link", "mechanic", np.concatenate([links, mats[:24]]),
                1.5 if mechanic == "link" or rules.states["link"] == "required" else 0.8, mech="link")
    if rules.states["pendulum"] != "forbidden":
        pend = np.flatnonzero(monster & main & ((kind & V.PENDULUM) != 0))
        if pool.avail[pend].sum() >= 4:
            add("mech:pendulum", "Pendulum", "mechanic", pend,
                1.5 if mechanic == "pendulum" or rules.states["pendulum"] == "required" else 0.9, mech="pendulum")
    # ---- themes
    tribute = np.flatnonzero(_role(rel, "tribute") & main & type_ok)
    if pool.avail[tribute].sum() >= 5:
        fodder = np.flatnonzero(monster & main & (level <= 4) & (level > 0))
        link_to = rel.M[np.ix_(fodder, tribute)].sum(axis=1) if fodder.size else fodder
        fodder = fodder[(link_to > 0.2) & type_ok[fodder]][:16]   # monsters that interact with the Tribute monsters
        add("theme:tribute", "Tribute Summon", "theme", np.concatenate([tribute, fodder]),
            1.5 if "tribute" in rules.focus else 0.8)
    normals = np.flatnonzero(_role(rel, "normal") & main & type_ok)
    if pool.avail[normals].sum() >= 10:
        sup = np.flatnonzero(rel.M[:, normals].sum(axis=1) > 0.6)
        add("theme:normal", "Normal Monster beatdown", "theme", np.concatenate([normals, sup]), 0.8)
    for role, name, pref_goal in (("burn", "Burn", "burn"), ("graveyard", "Graveyard", None),
                                  ("interruption", "Control / Trap", "control")):
        mem = np.flatnonzero(_role(rel, role) & main & type_ok)
        # a theme needs a way to win: enough real monsters among its members (hand traps don't count)
        bodies = mem[monster[mem] & ~_role(rel, "hand_trap")[mem]]
        if pool.avail[mem].sum() >= 10:
            add(f"theme:{role}", name, "theme", mem, 1.6 if goal == pref_goal else 0.7,
                force_ok=bool(pool.avail[bodies].sum() >= 10 or (role == "burn" and goal == "burn")),
                reasons=None if pool.avail[bodies].sum() >= 10 else
                [f"only {int(pool.avail[bodies].sum())} monster copies: no way to win with this theme alone"])
    # ---- mixed: the two most compatible archetypes
    archs = [s for s in out if s.kind == "archetype" and s.buildable]
    archs.sort(key=lambda s: -s.score)
    for i, a in enumerate(archs[:6]):
        for b in archs[i + 1:6]:
            A = np.asarray(a.members or a.core)
            B = np.asarray(b.members or b.core)
            # A shared strategy needs real cross-links: cards of one engine search, summon, need
            # or are material for cards of the other. Similarity alone (same Type, Attribute,
            # Level) does not justify merging two engines.
            links = int(rel.T[np.ix_(A, B)].sum() + rel.T[np.ix_(B, A)].sum())
            strong = int((rel.M[np.ix_(A, B)] >= 0.6).sum())
            if links >= 2 or (links >= 1 and strong >= 3):
                add(f"mixed:{a.key}+{b.key}", f"{a.name} + {b.name}", "mixed",
                    np.concatenate([np.asarray(a.core[:12]), np.asarray(b.core[:12])]),
                    1.4 if goal == "mixed" else 0.85, archs=a.archetypes + b.archetypes,
                    reasons=[f"{links} search/summon/requirement link(s) and {strong} strong relation(s) "
                             "between the two engines"])
    # goal / mechanic preferences
    for s in out:
        if mechanic and s.mechanic == mechanic:
            s.score *= 1.5
        if rules.required() and s.mechanic in rules.required():
            s.score *= 1.4
        if goal_arch and s.kind in ("archetype", "mixed") and goal_arch not in s.archetypes:
            s.score *= 0.3
    out.sort(key=lambda s: (-int(s.buildable), -s.score))
    seen = set()
    uniq = []
    for s in out:
        sig = tuple(sorted(s.core[:10]))
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(s)
    return uniq[:limit]
