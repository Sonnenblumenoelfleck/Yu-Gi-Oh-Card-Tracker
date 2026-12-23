"""Deck Builder → Deck Advisor panel.

Shows recognised archetypes and strategies, explainable recommendations with evidence,
conflict warnings, ownership and known Cardmarket prices, a Deck Analysis view with
before/after comparisons and an optional engine-measured opening-hand check.

Nothing here changes a deck on its own: every addition, removal or replacement is a
button the user presses. Recommendations refresh (debounced, off the event loop) when
the deck changes.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Callable, Dict, List, Optional

from nicegui import ui

from src.core.config import config_manager
from src.core.persistence import persistence
from src.services.advisor.recommender import CATEGORY_LABELS, CRITERIA, CRITERIA_LABELS, MODES, Options
from src.services.advisor.runtime import index_sync
from src.services.advisor.service import CONFIG_DEFAULTS, OWNERSHIP_CHOICES, Filters, advisor_service
from src.services.history.filters import HistoryFilter
from src.ui.components.history_filter_ui import history_filter_controls
from src.services.image_manager import image_manager

logger = logging.getLogger(__name__)

QUALITY_LABELS = {
    "direct": ("Direct evidence", "positive",
               "Based on explicit card names or CardScripts metadata that link this card to cards in your deck."),
    "parsed": ("Parsed text", "info",
               "Based on structured analysis of the card texts (e.g. what a card can search or Summon)."),
    "heuristic": ("Heuristic", "grey",
                  "Based on broad signals only (deck weaknesses, type/Attribute fit, editions, co-occurrence)."),
}
PLACEMENT_LABELS = {"main": "Main", "extra": "Extra", "side": "Side"}
RARITIES = ["Common", "Rare", "Super Rare", "Ultra Rare", "Secret Rare", "Ultimate Rare", "Ghost Rare",
            "Starlight Rare", "Collector's Rare", "Quarter Century Secret Rare", "Prismatic Secret Rare",
            "Platinum Secret Rare", "Gold Rare", "Premium Gold Rare", "Short Print", "Super Short Print"]

ADVISOR_CSS = """
<style>
.oy-adv-row { border: 1px solid rgba(255,255,255,.08); border-radius: 10px; padding: 8px; background: rgba(255,255,255,.02); }
.oy-adv-row:hover { border-color: rgba(167,139,250,.45); }
.oy-adv-thumb { width: 56px; min-width: 56px; aspect-ratio: 59/86; border-radius: 4px; overflow: hidden;
  cursor: pointer; background: #111; }
.oy-adv-thumb img { width: 100%; height: 100%; object-fit: cover; }
.oy-adv-score { height: 6px; border-radius: 3px; background: rgba(255,255,255,.08); overflow: hidden; width: 120px; }
.oy-adv-score > div { height: 100%; background: linear-gradient(90deg,#8b5cf6,#22d3ee); }
.oy-adv-link { color: #c4b5fd; cursor: pointer; text-decoration: underline dotted; }
.oy-adv-link:hover { color: #e9d5ff; }
.oy-adv-warn { color: #fbbf24; }
.oy-adv-ev { font-size: 12px; line-height: 1.45; color: #cbd5e1; }
.oy-adv-crit { font-size: 10px; color: #94a3b8; }
@media (max-width: 700px) { .oy-adv-thumb { width: 44px; min-width: 44px; } .oy-adv-score { width: 80px; } }
</style>
"""


class DeckAdvisorPanel:
    def __init__(self, page: Any):
        self.page = page
        self.result: Optional[Dict[str, Any]] = None
        self.analysis: Optional[Dict[str, Any]] = None
        self.sim: Optional[Dict[str, Any]] = None
        self.error: Optional[str] = None
        self.busy = False
        self.dirty = True
        self._task: Optional[asyncio.Task] = None
        self._gen = 0
        self._last_key: Optional[str] = None
        self.dismissed: set = set()
        self.tab = "recs"
        self.seed_archetype: Optional[str] = None
        self.mode = config_manager.get_value("advisor_mode", CONFIG_DEFAULTS["advisor_mode"]) or "balanced"
        self.weights: Dict[str, float] = dict(config_manager.get_value("advisor_weights", {}) or {})
        own = config_manager.get_value("advisor_ownership", "all") or "all"
        self.filters = Filters(ownership=own,
                               max_price=config_manager.get_value("advisor_max_price", None),
                               budget=config_manager.get_value("advisor_budget", None),
                               limit=int(config_manager.get_value("advisor_limit", 30) or 30))
        self.collection_name: Optional[str] = None      # None = Deck Builder reference collection
        self._collection_owned: Optional[Dict[int, int]] = None
        self.container = None
        self.history = HistoryFilter.from_dict(config_manager.get_value("advisor_history", None))
        self._rule_cache: Optional[tuple] = None
        self._opened = False
        self.sync_note: Optional[str] = None

    # ------------------------------------------------------------------ data helpers
    def deck(self):
        return self.page.state.get("current_deck")

    def deck_lists(self):
        d = self.deck()
        if not d:
            return [], [], []
        return list(d.main), list(d.extra), list(d.side)

    def card(self, cid: int):
        try:
            return self.page._resolve_card(int(cid))
        except Exception:
            return None

    def name(self, cid: int) -> str:
        c = self.card(cid)
        return c.name if c else f"#{cid}"

    def image(self, cid: int) -> Optional[str]:
        if image_manager.image_exists(int(cid)):
            return f"/images/{int(cid)}.jpg"
        c = self.card(cid)
        if c and c.card_images:
            img = next((i for i in c.card_images if i.id == int(cid)), c.card_images[0])
            return img.image_url_small
        return None

    def _canon(self, cid: int) -> Optional[int]:
        ix = advisor_service._index
        r = ix.idx(cid) if ix is not None else None
        return int(ix.ids[r]) if r is not None else int(cid)

    def owned_map(self) -> Dict[int, int]:
        """Owned copies from the always-current collection availability index."""
        index_sync.ensure_collections_current()
        if self.collection_name == "__all__":
            names, storage = None, None
        elif self.collection_name:
            names, storage = [self.collection_name], None
        else:
            ref = self.page.state.get("reference_collection_name")
            if not ref:
                return {}
            names, storage = [ref], self.page.state.get("reference_storage")
        printing_ok = None
        rule = self.rule()
        if rule is not None and self.history.eligibility == "strict":
            def printing_ok(p) -> bool:
                c = self._canon(p.card_id)
                return c is not None and rule.printing_ok(c, p.set_code, p.language)[0]
        return index_sync.inventory.owned(names, self._canon, storage=storage, printing_ok=printing_ok)

    def rule(self):
        if not self.history.active:
            return None
        from src.services.advisor.runtime import generator_service
        key = (self.history.key(), id(generator_service.editions.index()))
        if self._rule_cache is None or self._rule_cache[0] != key:
            rule = generator_service.history_rule(self.history)
            ix = advisor_service._index
            allowed = None
            if ix is not None and not rule.errors:
                allowed, _ = rule.eligible_cards(int(ix.ids[i]) for i in range(ix.n) if ix.is_canonical(i))
            self._rule_cache = (key, rule, allowed)
        return self._rule_cache[1]

    def allowed(self):
        if self.rule() is None:
            return None
        return self._rule_cache[2]

    def options(self) -> Options:
        st = self.page.state
        excluded = advisor_service.exclusions(self.deck_storage_key()) | set(self.dismissed)
        allowed = self.allowed()
        return Options(mode=self.mode, weights=dict(self.weights), banlist=dict(st.get("current_banlist_map") or {}),
                       genesys=st.get("current_banlist_type") == "genesys", excluded=excluded,
                       seed_archetypes=[self.seed_archetype] if self.seed_archetype else [],
                       allowed=allowed, allowed_key=self.history.key() if allowed is not None else "")

    def deck_storage_key(self) -> str:
        d = self.deck()
        name = self.page.state.get("current_deck_name") or (getattr(d, "name", "") if d else "")
        group = self.page.state.get("current_deck_group") or "main"
        return f"{group}/{name}"

    @staticmethod
    def price_lookup(card) -> tuple:
        """(lowest EUR value of the card's printings that the pricing mode counts, metric, date); unknown: None."""
        from src.services.data_services import valuation_service
        cheapest = valuation_service.cheapest_by_card()
        if cheapest is not None:  # price book: one value source, no file read per printing
            hit = cheapest.get(int(card.id))
            return (hit[0], "price book", hit[1]) if hit else (None, "", None)
        best = None
        for s in getattr(card, "card_sets", None) or []:
            try:
                q = valuation_service.quote_variant(card.id, s.set_code, s.set_rarity, getattr(s, "variant_id", None),
                                                    card)
            except Exception:
                continue
            if q.has_price and (best is None or q.price < best.price):
                best = q
        return (best.price, best.metric or "", best.as_of) if best else (None, "", None)

    # ------------------------------------------------------------------ refresh scheduling
    def schedule(self, delay: float = 0.6, force: bool = False) -> None:
        """Called on every deck change; recomputes (debounced) when the panel is visible."""
        self.dirty = True
        if getattr(self, "_batch", False):
            return          # a multi-copy add is in progress: one recomputation afterwards
        if not force and self.page.state.get("active_right_tab") != "advisor":
            return
        if not force and not config_manager.get_value("advisor_auto_refresh", True):
            self.render_status.refresh()
            return
        if self._task and not self._task.done():
            self._task.cancel()
        self._gen += 1
        gen = self._gen
        self._task = asyncio.create_task(self._compute(gen, delay))

    async def _compute(self, gen: int, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            if not config_manager.get_value("advisor_enabled", True):
                self.error = "The Deck Advisor is disabled in Settings."
                self._safe_refresh()
                return
            main, extra, side = self.deck_lists()
            self.busy = True
            self.render_status.refresh()
            if not self._opened:
                self._opened = True
                res = await index_sync.on_open()      # refresh changed collections; rebuild stale indexes
                self.sync_note = None if not (res.get("collections") or {}).get("updated") else \
                    "Collection changes detected and applied."
            try:
                from src.services.data_services import valuation_service
                advisor_service.reset_prices(await asyncio.to_thread(valuation_service.price_signature))
            except Exception:
                pass
            owned = await asyncio.to_thread(self.owned_map)
            f = Filters(**{**self.filters.__dict__, "owned": owned})
            res = await advisor_service.recommend(main, extra, side, self.options(), f, self.card, self.price_lookup)
            if gen != self._gen:
                return
            if not res.get("ok"):
                self.result = None
                self.error = ("The recommendation index has not been built yet. It is generated automatically in the "
                              "background; you can also start it in Settings → Deck Advisor.") \
                    if res.get("error") == "index_missing" else res.get("error")
                if res.get("error") == "index_missing" and not advisor_service.building:
                    asyncio.create_task(advisor_service.ensure_index())
            else:
                self.result, self.error = res, None
                self.dirty = False
                if self.tab == "analysis":
                    await self._run_analysis(gen)
        except asyncio.CancelledError:
            return
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            logger.exception("Deck Advisor failed")
            self.error = f"Deck Advisor error: {exc}"
        finally:
            if gen == self._gen:
                self.busy = False
                self._safe_refresh()

    async def _run_analysis(self, gen: Optional[int] = None) -> None:
        main, extra, side = self.deck_lists()
        recs = (self.result or {}).get("recommendations") or []
        rep = await advisor_service.analyse(main, extra, side, self.options(), recs)
        if gen is None or gen == self._gen:
            self.analysis = rep

    def _safe_refresh(self) -> None:
        for fn in (self.render_status, self.render_body):
            try:
                fn.refresh()
            except Exception:
                pass

    # ------------------------------------------------------------------ actions
    async def add(self, cid: int, zone: str, copies: int = 1) -> None:
        card = self.card(cid)
        if card is None or not self.deck():
            ui.notify("Select a deck first.", type="warning")
            return
        # Adding n copies changes the deck n times; computing a recommendation for every
        # intermediate deck would run several computations concurrently (threads cannot be
        # cancelled), so the panel recomputes once for the final deck.
        self._batch = True
        try:
            for _ in range(max(1, copies)):
                await self.page.quick_add_card(card, requested_zone=zone, card_id_override=int(cid))
        finally:
            self._batch = False
        ui.notify(f"Added {card.name} to the {zone} deck.", type="positive")
        self.schedule(0.05)

    def dismiss(self, cid: int) -> None:
        self.dismissed.add(int(cid))
        self.schedule(0.05, force=True)

    def exclude(self, cid: int) -> None:
        key = self.deck_storage_key()
        advisor_service.set_exclusions(key, advisor_service.exclusions(key) | {int(cid)})
        self.schedule(0.05, force=True)

    def restore(self, cid: Optional[int] = None) -> None:
        key = self.deck_storage_key()
        if cid is None:
            advisor_service.set_exclusions(key, [])
            self.dismissed.clear()
        else:
            advisor_service.set_exclusions(key, advisor_service.exclusions(key) - {int(cid)})
            self.dismissed.discard(int(cid))
        self.schedule(0.05, force=True)

    async def preview(self, cid: int) -> None:
        card = self.card(cid)
        if card is not None:
            await self.page.open_deck_builder_wrapper(card)

    async def apply_swap(self, swap: Dict[str, Any]) -> None:
        deck = self.deck()
        if not deck:
            return
        n = int(swap.get("copies", 1))
        removed = 0
        for _ in range(n):
            if swap["remove"] in deck.main:
                deck.main.remove(swap["remove"])
                removed += 1
        if removed:
            self.page.schedule_deck_save()
            self.page._log_change("REMOVE", swap["remove"], removed, "main")
            self.page.refresh_zone("main")
        card = self.card(swap["add"])
        for _ in range(removed or 0):
            if card is not None:
                await self.page.add_card_to_deck(int(swap["add"]), 1, "main")
        ui.notify(f"Replaced {removed}× {self.name(swap['remove'])} with {self.name(swap['add'])}.", type="positive")

    # ------------------------------------------------------------------ rendering helpers
    def text(self, parts: List[Any], classes: str = "oy-adv-ev") -> None:
        with ui.element("div").classes(classes):
            for p in parts or []:
                if isinstance(p, dict) and "card" in p:
                    cid = int(p["card"])
                    ui.label(self.name(cid)).classes("oy-adv-link inline").on(
                        "click", lambda _=None, c=cid: self.preview(c))
                else:
                    ui.label(str(p)).classes("inline")

    def build(self) -> None:
        ui.add_head_html(ADVISOR_CSS)
        with ui.column().classes("w-full gap-3") as self.container:
            self.render_header()
            self.render_status()
            self.render_body()

    def render_header(self) -> None:
        with ui.column().classes("w-full oy-card p-3 gap-2"):
            with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                with ui.column().classes("gap-0"):
                    ui.label("DECK ADVISOR").classes("oy-seclabel")
                    ui.label("Recommendations from card relationships in your deck").classes(
                        "text-base font-semibold text-white")
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    ui.select({k: v["label"] for k, v in MODES.items()}, value=self.mode, label="Mode",
                              on_change=lambda e: self._set_mode(e.value)).props(
                        "dense options-dense outlined dark").classes("w-56").props('data-testid="advisor-mode"')
                    ui.select({"all": "All placements", "main": "Main Deck", "extra": "Extra Deck", "side": "Side Deck"},
                              value=self.filters.placement, label="Placement",
                              on_change=lambda e: self._set_filter("placement", e.value)).props(
                        "dense options-dense outlined dark").classes("w-40")
                    ui.select({"": "All categories", **CATEGORY_LABELS}, value=self.filters.category, label="Category",
                              on_change=lambda e: self._set_filter("category", e.value or "")).props(
                        "dense options-dense outlined dark").classes("w-48")
                    ui.button("Refresh", icon="refresh", on_click=lambda: self.schedule(0.0, force=True)).props(
                        "dense no-caps color=secondary").classes("oy-advisor-refresh")
            with ui.expansion("Filters: ownership, price, budget, editions", icon="filter_alt").classes(
                    "w-full text-sm").props("dense"):
                self.render_filters()
            with ui.expansion("Historical card pool", icon="history").classes("w-full text-sm oy-advisor-history") \
                    .props("dense"):
                history_filter_controls(self.history, self._history_changed)
            with ui.expansion("Scoring weights", icon="tune").classes("w-full text-sm").props("dense"):
                ui.label("How strongly each criterion influences the ranking (1.0 = default; the mode applies on "
                         "top). Ownership and price never affect synergy scores.").classes("text-xs oy-text-muted")
                with ui.grid(columns="repeat(auto-fill, minmax(230px, 1fr))").classes("w-full gap-x-4 gap-y-0"):
                    for crit in CRITERIA:
                        with ui.column().classes("gap-0"):
                            ui.label(CRITERIA_LABELS[crit]).classes("text-xs")
                            ui.slider(min=0, max=2, step=0.1, value=float(self.weights.get(crit, 1.0)),
                                      on_change=lambda e, c=crit: self._set_weight(c, e.value)).props(
                                "dense label-always label-value-color=white")
                ui.button("Reset weights", on_click=self._reset_weights).props("flat dense no-caps")

    def render_filters(self) -> None:
        f = self.filters
        with ui.row().classes("w-full items-end gap-3 flex-wrap"):
            ui.select(OWNERSHIP_CHOICES, value=f.ownership, label="Ownership",
                      on_change=lambda e: self._set_filter("ownership", e.value)).props(
                "dense options-dense outlined dark").classes("w-56 oy-advisor-ownership")
            cols = {"": "Deck Builder reference collection", "__all__": "All collections"}
            try:
                for c in persistence.list_collections():
                    cols[c] = c.replace(".json", "")
            except Exception:
                pass
            ui.select(cols, value=self.collection_name or "", label="Collection",
                      on_change=lambda e: self._set_collection(e.value or None)).props(
                "dense options-dense outlined dark").classes("w-60")
            ui.number("Max price per card (€)", value=f.max_price, min=0, step=0.5, format="%.2f",
                      on_change=lambda e: self._set_filter("max_price", e.value if e.value not in ("", None) else None)
                      ).props("dense outlined dark clearable debounce=500").classes("w-44 oy-advisor-maxprice")
            ui.number("Max additional budget (€)", value=f.budget, min=0, step=1, format="%.2f",
                      on_change=lambda e: self._set_filter("budget", e.value if e.value not in ("", None) else None)
                      ).props("dense outlined dark clearable debounce=500").classes("w-48")
            ui.select(RARITIES, value=f.rarity or None, label="Rarity", clearable=True,
                      on_change=lambda e: self._set_filter("rarity", e.value or "")).props(
                "dense options-dense outlined dark").classes("w-48")
        with ui.row().classes("w-full items-center gap-3 flex-wrap"):
            ui.select(self._edition_options(), value=list(f.editions), label="Editions / sets", multiple=True,
                      with_input=True, on_change=lambda e: self._set_filter("editions", list(e.value or []))).props(
                "dense options-dense outlined dark use-chips").classes("min-w-[260px] flex-grow")
            ui.switch("Include cards without a known price", value=f.include_unknown_price,
                      on_change=lambda e: self._set_filter("include_unknown_price", bool(e.value))).props("dense")
            ui.switch("Prefer owned cards", value=f.prefer_owned,
                      on_change=lambda e: self._set_filter("prefer_owned", bool(e.value))).props("dense")
            ui.switch("Prefer cheaper cards", value=f.prefer_cheap,
                      on_change=lambda e: self._set_filter("prefer_cheap", bool(e.value))).props("dense")
        ui.label("Prices: known Cardmarket prices (your selected valuation metric, cheapest known printing). "
                 "Unknown prices stay unknown; the optional fallback price is never used here.").classes(
            "text-[11px] oy-text-faint")

    def _edition_options(self) -> List[str]:
        names = set(self.filters.editions)
        try:
            from src.services.ygo_api import ygo_service
            lang = (config_manager.get_language() or "en").lower()
            for card in ygo_service.get_card_index(lang).values():
                for s in card.card_sets or []:
                    names.add(s.set_name)
        except Exception:
            pass
        return sorted(names)

    def _history_changed(self) -> None:
        self._rule_cache = None
        config_manager.set_values({"advisor_history": self.history.as_dict()})
        self.schedule(0.3, force=True)

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        self.schedule(0.05, force=True)

    def _set_weight(self, crit: str, value: float) -> None:
        self.weights[crit] = float(value)
        self.schedule(0.8, force=True)

    def _reset_weights(self) -> None:
        self.weights = {}
        self.render_body.refresh()
        self.schedule(0.05, force=True)
        ui.notify("Weights reset (move a slider to adjust again).")

    def _set_filter(self, key: str, value: Any) -> None:
        setattr(self.filters, key, value)
        self.schedule(0.3, force=True)

    def _set_collection(self, name: Optional[str]) -> None:
        self.collection_name = name
        self._collection_owned = None
        self.schedule(0.05, force=True)

    @ui.refreshable
    def render_status(self) -> None:
        st = advisor_service.status()
        with ui.row().classes("w-full items-center gap-2 flex-wrap text-xs oy-text-muted"):
            if self.busy or st["building"]:
                ui.spinner(size="sm")
                ui.label("Building the recommendation index…" if st["building"] else "Analysing deck…")
            elif st["present"]:
                ui.icon("check_circle", size="xs").classes("oy-text-green")
                ui.label(f"Index: {st.get('cards') or '?'} cards · built {str(st.get('built') or '')[:16]}"
                         + (" · engine metadata" if st.get("facts_bundle") else " · text analysis only"))
                if st.get("stale"):
                    ui.badge("update pending", color="amber")
            else:
                ui.icon("hourglass_empty", size="xs")
                ui.label("Index not built yet")
            if self.result:
                ui.label(f"· {self.result['scored']} scored of {self.result['candidates']} candidates · "
                         f"{self.result.get('elapsed_ms')} ms").classes("oy-advisor-timing")
            ui.label(f"· Collection revision {index_sync.inventory.revision}").classes("oy-advisor-revision")
            rule = self.rule()
            if rule is not None:
                ui.badge(rule.description, color="indigo").classes("oy-advisor-history-badge")
                for err in rule.errors:
                    ui.label(err).classes("text-amber-300")
            if self.sync_note:
                ui.label(self.sync_note).classes("oy-text-green")
            ui.label("· Scores are heuristic (0–100), not measured win rates.").classes("oy-text-faint")

    @ui.refreshable
    def render_body(self) -> None:
        if self.error:
            with ui.column().classes("oy-empty-state w-full"):
                ui.icon("info", size="md").classes("oy-text-faint")
                ui.label(self.error).classes("text-sm text-white max-w-xl")
                if "index" in (self.error or ""):
                    ui.button("Build index now", icon="build",
                              on_click=lambda: self._build_now()).props("dense no-caps color=secondary")
            return
        deck = self.deck()
        if deck is None:
            ui.label("Select or create a deck to get recommendations.").classes("text-sm oy-text-muted")
            return
        main, extra, side = self.deck_lists()
        if not main and not extra and not self.seed_archetype:
            self.render_seed()
            return
        if self.result is None:
            with ui.row().classes("items-center gap-2"):
                ui.spinner()
                ui.label("Analysing your deck…").classes("text-sm oy-text-muted")
            if self.dirty and not self.busy:
                self.schedule(0.0, force=True)
            return
        self.render_profile()
        with ui.tabs(value=self.tab, on_change=lambda e: self._set_tab(e.value)).props(
                "dense no-caps inline-label align=left").classes("w-full") as tabs:
            ui.tab("recs", label="Recommendations", icon="recommend")
            ui.tab("analysis", label="Deck Analysis", icon="analytics")
            ui.tab("engine", label="Engine check", icon="science")
            ui.tab("excluded", label="Excluded", icon="block")
        with ui.tab_panels(tabs, value=self.tab).classes("w-full bg-transparent"):
            with ui.tab_panel("recs").classes("p-0"):
                self.render_recommendations()
            with ui.tab_panel("analysis").classes("p-0"):
                self.render_analysis()
            with ui.tab_panel("engine").classes("p-0"):
                self.render_engine()
            with ui.tab_panel("excluded").classes("p-0"):
                self.render_excluded()

    def _set_tab(self, tab: str) -> None:
        self.tab = tab
        if tab == "analysis" and self.analysis is None:
            async def go():
                self.busy = True
                self.render_status.refresh()
                await self._run_analysis()
                self.busy = False
                self._safe_refresh()
            asyncio.create_task(go())

    async def _build_now(self) -> None:
        ui.notify("Building the recommendation index in the background…")
        self.render_status.refresh()
        res = await advisor_service.ensure_index(force=True)
        ui.notify("Index ready." if res.get("ok") else f"Index build failed: {res.get('error')}",
                  type="positive" if res.get("ok") else "negative")
        self.schedule(0.0, force=True)

    def render_seed(self) -> None:
        with ui.column().classes("oy-card p-4 gap-2 w-full"):
            ui.label("Empty deck: choose an archetype to get starting suggestions").classes(
                "text-sm font-semibold text-white")
            archs: List[str] = []
            ix = advisor_service._index
            if ix is not None:
                archs = sorted(ix.arch_names[a] for a in range(len(ix.arch_names)) if ix.arch_members[a].size >= 5)
            ui.select(archs, label="Archetype", with_input=True,
                      on_change=lambda e: self._seed(e.value)).props("dense outlined dark").classes(
                "w-72 oy-advisor-seed")

    def _seed(self, arch: Optional[str]) -> None:
        self.seed_archetype = arch or None
        self.result = None
        self.schedule(0.0, force=True)
        self.render_body.refresh()

    def render_profile(self) -> None:
        prof = self.result["profile"]
        with ui.row().classes("w-full items-center gap-2 flex-wrap"):
            ui.label("Archetypes:").classes("text-xs oy-text-muted")
            if not prof["archetypes"]:
                ui.label("none recognised").classes("text-xs oy-text-faint")
            for a in prof["archetypes"]:
                ui.badge(f'{a["name"]} · {a["share"]}%', color="purple" if a["main"] else "grey-7").classes(
                    "oy-advisor-archetype").tooltip(f'{a["cards"]} different cards'
                                                    + (" (main engine)" if a["main"] else " (secondary)"))
            ui.label("Strategies:").classes("text-xs oy-text-muted ml-3")
            if not prof["strategies"]:
                ui.label("none recognised").classes("text-xs oy-text-faint")
            for s in prof["strategies"]:
                ui.badge(s["name"], color="teal").classes("oy-advisor-strategy").tooltip(
                    f'Heuristic: {s["basis"]}')
            if self.seed_archetype:
                ui.badge(f"Seeded from: {self.seed_archetype}", color="amber")
                ui.button("clear", on_click=lambda: self._seed(None)).props("flat dense size=sm no-caps")
        if prof.get("unknown_cards"):
            ui.label(f"{len(prof['unknown_cards'])} deck card(s) are not in the index and were ignored.").classes(
                "text-xs oy-adv-warn")

    def render_recommendations(self) -> None:
        res = self.result
        rows = res["recommendations"]
        hidden = {k: v for k, v in res.get("hidden", {}).items() if v}
        cost = res.get("cost") or {}
        with ui.row().classes("w-full items-center justify-between flex-wrap gap-2 text-xs oy-text-muted"):
            ui.label(f"{len(rows)} suggestions" + (" · hidden by filters: " + ", ".join(
                f"{k.replace('_', ' ')} {v}" for k, v in hidden.items()) if hidden else ""))
            ui.label(f"Known cost of unowned suggested copies: €{cost.get('known_total', 0):.2f} "
                     f"({cost.get('known_cards', 0)} priced" + (f", {cost['unknown_cards']} without known price"
                                                               if cost.get("unknown_cards") else "") + ")").classes(
                "oy-advisor-cost").tooltip(cost.get("note", ""))
        if not rows:
            ui.label("No recommendations match the current filters.").classes("text-sm oy-text-muted")
            return
        with ui.column().classes("w-full gap-2 oy-advisor-list"):
            for r in rows:
                self.render_row(r)

    def render_row(self, r: Dict[str, Any]) -> None:
        cid = int(r["card_id"])
        q_label, q_color, q_tip = QUALITY_LABELS.get(r["quality"], QUALITY_LABELS["heuristic"])
        with ui.row().classes("oy-adv-row w-full items-start gap-3 flex-nowrap oy-advisor-rec").props(
                f'data-card-id="{cid}"'):
            with ui.element("div").classes("oy-adv-thumb").on("click", lambda _=None: self.preview(cid)):
                src = self.image(cid)
                if src:
                    ui.html(f'<img src="{src}" loading="lazy" alt="">')
            with ui.column().classes("flex-grow gap-1 min-w-0"):
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    ui.label(self.name(cid)).classes("text-sm font-semibold text-white oy-adv-link oy-advisor-name").on(
                        "click", lambda _=None: self.preview(cid))
                    ui.badge(CATEGORY_LABELS.get(r["category"], r["category"]), color="purple-9")
                    ui.badge(PLACEMENT_LABELS.get(r["placement"], r["placement"]), color="blue-grey-8")
                    ui.badge(q_label, color=q_color).tooltip(q_tip)
                    if r.get("banlist"):
                        ui.badge(r["banlist"], color="red-8")
                with ui.row().classes("items-center gap-3 flex-wrap text-xs"):
                    with ui.element("div").classes("oy-adv-score").tooltip(
                            "Heuristic synergy score (0–100) from the evidence below; not a probability."):
                        ui.element("div").style(f"width:{max(2, min(100, r['score']))}%")
                    ui.label(f"Synergy {r['score']:.0f}/100").classes("oy-text-muted oy-advisor-score")
                    in_deck = f" · {r['in_deck']} in deck" if r["in_deck"] else ""
                    ui.label(f"Suggested: {r['suggested_copies']}×{in_deck}").classes("oy-text-muted")
                    owned = r.get("owned", 0)
                    ui.label(f"Owned {owned}" if owned else "Not owned").classes(
                        "oy-text-green" if owned else "oy-text-faint")
                    if r.get("price") is not None:
                        metric = r.get("price_metric") or ""
                        ui.label(f"€{r['price']:.2f}" + (f" ({metric})" if metric else "")).classes(
                            "oy-text-muted oy-advisor-price").tooltip(
                            f"Known Cardmarket price, as of {r.get('price_as_of') or '?'}")
                    else:
                        ui.label("Price unknown").classes("oy-text-faint oy-advisor-price")
                evidence = r.get("evidence") or []
                for e in evidence[:2]:
                    self.text(e["text"])
                for w in r.get("warnings") or []:
                    with ui.row().classes("items-start gap-1 flex-nowrap"):
                        ui.icon("warning", size="xs").classes("oy-adv-warn")
                        self.text(w["text"], "oy-adv-ev oy-adv-warn oy-advisor-warning")
                if len(evidence) > 2 or r.get("criteria"):
                    with ui.expansion("Why? All evidence", icon="help_outline").classes(
                            "w-full text-xs oy-advisor-why").props("dense"):
                        for e in evidence:
                            with ui.row().classes("items-start gap-2 flex-nowrap"):
                                ui.label(CRITERIA_LABELS.get(e["criterion"], e["criterion"])).classes(
                                    "oy-adv-crit w-40 shrink-0")
                                self.text(e["text"])
                                ui.label({"direct": "direct", "parsed": "parsed text",
                                          "heuristic": "heuristic"}[e["confidence"]]).classes("oy-adv-crit shrink-0")
                        crit = r.get("criteria") or {}
                        ui.label("Criteria: " + ", ".join(f"{CRITERIA_LABELS.get(k, k)} {v:.2f}"
                                                          for k, v in sorted(crit.items(), key=lambda kv: -kv[1]))
                                 ).classes("oy-adv-crit")
                        card = self.card(cid)
                        if card is not None and card.desc:
                            ui.label(card.desc).classes("text-[11px] oy-text-faint whitespace-pre-line")
            with ui.column().classes("gap-1 items-end shrink-0"):
                zone = r["placement"] if r["placement"] in ("main", "extra") else "main"
                n = max(1, int(r["suggested_copies"] or 1))
                if r["max_copies"] > 0:
                    ui.button(f"+{n} {PLACEMENT_LABELS[zone]}", icon="add",
                              on_click=lambda _=None, z=zone, k=n: self.add(cid, z, k)).props(
                        "dense no-caps color=secondary").classes("oy-advisor-add")
                    if r["placement"] != "extra":
                        ui.button("+1 Side", on_click=lambda _=None: self.add(cid, "side", 1)).props(
                            "dense flat no-caps color=grey-4").classes("oy-advisor-add-side")
                ui.button("Dismiss", on_click=lambda _=None: self.dismiss(cid)).props(
                    "dense flat no-caps size=sm color=grey-4").classes("oy-advisor-dismiss").tooltip("Hide for this session")
                ui.button("Exclude", on_click=lambda _=None: self.exclude(cid)).props(
                    "dense flat no-caps size=sm color=red-4").tooltip("Never suggest for this deck (restorable)")

    def render_analysis(self) -> None:
        rep = self.analysis
        if rep is None:
            with ui.row().classes("items-center gap-2"):
                ui.spinner()
                ui.label("Analysing…").classes("text-sm oy-text-muted")
            return
        if not rep.get("ok"):
            ui.label(rep.get("error") or "Analysis unavailable").classes("text-sm")
            return
        d, p = rep["distribution"], rep["probabilities"]
        with ui.grid(columns="repeat(auto-fill, minmax(170px, 1fr))").classes("w-full gap-2 oy-advisor-analysis"):
            for label, value in (
                    ("Main / Extra / Side", f"{rep['sizes']['main']} / {rep['sizes']['extra']} / {rep['sizes']['side']}"),
                    ("Monsters · Spells · Traps", f"{d['monsters']} · {d['spells']} · {d['traps']}"),
                    ("Free Extra Deck slots", str(d["extra_space"])),
                    ("≥1 starter in 5 cards", f"{p['starter_5']}% ({p['starters']} starters)"),
                    ("≥1 starter in 6 cards", f"{p['starter_6']}%"),
                    ("≥1 interruption in 5", f"{p['interruption_5']}% ({p['interruptions']})")):
                with ui.card().classes("p-2"):
                    ui.label(value).classes("text-base font-bold text-white")
                    ui.label(label).classes("text-[10px] oy-text-faint")
        ui.label(p["note"] + " Different strategies need different ratios; these are not targets.").classes(
            "text-[11px] oy-text-faint")
        for note in rep.get("notes") or []:
            with ui.row().classes("items-start gap-1"):
                ui.icon("error" if note["level"] == "error" else "info", size="xs").classes(
                    "text-red-400" if note["level"] == "error" else "oy-text-faint")
                self.text(note["text"])
        ui.label("Roles (heuristic classification)").classes("text-sm font-semibold text-white mt-2")
        for _role, info in rep.get("roles", {}).items():
            with ui.row().classes("items-start gap-2 flex-nowrap"):
                ui.label(f"{info['label']} ({info['copies']})").classes("oy-adv-crit w-44 shrink-0")
                self.text([x for i, cid in enumerate(info["cards"][:12]) for x in ((", ",) if i else ()) +
                           ({"card": cid},)])
        probs = rep.get("problems") or []
        ui.label(f"Potential problems ({len(probs)})").classes("text-sm font-semibold text-white mt-2")
        if not probs:
            ui.label("No problems detected by the heuristics.").classes("text-xs oy-text-faint")
        for pr in probs:
            with ui.row().classes("items-start gap-1 flex-nowrap oy-advisor-problem"):
                ui.icon("warning", size="xs").classes("oy-adv-warn")
                self.text(pr["text"])
        swaps = rep.get("swaps") or []
        ui.label("Possible replacements").classes("text-sm font-semibold text-white mt-2")
        if not swaps:
            ui.label("No replacement suggestions (no low-synergy card without a key role was found).").classes(
                "text-xs oy-text-faint")
        for s in swaps:
            with ui.row().classes("w-full items-center gap-2 flex-wrap oy-adv-row oy-advisor-swap"):
                self.text(s["text"])
                ui.button("Compare", icon="compare_arrows", on_click=lambda _=None, sw=s: self.compare_dialog(sw)).props(
                    "dense flat no-caps color=grey-4")
                ui.button(f"Replace {s['copies']}×", icon="swap_horiz",
                          on_click=lambda _=None, sw=s: self.apply_swap(sw)).props("dense no-caps color=secondary")

    async def compare_dialog(self, swap: Dict[str, Any]) -> None:
        main, extra, side = self.deck_lists()
        after = list(main)
        n = 0
        for _ in range(int(swap.get("copies", 1))):
            if swap["remove"] in after:
                after.remove(swap["remove"])
                n += 1
        after += [swap["add"]] * n
        res = await advisor_service.compare({"main": main, "extra": extra, "side": side},
                                            {"main": after, "extra": extra, "side": side}, self.options())
        with ui.dialog() as dlg, ui.card().classes("p-4 min-w-[320px] oy-advisor-compare"):
            ui.label(f"Replace {n}× {self.name(swap['remove'])} with {self.name(swap['add'])}").classes(
                "text-base font-semibold")
            rows = [("Main Deck", "main", ""), ("Starters", "starters", ""), ("≥1 starter in 5", "starter_5", "%"),
                    ("Interruptions", "interruptions", ""), ("≥1 interruption in 5", "interruption_5", "%"),
                    ("Average synergy", "synergy", "")]
            with ui.grid(columns=3).classes("gap-x-6 gap-y-1 text-sm"):
                ui.label("")
                ui.label("Before").classes("font-semibold")
                ui.label("After").classes("font-semibold")
                for label, key, unit in rows:
                    ui.label(label)
                    ui.label(f"{res['before'][key]}{unit}")
                    ui.label(f"{res['after'][key]}{unit}")
            ui.label("Heuristic comparison; the deck is not changed until you press Replace.").classes(
                "text-[11px] oy-text-faint")
            with ui.row().classes("gap-2"):
                ui.button("Close", on_click=dlg.close).props("flat no-caps")
                ui.button("Replace", on_click=lambda: (dlg.close(), asyncio.create_task(self.apply_swap(swap)))).props(
                    "no-caps color=secondary")
        dlg.open()

    def render_engine(self) -> None:
        enabled = bool(config_manager.get_value("advisor_simulation", False))
        ui.label("Experimental: the duel engine deals opening hands from your deck (same seeds for every variant) and "
                 "reports which plays are legal from those hands. This is a measurement of rules-level playability, "
                 "not of deck strength; no AI win rates are used.").classes("text-xs oy-text-muted")
        if not enabled:
            ui.label("Enable “Engine-assisted analysis” in Settings → Deck Advisor to use this.").classes(
                "text-sm oy-adv-warn")
            return
        swaps = (self.analysis or {}).get("swaps") or []
        options = {"": "Current deck only"}
        for i, s in enumerate(swaps):
            options[str(i)] = f"Current vs. replacing {self.name(s['remove'])} → {self.name(s['add'])}"
        sel = ui.select(options, value="", label="Compare").props("dense outlined dark").classes("w-96")

        async def run() -> None:
            main, extra, _side = self.deck_lists()
            after = None
            if sel.value:
                s = swaps[int(sel.value)]
                a = list(main)
                n = 0
                for _ in range(int(s.get("copies", 1))):
                    if s["remove"] in a:
                        a.remove(s["remove"])
                        n += 1
                after = {"main": a + [s["add"]] * n, "extra": extra}
            self.sim = {"running": True}
            self.render_body.refresh()
            self.sim = await advisor_service.simulate({"main": main, "extra": extra}, after, hands=200)
            self.render_body.refresh()

        ui.button("Measure 200 opening hands", icon="science", on_click=run).props("dense no-caps color=secondary")
        sim = self.sim
        if sim and sim.get("running"):
            ui.spinner()
        elif sim and not sim.get("ok"):
            ui.label(sim.get("error")).classes("text-sm oy-adv-warn")
        elif sim:
            with ui.grid(columns=3).classes("gap-x-6 gap-y-1 text-sm oy-advisor-sim"):
                ui.label("")
                ui.label("Current").classes("font-semibold")
                ui.label("Variant" if sim.get("after") else "").classes("font-semibold")
                for label, key in (("Hands with a legal play", "any_legal_play"),
                                   ("Hands where a starter can be used", "starter_legal_play"),
                                   ("Hands with no legal play (only Set)", "no_legal_play"),
                                   ("Avg. playable cards", "avg_legal_cards")):
                    ui.label(label)
                    ui.label(f"{sim['before'][key]}" + ("%" if key != "avg_legal_cards" else ""))
                    ui.label(f"{sim['after'][key]}" + ("%" if key != "avg_legal_cards" else "") if sim.get("after")
                             else "")
            ui.label(f"Measured with the rules engine on {sim['hands']} identical seeds (going first). "
                     "“Starter” uses the heuristic classification.").classes("text-[11px] oy-text-faint")

    def render_excluded(self) -> None:
        key = self.deck_storage_key()
        ids = sorted(advisor_service.exclusions(key)) + sorted(self.dismissed)
        if not ids:
            ui.label("No excluded or dismissed cards.").classes("text-sm oy-text-muted")
            return
        for cid in ids:
            with ui.row().classes("items-center gap-2"):
                ui.label(self.name(cid)).classes("oy-adv-link").on("click", lambda _=None, c=cid: self.preview(c))
                ui.label("dismissed (session)" if cid in self.dismissed else "excluded").classes("oy-adv-crit")
                ui.button("Restore", on_click=lambda _=None, c=cid: self.restore(c)).props("dense flat no-caps color=grey-4")
        ui.button("Restore all", on_click=lambda: self.restore(None)).props("dense flat no-caps color=grey-4")


def render_on_change_hook(panel: Optional[DeckAdvisorPanel]) -> Callable[[], None]:
    def hook() -> None:
        if panel is not None:
            panel.schedule()
    return hook


def advisor_enabled() -> bool:
    return bool(config_manager.get_value("advisor_enabled", True)) and os.environ.get("OPENYUGI_ADVISOR") != "0"
