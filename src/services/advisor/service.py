"""Deck Advisor service: index lifecycle, cached recommendations, filters, prices, ownership.

Heavy work never runs on the NiceGUI event loop:

* the index is built by ``python -m src.services.advisor.builder`` in a child process
  (nice, memory-limited); engine-derived card facts come from
  ``python -m duel_service.card_facts`` (separate AGPL process) when duel resources are
  installed;
* scoring runs in a worker thread behind a semaphore (one computation at a time, which
  suits a 2-vCPU host) and is cached per deck + mode + weights + index fingerprint;
* ownership / price / budget / edition filters are applied to cached scores, so they
  never influence synergy scores.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import builder
from .analysis import analyse_deck, compare, engine_metrics
from .index import INDEX_VERSION, AdvisorIndex, default_dir, index_path
from .recommender import CATEGORY_LABELS, CRITERIA, CRITERIA_LABELS, MODES, Options, Recommendation, Recommender
from src.services import memory_budget
from src.services.child_env import child_env

logger = logging.getLogger(__name__)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

CONFIG_DEFAULTS: Dict[str, Any] = {
    "advisor_enabled": True,
    "advisor_mode": "balanced",
    "advisor_weights": {},
    "advisor_auto_refresh": True,
    "advisor_auto_index": True,
    "advisor_simulation": False,
    "advisor_ownership": "all",
    "advisor_max_price": None,
    "advisor_budget": None,
    "advisor_cooccurrence": True,
    "advisor_limit": 30,
}
OWNERSHIP_CHOICES = {"all": "All cards", "owned": "Cards I own", "not_owned": "Cards I do not own",
                     "sufficient": "Owned in sufficient quantity"}
BUILD_TIMEOUT = 600
SCORE_POOL = 400   # scored recommendations kept per deck before filters


@dataclass
class Filters:
    ownership: str = "all"                     # all | owned | not_owned | sufficient
    owned: Dict[int, int] = field(default_factory=dict)   # card id -> owned copies (reference collection)
    max_price: Optional[float] = None
    budget: Optional[float] = None
    editions: List[str] = field(default_factory=list)      # set names
    rarity: str = ""
    category: str = ""
    placement: str = "all"
    include_unknown_price: bool = False        # only relevant when a price filter is active
    prefer_owned: bool = False                 # explicit preference: owned cards rank higher
    prefer_cheap: bool = False                 # explicit preference: cheaper cards rank higher
    limit: int = 30


def _limits() -> None:  # runs in the child between fork and exec
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2048 * 2 ** 20, 2048 * 2 ** 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.nice(10)
    except Exception:
        pass


class AdvisorService:
    def __init__(self, data_dir: Optional[str] = None, advisor_dir: Optional[str] = None,
                 config_get: Optional[Callable[[str, Any], Any]] = None):
        self.data_dir = data_dir or os.path.join(os.getcwd(), "data")
        self.dir = advisor_dir or default_dir()
        self._config_get = config_get
        self._index: Optional[AdvisorIndex] = None
        self._index_fp: Optional[str] = None
        self._rec: Optional[Recommender] = None
        self._load_lock = threading.Lock()
        self._sem: Optional[asyncio.Semaphore] = None
        self._build_lock: Optional[asyncio.Lock] = None
        self._cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._price_cache: Dict[str, Tuple[Any, Dict[int, Tuple[Optional[float], str, Optional[str]]]]] = {}  # by account
        self.building = False
        self.last_build: Dict[str, Any] = {}
        self.last_error: Optional[str] = None
        self.timings: Dict[str, float] = {}
        self._cooc: Optional[Tuple[Any, Dict[int, Set[int]], Dict[int, int]]] = None

    # ------------------------------------------------------------------ config
    def cfg(self, key: str) -> Any:
        default = CONFIG_DEFAULTS.get(key)
        if self._config_get is None:
            return default
        try:
            val = self._config_get(key, default)
        except Exception:
            return default
        return default if val is None and default is not None else val

    @property
    def enabled(self) -> bool:
        return bool(self.cfg("advisor_enabled"))

    # ------------------------------------------------------------------ status / index
    def status(self) -> Dict[str, Any]:
        st = builder.read_state(self.dir)
        db_stat = builder.source_stat(os.path.join(self.data_dir, "db", "card_db.json"))
        present = os.path.isfile(index_path(self.dir))
        stale = bool(present and (st.get("version") != INDEX_VERSION or (db_stat and st.get("source_stat") != db_stat)))
        facts_path = os.path.join(self.dir, "card_facts.json")
        idx_stats = None
        if self._index is not None:
            idx_stats = self._index.stats()
        return {
            "enabled": self.enabled, "present": present, "stale": stale, "building": self.building,
            "version": st.get("version"), "built": st.get("built"), "checked": st.get("checked"),
            "cards": st.get("cards"), "seconds": st.get("seconds"), "bytes": st.get("bytes"),
            "facts_bundle": st.get("facts_bundle"), "facts_present": os.path.isfile(facts_path),
            "loaded": self._index is not None, "last_error": self.last_error, "last_build": self.last_build,
            "stats": idx_stats, "timings": dict(self.timings), "directory": self.dir,
        }

    async def _run(self, args: List[str], timeout: float) -> Dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, *args, cwd=REPO_ROOT, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=child_env(PYTHONPATH=REPO_ROOT, OPENYUGI_ADVISOR_DIR=self.dir),
            preexec_fn=_limits if os.name == "posix" else None)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return {"ok": False, "error": "timeout"}
        try:
            res = json.loads((out or b"").decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            res = {"ok": False, "error": (err or b"").decode()[-500:] or f"exit code {proc.returncode}"}
        return res

    def _duel_bundle_installed(self) -> bool:
        try:
            from src.services.duel.engine_cards import current_bundle
            return bool(current_bundle())
        except Exception:
            return False

    async def ensure_index(self, force: bool = False) -> Dict[str, Any]:
        """Refresh engine card facts and (re)build the index when inputs changed."""
        if self._build_lock is None:
            self._build_lock = asyncio.Lock()
        async with self._build_lock:
            self.building = True
            t0 = time.time()
            try:
                facts_res = None
                if self._duel_bundle_installed():
                    from src.services.duel.engine_cards import default_duel_root
                    facts_res = await self._run(["-m", "duel_service.card_facts", "--root", default_duel_root(),
                                                 "--out", os.path.join(self.dir, "card_facts.json")] +
                                                ([] if force else ["--if-bundle-changed"]), 120)
                args = ["-m", "src.services.advisor.builder", "--data-dir", self.data_dir, "--out-dir", self.dir]
                args.append("--force" if force else "--if-changed")
                async with memory_budget.heavy("advisor index"):  # one expensive job at a time in Low Memory mode
                    res = await self._run(args, BUILD_TIMEOUT)
                res["facts"] = facts_res
                res["wall_seconds"] = round(time.time() - t0, 2)
                self.last_build = res
                self.last_error = None if res.get("ok") else res.get("error")
                if res.get("ok") and res.get("built"):
                    self._cache.clear()
                    await asyncio.to_thread(self._load, True)
                return res
            finally:
                self.building = False

    def _load(self, force: bool = False) -> Optional[AdvisorIndex]:
        with self._load_lock:
            st = builder.read_state(self.dir)
            fp = st.get("fingerprint")
            if self._index is not None and not force and fp == self._index_fp:
                return self._index
            path = index_path(self.dir)
            if not os.path.isfile(path):
                return None
            t0 = time.time()
            try:
                ix = AdvisorIndex.load(path)
            except (OSError, ValueError) as exc:
                self.last_error = f"index could not be loaded: {exc}"
                return None
            self._index, self._index_fp = ix, ix.meta.get("fingerprint") or fp
            self._rec = Recommender(ix)
            self._cache.clear()
            self.timings["index_load_s"] = round(time.time() - t0, 3)
            return ix

    async def index(self) -> Optional[AdvisorIndex]:
        if self._index is not None:
            return self._index
        return await asyncio.to_thread(self._load)

    def unload(self) -> None:
        with self._load_lock:
            self._index = None
            self._rec = None
            self._cache.clear()

    # ------------------------------------------------------------------ recommendations
    def _semaphore(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(1)
        return self._sem

    @staticmethod
    def deck_key(main: Sequence[int], extra: Sequence[int], side: Sequence[int]) -> str:
        return hashlib.sha1(json.dumps([sorted(main), sorted(extra), sorted(side)]).encode()).hexdigest()

    async def recommend(self, main: Sequence[int], extra: Sequence[int], side: Sequence[int] = (),
                        opts: Optional[Options] = None, filters: Optional[Filters] = None,
                        card_lookup: Optional[Callable[[int], Any]] = None,
                        price_lookup: Optional[Callable[[Any], Tuple[Optional[float], str, Optional[str]]]] = None,
                        ) -> Dict[str, Any]:
        """Scored + filtered recommendations. ``price_lookup(api_card) -> (price, metric, as_of)``."""
        opts = opts or Options()
        filters = filters or Filters()
        ix = await self.index()
        if ix is None:
            return {"ok": False, "error": "index_missing", "status": self.status()}
        if opts.cooccurrence is None and self.cfg("advisor_cooccurrence"):
            opts.cooccurrence = await asyncio.to_thread(self.cooccurrence, main, extra)
        if opts.mode == "edition" and card_lookup is not None and opts.edition_pool is None:
            opts.edition_pool = await asyncio.to_thread(self._edition_pool, main + list(extra), card_lookup,
                                                        filters.editions)
        ban_sig = hashlib.sha1(json.dumps(opts.banlist, sort_keys=True).encode()).hexdigest()
        from src.core import user_scope

        # Multi-user (fork): the account is part of the key; ownership and set-aside cards are its own.
        key = json.dumps([user_scope.current_user_id(), self._index_fp, self.deck_key(main, extra, side), opts.mode, sorted(opts.weights.items()),
                          ban_sig, opts.genesys,
                          opts.include_forbidden, sorted(opts.excluded), sorted(opts.seed_archetypes),
                          bool(opts.cooccurrence), sorted(opts.edition_pool or [])[:50], opts.allowed_key])
        t0 = time.perf_counter()
        cached = self._cache.get(key)
        if cached is None:
            async with self._semaphore():
                cached = self._cache.get(key)
                if cached is None:
                    base = Options(**{**opts.__dict__, "limit": SCORE_POOL, "placement": "all", "category": ""})
                    rec = self._rec
                    cached = await asyncio.to_thread(rec.recommend, list(main), list(extra), list(side), base)
                    cached["computed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                    self._cache[key] = cached
                    while len(self._cache) > 48:
                        self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        result = await asyncio.to_thread(self._apply_filters, cached, filters, card_lookup, price_lookup, opts)
        result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        result["cached"] = "computed_ms" in cached and result["elapsed_ms"] < cached["computed_ms"]
        self.timings["last_recommend_ms"] = result["elapsed_ms"]
        return result

    # ------------------------------------------------------------------ filters / prices
    def price_for(self, card: Any, price_lookup) -> Tuple[Optional[float], str, Optional[str]]:
        cache = self._prices_of_account()
        cid = int(getattr(card, "id", 0) or 0)
        if cid in cache:
            return cache[cid]
        try:
            res = price_lookup(card) if price_lookup else (None, "", None)
        except Exception:
            res = (None, "", None)
        cache[cid] = res
        return res

    def _prices_of_account(self) -> Dict[int, Tuple[Optional[float], str, Optional[str]]]:
        """Multi-user (fork): each account has its own pricing rule and own prices, so its own cache."""
        from src.core import user_scope

        return self._price_cache.setdefault(user_scope.current_root(), (None, {}))[1]

    def reset_prices(self, signature: Any = None) -> None:
        """``signature``: of the market's prices and of the current account's own decisions."""
        from src.core import user_scope

        root = user_scope.current_root()
        if self._price_cache.get(root, (None, None))[0] != signature or root not in self._price_cache:
            self._price_cache[root] = (signature, {})
            while len(self._price_cache) > 16:  # accounts that asked long ago
                self._price_cache.pop(next(iter(self._price_cache)))

    def _apply_filters(self, cached: Dict[str, Any], f: Filters, card_lookup, price_lookup,
                       opts: Options) -> Dict[str, Any]:
        recs: List[Recommendation] = list(cached["recommendations"])
        placement = MODES.get(opts.mode, {}).get("placement") or f.placement
        ownership = MODES.get(opts.mode, {}).get("ownership") or f.ownership
        prefer_cheap = f.prefer_cheap or bool(MODES.get(opts.mode, {}).get("prefer_cheap"))
        rows: List[Dict[str, Any]] = []
        hidden = {"ownership": 0, "price_unknown": 0, "price": 0, "budget": 0, "edition": 0, "rarity": 0,
                  "category": 0, "placement": 0}
        spent = 0.0
        price_needed = f.max_price is not None or f.budget is not None or prefer_cheap
        for r in recs:
            if placement in ("main", "extra", "side") and r.placement != placement:
                hidden["placement"] += 1
                continue
            if f.category and r.category != f.category:
                hidden["category"] += 1
                continue
            owned = int(f.owned.get(r.card_id, 0))
            need = r.in_deck + r.suggested_copies
            if ownership == "owned" and owned <= r.in_deck:
                hidden["ownership"] += 1
                continue
            if ownership == "not_owned" and owned > 0:
                hidden["ownership"] += 1
                continue
            if ownership == "sufficient" and owned < need:
                hidden["ownership"] += 1
                continue
            card = card_lookup(r.card_id) if card_lookup else None
            if card is not None and (f.editions or f.rarity):
                sets = getattr(card, "card_sets", None) or []
                if f.editions and not any(s.set_name in f.editions for s in sets):
                    hidden["edition"] += 1
                    continue
                if f.rarity and not any(s.set_rarity == f.rarity and (not f.editions or s.set_name in f.editions)
                                        for s in sets):
                    hidden["rarity"] += 1
                    continue
            price, metric, as_of = (None, "", None)
            if card is not None and (price_lookup is not None):
                price, metric, as_of = self.price_for(card, price_lookup)
            buy = max(0, need - owned)
            if price_needed and price is None and not f.include_unknown_price and (
                    f.max_price is not None or f.budget is not None):
                hidden["price_unknown"] += 1
                continue
            if f.max_price is not None and price is not None and price > f.max_price:
                hidden["price"] += 1
                continue
            if f.budget is not None and price is not None:
                cost = buy * price
                if spent + cost > f.budget + 1e-9:
                    hidden["budget"] += 1
                    continue
                spent += cost
            d = r.as_dict()
            d.update({"owned": owned, "buy": buy, "price": price, "price_metric": metric, "price_as_of": as_of,
                      "cost": round(buy * price, 2) if price is not None else None})
            rows.append(d)
        # explicit preferences only (off by default): never part of the synergy score
        if f.prefer_owned or prefer_cheap:
            def adj(d: Dict[str, Any]) -> float:
                s = d["score"]
                if f.prefer_owned and d["owned"] > d["in_deck"]:
                    s += 10
                if prefer_cheap and d["price"] is not None:
                    s -= min(15.0, d["price"] * 1.5)
                return s
            for d in rows:
                d["rank_score"] = round(adj(d), 1)
            rows.sort(key=lambda d: -d["rank_score"])
        rows = rows[: max(1, f.limit)]
        known = [d["cost"] for d in rows if d["cost"] is not None]
        unknown = sum(1 for d in rows if d["cost"] is None and d["buy"] > 0)
        return {"ok": True, "profile": cached["profile"], "recommendations": rows, "candidates": cached["candidates"],
                "scored": len(recs), "hidden": hidden, "computed_ms": cached.get("computed_ms"),
                "cost": {"known_total": round(sum(known), 2), "known_cards": len(known), "unknown_cards": unknown,
                         "note": "Sum of known Cardmarket prices for the unowned copies of the listed suggestions; "
                                 "unknown prices are not estimated and the optional fallback price is not used."},
                "weights": cached.get("weights")}

    def _edition_pool(self, deck_ids: Sequence[int], card_lookup, selected: Sequence[str]) -> Set[int]:
        sets: Set[str] = set(selected or [])
        if not sets:
            for cid in set(deck_ids):
                card = card_lookup(cid)
                for s in getattr(card, "card_sets", None) or []:
                    sets.add(s.set_name)
        pool: Set[int] = set()
        ix = self._index
        if ix is None:
            return pool
        for i in range(ix.n):
            card = card_lookup(int(ix.ids[i]))
            if card is None:
                continue
            if any(s.set_name in sets for s in getattr(card, "card_sets", None) or []):
                pool.add(int(ix.ids[i]))
        return pool

    # ------------------------------------------------------------------ co-occurrence (user's own decks)
    def cooccurrence(self, main: Sequence[int], extra: Sequence[int]) -> Dict[int, float]:
        decks_dir = os.path.join(self.data_dir, "decks")
        sig = []
        files = []
        for root, _dirs, names in os.walk(decks_dir):
            for n in names:
                if n.endswith(".ydk"):
                    p = os.path.join(root, n)
                    try:
                        sig.append((p, os.path.getmtime(p)))
                        files.append(p)
                    except OSError:
                        pass
        sig_t = tuple(sorted(sig))
        if self._cooc is None or self._cooc[0] != sig_t:
            from src.services.duel.decks import parse_ydk
            ix = self._index
            by_deck: Dict[int, Set[int]] = {}
            for n, p in enumerate(sorted(files)):
                try:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        d = parse_ydk(fh.read())
                except (OSError, ValueError):
                    continue
                ids = set()
                for cid in list(d.main) + list(d.extra) + list(d.side):
                    j = ix.idx(cid) if ix else None
                    ids.add(int(ix.ids[j]) if j is not None else int(cid))
                by_deck[n] = ids
            card_decks: Dict[int, Set[int]] = {}
            for n, ids in by_deck.items():
                for cid in ids:
                    card_decks.setdefault(cid, set()).add(n)
            self._cooc = (sig_t, card_decks, {n: len(v) for n, v in by_deck.items()})
        _sig, card_decks, _sizes = self._cooc
        ix = self._index
        mine = set()
        for cid in list(main) + list(extra):
            j = ix.idx(cid) if ix else None
            mine.add(int(ix.ids[j]) if j is not None else int(cid))
        support: Dict[int, int] = {}
        for cid in mine:
            for n in card_decks.get(cid, ()):
                support[n] = support.get(n, 0) + 1
        related = {n for n, k in support.items() if k >= max(3, len(mine) // 5) and k < len(mine)}
        out: Dict[int, float] = {}
        if not related:
            return out
        for cid, decks in card_decks.items():
            if cid in mine:
                continue
            k = len(decks & related)
            if k:
                out[cid] = min(1.0, k / max(2, len(related)))
        return out

    # ------------------------------------------------------------------ analysis / comparison / simulation
    async def analyse(self, main, extra, side, opts: Options, recommendations: Optional[List[Dict[str, Any]]] = None
                      ) -> Dict[str, Any]:
        ix = await self.index()
        if ix is None:
            return {"ok": False, "error": "index_missing"}
        recs = None
        if recommendations is not None:
            recs = [Recommendation(card_id=d["card_id"], score=d["score"], criteria=d.get("criteria", {}),
                                   evidence=[], warnings=[None] * len(d.get("warnings", [])), category=d["category"],
                                   placement=d["placement"], quality=d["quality"], in_deck=d["in_deck"],
                                   max_copies=d["max_copies"], suggested_copies=d["suggested_copies"])
                    for d in recommendations]
        async with self._semaphore():
            rep = await asyncio.to_thread(analyse_deck, self._rec, list(main), list(extra), list(side), opts, recs)
        rep["ok"] = True
        return rep

    async def compare(self, before: Dict[str, List[int]], after: Dict[str, List[int]], opts: Options) -> Dict[str, Any]:
        await self.index()
        async with self._semaphore():
            return await asyncio.to_thread(compare, self._rec, before, after, opts)

    async def simulate(self, before: Dict[str, List[int]], after: Optional[Dict[str, List[int]]] = None,
                       hands: int = 200, seed: int = 1, flags: Optional[int] = None) -> Dict[str, Any]:
        """Engine-measured opening hands for one or two deck variants on identical seeds (optional)."""
        from src.services.duel.engine_cards import current_bundle
        from src.services.duel.engine_client import DuelWorker, WorkerError
        bundle = current_bundle()
        if not bundle:
            return {"ok": False, "error": "The duel engine is not installed (Settings → Duel Engine)."}
        ix = await self.index()
        hands = max(20, min(400, int(hands)))
        seeds = [(seed * 1000003 + k * 7919) & 0xFFFFFFFF for k in range(hands)]
        out: Dict[str, Any] = {"ok": True, "hands": hands, "seed": seed, "measured": True}
        for label, deck in (("before", before), ("after", after)):
            if deck is None:
                continue
            worker = DuelWorker(bundle)
            t0 = time.perf_counter()
            try:
                await worker.start()
                res = await worker.request("opening_hands", timeout=120, deck={
                    "main": list(deck.get("main", [])), "extra": list(deck.get("extra", []))}, seeds=seeds,
                    flags=flags)
            except WorkerError as exc:
                return {"ok": False, "error": f"{exc.code}: {exc}"}
            finally:
                await worker.close()
            starters = set()
            if ix is not None and self._rec is not None:
                from .recommender import DeckProfile
                prof = DeckProfile(ix, deck.get("main", []), deck.get("extra", []))
                for i, r in prof.roles.items():
                    if "starter" in r:
                        starters.add(int(ix.ids[i]))
                        starters.update(int(c) for c in deck.get("main", []) if ix.idx(c) == i)
            m = engine_metrics(res.get("hands", []), starters)
            m["undetermined"] = res.get("undetermined", 0)
            m["seconds"] = round(time.perf_counter() - t0, 2)
            out[label] = m
        return out

    # ------------------------------------------------------------------ exclusions (persisted per deck)
    def _excl_path(self) -> str:
        """The current account's set-aside cards (multi-user, fork); the taken-over account's beside the index."""
        from src.core import user_scope

        root = user_scope.current_root()
        if root == user_scope.DATA_ROOT:
            return os.path.join(self.dir, "exclusions.json")
        os.makedirs(os.path.join(root, "advisor"), exist_ok=True)
        return os.path.join(root, "advisor", "exclusions.json")

    def exclusions(self, deck_key: str) -> Set[int]:
        try:
            with open(self._excl_path()) as fh:
                return {int(x) for x in json.load(fh).get(deck_key, [])}
        except (OSError, ValueError):
            return set()

    def set_exclusions(self, deck_key: str, ids: Iterable[int]) -> None:
        try:
            with open(self._excl_path()) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        ids = sorted({int(i) for i in ids})
        if ids:
            data[deck_key] = ids
        else:
            data.pop(deck_key, None)
        builder._atomic_write(self._excl_path(), json.dumps(data, indent=1).encode())

    # ------------------------------------------------------------------ background maintenance
    async def maintenance_loop(self, interval: float = 600.0, initial_delay: float = 20.0) -> None:
        await asyncio.sleep(initial_delay)
        while True:
            try:
                if self.enabled and self.cfg("advisor_auto_index"):
                    st = self.status()
                    if not st["present"] or st["stale"] or self._facts_outdated():
                        logger.info("Deck Advisor: refreshing index")
                        await self.ensure_index()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive
                self.last_error = str(exc)
                logger.warning("Deck Advisor maintenance failed: %s", exc)
            await asyncio.sleep(interval)

    def _facts_outdated(self) -> bool:
        if not self._duel_bundle_installed():
            return False
        try:
            from src.services.duel.engine_cards import current_bundle
            bid = os.path.basename(current_bundle().rstrip("/"))
        except Exception:
            return False
        return builder.read_state(self.dir).get("facts_bundle") != bid


def labels() -> Dict[str, Any]:
    return {"modes": {k: v["label"] for k, v in MODES.items()}, "criteria": CRITERIA_LABELS,
            "categories": CATEGORY_LABELS, "ownership": OWNERSHIP_CHOICES, "criteria_order": CRITERIA}


def _config_get(key: str, default: Any = None) -> Any:
    from src.core.config import config_manager
    return config_manager.get_value(key, default)


advisor_service = AdvisorService(config_get=_config_get)
