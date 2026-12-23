"""Deck Builder → Deck Generator workspace.

Workflow: configure → analyse the collection → generate (background worker with progress and
cancel) → review proposals → use one (preview, save as a new deck after confirmation, open in
the Deck Builder, compare, optimise further, alternative, YDK export, opening-hand test,
automated duel, ownership check, storage pull-list, upgrade suggestions).

Nothing is saved or changed without an explicit confirmation; collections are never touched.
"""
from __future__ import annotations

import asyncio
import time
import logging
from collections import Counter
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from nicegui import ui
from src.ui.components.page_timer import page_timer

from src.core.config import config_manager
from src.core.persistence import persistence
from src.services.advisor.mechanics import ADVANCED, CLASS_LABELS, CLASSES, FOCUS
from src.services.generator.budgets import labels as budget_labels
from src.services.advisor.runtime import generator_service, index_sync
from src.services.advisor.service import advisor_service
from src.services.banlist_service import banlist_service
from src.services.generator.optimizer import GOALS
from src.services.generator.service import GEN_DEFAULTS
from src.services.history.filters import HistoryFilter
from src.services.image_manager import image_manager
from src.ui.components.history_filter_ui import history_filter_controls

logger = logging.getLogger(__name__)

DIVERSITY_LABELS = {"quality": "Highest estimated quality", "balanced": "Balanced diversity",
                    "max": "Maximum strategic diversity", "variants": "Optimised variants of one archetype"}
EFFORT_LABELS = budget_labels()
OWNERSHIP_LABELS = {"owned": "Only cards I own", "owned_suggest": "Owned decks + missing-card suggestions",
                    "any": "Any eligible cards (unowned allowed)"}
STAGE_ORDER = ["Preparing card pool", "Discovering strategies", "Constructing candidate decks",
               "Optimizing card selections", "Validating decks", "Optional simulation", "Ranking proposals"]


def _cfg(key: str) -> Any:
    v = config_manager.get_value(key, GEN_DEFAULTS.get(key))
    return GEN_DEFAULTS.get(key) if v is None else v


class DeckGeneratorPanel:
    def __init__(self, page: Any):
        self.page = page
        self.history = HistoryFilter.from_dict(config_manager.get_value("generator_history", None) or {
            "region": _cfg("generator_region"), "eligibility": _cfg("generator_eligibility")})
        self.s: Dict[str, Any] = {
            "collections": list(_cfg("generator_collections") or []), "ownership": "owned", "budget": None,
            "mechanics": {"states": {c: "allowed" for c in CLASSES}, "extra_deck": "auto", "extra_max": 15,
                          "focus": []},
            "main_size": int(_cfg("generator_main_size")), "auto_size": False, "side_size": 0,
            "banlist_name": "", "goal": _cfg("generator_goal"), "archetype": "", "mechanic": "",
            "count": int(_cfg("generator_count")), "diversity": _cfg("generator_diversity"),
            "effort": _cfg("generator_effort"), "time_budget": int(_cfg("generator_time_budget")),
            "simultaneous": False, "reserve_decks": [], "engine_validation": bool(_cfg("generator_engine_validation")),
            "seed": 1,
        }
        self.analysis: Optional[Dict[str, Any]] = None
        self.job = None
        self.result: Optional[Dict[str, Any]] = None
        self.validation: Dict[str, Dict[str, Any]] = {}
        self.upgrades: Dict[str, Dict[str, Any]] = {}
        self._timer = None
        self.banlist_meta: Dict[str, Any] = {}

    # ------------------------------------------------------------------ helpers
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
            return c.card_images[0].image_url_small
        return None

    async def preview_card(self, cid: int) -> None:
        c = self.card(cid)
        if c is not None:
            await self.page.open_deck_builder_wrapper(c)

    def link(self, cid: int, classes: str = "") -> None:
        ui.label(self.name(cid)).classes("oy-adv-link inline " + classes).on(
            "click", lambda _=None, c=cid: self.preview_card(c))

    def cards_inline(self, ids: List[int], limit: int = 8) -> None:
        with ui.row().classes("gap-x-2 gap-y-0 flex-wrap items-baseline"):
            for cid in ids[:limit]:
                self.link(int(cid), "text-xs")
            if len(ids) > limit:
                ui.label(f"+{len(ids) - limit} more").classes("text-xs oy-text-faint")

    async def settings_for_job(self) -> Dict[str, Any]:
        s = dict(self.s)
        s["history"] = self.history.as_dict()
        ban: Dict[str, str] = {}
        genesys = False
        if s.get("banlist_name"):
            data = await banlist_service.load_banlist(s["banlist_name"])
            ban = data.get("cards") or {}
            genesys = data.get("type") == "genesys"
            self.banlist_meta = {"name": s["banlist_name"], "date": data.get("date")}
        else:
            self.banlist_meta = {"name": "None (unrestricted copy limits of 3)", "date": None}
        s["banlist"], s["genesys"] = ban, genesys
        s["ownership"] = "any" if self.s["ownership"] == "any" else "owned"
        return s

    # ------------------------------------------------------------------ build
    def build(self) -> None:
        with ui.column().classes("w-full gap-3 oy-deck-generator") as root:
            self.root = root                       # stable parent for dialogs (results are refreshed)
            ui.label("DECK GENERATOR").classes("oy-seclabel")
            ui.label("Complete decks built from your collection").classes("text-xl font-semibold text-white")
            ui.label("Decks are optimised from card relationships (the Deck Advisor's evidence) under your "
                     "ownership, history, mechanic and banlist constraints. Quality scores are heuristic estimates, "
                     "not win rates.").classes("text-xs oy-text-muted")
            self.render_config()
            self.render_status()
            self.render_analysis()
            self.render_results()

    def render_config(self) -> None:
        s = self.s
        with ui.column().classes("w-full oy-card p-3 gap-2"):
            ui.label("1 · Configure").classes("text-sm font-semibold text-white")
            with ui.row().classes("w-full items-end gap-3 flex-wrap"):
                cols = {}
                try:
                    for c in persistence.list_collections():
                        cols[c] = c.rsplit(".", 1)[0]
                except Exception:
                    pass
                ui.select(cols, value=[c for c in s["collections"] if c in cols], multiple=True,
                          label="Collections (empty = all)",
                          on_change=lambda e: s.__setitem__("collections", list(e.value or []))).props(
                    "dense outlined dark use-chips").classes("w-full sm:w-auto sm:min-w-[260px] oy-gen-collections")
                ui.select(OWNERSHIP_LABELS, value=s["ownership"], label="Ownership",
                          on_change=lambda e: s.__setitem__("ownership", e.value)).props(
                    "dense options-dense outlined dark").classes("w-full sm:w-72 oy-gen-ownership")
                ui.number("Budget for missing cards (€)", value=s["budget"], min=0, step=1,
                          on_change=lambda e: s.__setitem__("budget", e.value if e.value not in ("", None) else None)
                          ).props("dense outlined dark clearable").classes("w-full sm:w-52")
                decks = self._all_decks()
                ui.select(decks, value=s["reserve_decks"], multiple=True, label="Reserve cards of existing decks",
                          with_input=True, on_change=lambda e: s.__setitem__("reserve_decks", list(e.value or [])))\
                    .props("dense outlined dark use-chips").classes("w-full sm:w-auto sm:min-w-[240px]")
            with ui.expansion("Historical card pool", icon="history", value=True).classes("w-full oy-gen-history") \
                    .props("dense"):
                history_filter_controls(self.history, lambda: config_manager.set_values(
                    {"generator_history": self.history.as_dict()}))
            with ui.expansion("Monster types & summoning mechanics", icon="category", value=True) \
                    .classes("w-full oy-gen-mechanics").props("dense"):
                with ui.grid(columns="repeat(auto-fill, minmax(190px, 1fr))").classes("w-full gap-2"):
                    for c in CLASSES:
                        options = {"allowed": "Allowed", "forbidden": "Forbidden"}
                        if c in ADVANCED:
                            options = {"allowed": "Allowed", "required": "Required", "forbidden": "Forbidden"}
                        ui.select(options, value=s["mechanics"]["states"][c], label=CLASS_LABELS[c],
                                  on_change=lambda e, c=c: s["mechanics"]["states"].__setitem__(c, e.value)).props(
                            f'dense options-dense outlined dark data-mechanic="{c}"').classes(f"oy-gen-mech-{c}")
                with ui.row().classes("w-full items-end gap-3 flex-wrap"):
                    ui.select({"auto": "Automatic size", "max": "Maximum size", "none": "No Extra Deck"},
                              value=s["mechanics"]["extra_deck"], label="Extra Deck",
                              on_change=lambda e: s["mechanics"].__setitem__("extra_deck", e.value)).props(
                        "dense options-dense outlined dark").classes("w-full sm:w-48 oy-gen-extra")
                    ui.number("Max Extra Deck", value=s["mechanics"]["extra_max"], min=0, max=15,
                              on_change=lambda e: s["mechanics"].__setitem__("extra_max", int(e.value or 0))).props(
                        "dense outlined dark").classes("w-full sm:w-36")
                    ui.select(FOCUS, value=s["mechanics"]["focus"], multiple=True, label="Summoning focus (optional)",
                              on_change=lambda e: s["mechanics"].__setitem__("focus", list(e.value or []))).props(
                        "dense outlined dark use-chips").classes("w-full sm:w-auto sm:min-w-[260px]")
            with ui.expansion("Deck sizes, banlist & strategy", icon="tune", value=True).classes("w-full") \
                    .props("dense"):
                with ui.row().classes("w-full items-end gap-3 flex-wrap"):
                    ui.number("Main Deck size", value=s["main_size"], min=40, max=60,
                              on_change=lambda e: s.__setitem__("main_size", max(40, min(60, int(e.value or 40)))))\
                        .props("dense outlined dark").classes("w-full sm:w-36 oy-gen-main-size")
                    ui.switch("Optimise size automatically", value=s["auto_size"],
                              on_change=lambda e: s.__setitem__("auto_size", bool(e.value))).props("dense")
                    ui.number("Side Deck (0 = none)", value=s["side_size"], min=0, max=15,
                              on_change=lambda e: s.__setitem__("side_size", int(e.value or 0))).props(
                        "dense outlined dark").classes("w-full sm:w-40")
                    bl = {"": "None (casual, 3 copies)"}
                    for b in banlist_service.get_banlists():
                        bl[b] = b.replace("_", " ")
                    ui.select(bl, value=s["banlist_name"], label="Banlist",
                              on_change=lambda e: s.__setitem__("banlist_name", e.value or "")).props(
                        "dense options-dense outlined dark").classes("w-full sm:w-60 oy-gen-banlist")
                with ui.row().classes("w-full items-end gap-3 flex-wrap"):
                    ui.select({k: v["label"] for k, v in GOALS.items()}, value=s["goal"], label="Goal",
                              on_change=lambda e: s.__setitem__("goal", e.value)).props(
                        "dense options-dense outlined dark").classes("w-full sm:w-60 oy-gen-goal")
                    ui.input("Archetype (optional)", value=s["archetype"],
                             on_change=lambda e: s.__setitem__("archetype", (e.value or "").strip())).props(
                        "dense outlined dark").classes("w-full sm:w-52")
                    ui.select({"": "Any", **{m: CLASS_LABELS[m] for m in ADVANCED}}, value=s["mechanic"],
                              label="Mechanic focus", on_change=lambda e: s.__setitem__("mechanic", e.value or "")) \
                        .props("dense options-dense outlined dark").classes("w-full sm:w-48")
                    ui.select({1: "1", 3: "3", 5: "5", 10: "10", 20: "20"}, value=s["count"], label="Decks",
                              on_change=lambda e: s.__setitem__("count", int(e.value))).props(
                        "dense options-dense outlined dark").classes("w-full sm:w-24 oy-gen-count")
                    ui.select(DIVERSITY_LABELS, value=s["diversity"], label="Diversity",
                              on_change=lambda e: s.__setitem__("diversity", e.value)).props(
                        "dense options-dense outlined dark").classes("w-full sm:w-64")
                    ui.select(EFFORT_LABELS, value=s["effort"] if s["effort"] in EFFORT_LABELS else "advanced",
                              label="Optimisation budget",
                              on_change=lambda e: (s.__setitem__("effort", e.value), self.custom_fields.refresh())).props(
                        "dense options-dense outlined dark").classes("w-full sm:w-80 oy-gen-effort")
                    self.custom_fields()
                    ui.number("Time limit (s)", value=s["time_budget"], min=5, max=600,
                              on_change=lambda e: s.__setitem__("time_budget", int(e.value or 30))).props(
                        "dense outlined dark").classes("w-full sm:w-32")
                    ui.number("Seed", value=s["seed"], min=1,
                              on_change=lambda e: s.__setitem__("seed", int(e.value or 1))).props(
                        "dense outlined dark").classes("w-full sm:w-24")
                with ui.row().classes("items-center gap-4 flex-wrap"):
                    ui.switch("Decks must be buildable at the same time", value=s["simultaneous"],
                              on_change=lambda e: s.__setitem__("simultaneous", bool(e.value))).props(
                        "dense").classes("oy-gen-simultaneous")
                    ui.switch("Engine validation (opening hands)", value=s["engine_validation"],
                              on_change=lambda e: s.__setitem__("engine_validation", bool(e.value))).props("dense")
            with ui.row().classes("gap-2"):
                ui.button("Analyse collection", icon="insights", on_click=lambda: self.run("analyze")).props(
                    "no-caps outline color=secondary").classes("oy-gen-analyze")
                ui.button("Generate decks", icon="auto_awesome", on_click=lambda: self.run("generate")).props(
                    "no-caps color=secondary").classes("oy-gen-generate")

    def _all_decks(self) -> Dict[str, str]:
        out = {}
        try:
            for g in persistence.list_deck_groups():
                for f in persistence.list_decks(g):
                    rel = f if g == "main" else f"{g}/{f}"
                    out[rel] = rel.replace(".ydk", "")
        except Exception:
            pass
        return out

    # ------------------------------------------------------------------ jobs
    async def run(self, op: str) -> None:
        if self.job is not None and self.job.status in ("queued", "running"):
            ui.notify("A generation is already running.", type="warning")
            return
        if advisor_service._index is None:
            await asyncio.to_thread(advisor_service._load)
        if advisor_service._index is None:
            ui.notify("The card relationship index is being built; please try again in a moment.", type="warning")
            asyncio.create_task(index_sync.check_all("generator"))
            return
        await index_sync.on_open()
        settings = await self.settings_for_job()
        if op == "generate":
            self.result = None
            self.validation.clear()
            self.upgrades.clear()
        self.job = generator_service.start(op, settings)
        self.render_status.refresh()
        if self._timer is None:
            self._timer = page_timer(0.5, self._poll)
        else:
            self._timer.activate()

    async def cancel(self) -> None:
        if self.job is not None:
            await generator_service.cancel(self.job.id)
            # the button lives in the refreshed status area; use the stable panel root
            with self.root:
                ui.notify("Generation cancelled.")
                self.render_status.refresh()

    async def _poll(self) -> None:
        job = self.job
        if job is None:
            return
        self.render_status.refresh()
        if job.status in ("done", "cancelled", "error"):
            if self._timer is not None:
                self._timer.deactivate()
            if job.status == "done" and job.result:
                if job.op == "analyze":
                    self.analysis = job.result
                    self.render_analysis.refresh()
                elif job.op == "generate":
                    self.result = job.result
                    self.analysis = job.result.get("analysis")
                    self.render_analysis.refresh()
                    await self._revalidate_all()
                    self.render_results.refresh()
                elif job.op == "upgrade":
                    self.upgrades[job.settings.get("deck_id")] = job.result
                    self.render_results.refresh()

    async def _revalidate_all(self) -> None:
        if not self.result:
            return
        settings = await self.settings_for_job()
        for d in self.result.get("decks") or []:
            try:
                self.validation[d["id"]] = await asyncio.to_thread(generator_service.revalidate, d, settings)
            except Exception as exc:
                self.validation[d["id"]] = {"error": str(exc)}

    @ui.refreshable
    def render_status(self) -> None:
        job = self.job
        with ui.column().classes("w-full gap-1 oy-gen-status"):
            st = index_sync.status()
            ui.label(f"Collection revision {st['collection_revision']} · last index check "
                     f"{(st.get('last_check') or 'never').replace('T', ' ')}").classes("text-[11px] oy-text-faint")
            if job is None:
                return
            if job.status in ("queued", "running"):
                with ui.row().classes("items-center gap-3 w-full"):
                    ui.spinner(size="sm")
                    ui.label(f"{job.stage or 'Queued'} {('– ' + job.message) if job.message else ''}").classes(
                        "text-sm oy-gen-stage")
                    ui.button("Cancel", icon="stop", on_click=self.cancel).props(
                        "dense no-caps color=red-5 outline").classes("oy-gen-cancel")
                ui.linear_progress(value=job.fraction, show_value=False).props("color=secondary rounded")
                with ui.row().classes("gap-2 flex-wrap"):
                    for st_name in STAGE_ORDER:
                        done = STAGE_ORDER.index(st_name) < (STAGE_ORDER.index(job.stage)
                                                             if job.stage in STAGE_ORDER else -1)
                        ui.badge(st_name, color="positive" if done else ("purple" if st_name == job.stage
                                                                          else "grey-8"))
            elif job.status == "cancelled":
                ui.label("Cancelled. No deck was saved and nothing was changed.").classes("text-sm text-amber-300 "
                                                                                          "oy-gen-cancelled")
            elif job.status == "error":
                ui.label(f"Generation failed: {job.error}").classes("text-sm text-red-400")
            elif job.status == "done" and job.op == "generate" and self.result:
                t = self.result.get("timings") or {}
                ui.label(f"Finished in {t.get('total_s', '?')} s (worker) · {job.public()['elapsed']} s total"
                         + (f" · peak worker memory {self.result.get('peak_rss_mb')} MB"
                            if self.result.get("peak_rss_mb") else "")).classes("text-xs oy-text-muted oy-gen-done")

    @ui.refreshable
    def render_analysis(self) -> None:
        a = self.analysis
        if not a:
            return
        rep = (self.result or {}).get("report") or {}
        with ui.column().classes("w-full oy-card p-3 gap-2 oy-gen-analysis"):
            ui.label("2 · Collection analysis").classes("text-sm font-semibold text-white")
            p = a["pool"]
            with ui.grid(columns="repeat(auto-fill, minmax(160px, 1fr))").classes("w-full gap-2"):
                for label, value in (("Eligible cards", p["cards"]), ("Eligible copies", p["copies"]),
                                     ("Main Deck copies", p["main_copies"]), ("Extra Deck cards", p["extra_cards"]),
                                     ("Feasible strategies", a["feasible"]),
                                     ("Excluded by mechanics", p["excluded_by_mechanics"])):
                    with ui.card().classes("p-2"):
                        ui.label(str(value)).classes("text-base font-bold text-white")
                        ui.label(label).classes("text-[10px] oy-text-faint")
            excl = p.get("excluded_other") or {}
            if excl:
                ui.label("Excluded by the historical filter: " + ", ".join(
                    f"{k.replace('_', ' ')} {v}" for k, v in excl.items())).classes("text-xs oy-text-muted "
                                                                                     "oy-gen-excluded")
            if rep.get("history"):
                ui.label(f"Card pool: {rep['history']}" + (f" · {rep['inferred_dates']} cards with inferred dates"
                                                           if rep.get("inferred_dates") else "")).classes(
                    "text-xs oy-text-muted")
            for err in (rep.get("history_errors") or []) + (a.get("rule_errors") or []):
                ui.label(err).classes("text-xs text-amber-300")
            for mech, info in (a.get("requirements") or {}).items():
                if not info.get("ok"):
                    ui.label(f"Required {CLASS_LABELS[mech]} cannot be used: {info.get('reason')}").classes(
                        "text-xs text-red-400 oy-gen-impossible")
            if not a.get("enough_for_deck"):
                ui.label("The eligible pool does not contain enough Main Deck copies for a complete deck.").classes(
                    "text-xs text-red-400")
            with ui.expansion(f"Strategies ({len(a['strategies'])})", icon="account_tree").classes("w-full") \
                    .props("dense"):
                for st in a["strategies"][:25]:
                    with ui.row().classes("w-full items-start gap-2 flex-nowrap"):
                        ui.icon("check_circle" if st["buildable"] else "block", size="xs").classes(
                            "oy-text-green" if st["buildable"] else "text-red-400")
                        with ui.column().classes("gap-0"):
                            ui.label(f"{st['name']} ({st['kind']}) · score {st['score']}").classes(
                                "text-xs font-semibold")
                            ui.label("; ".join(st["reasons"])).classes("text-[11px] oy-text-muted")
                            if st.get("missing"):
                                with ui.row().classes("items-baseline gap-1"):
                                    ui.label("Referenced but not available:").classes("text-[11px] oy-text-faint")
                                    self.cards_inline(st["missing"], 5)

    # ------------------------------------------------------------------ results
    @ui.refreshable
    def render_results(self) -> None:
        r = self.result
        if not r:
            return
        decks = r.get("decks") or []
        with ui.column().classes("w-full gap-2 oy-gen-results"):
            ui.label(f"3 · Proposals ({len(decks)})").classes("text-sm font-semibold text-white")
            for note in r.get("notes") or []:
                ui.label(note).classes("text-xs text-amber-300 oy-gen-note")
            if r.get("allocation"):
                al = r["allocation"]
                ui.label(f"Simultaneous allocation: {al['decks']} deck(s) · over-allocated cards: "
                         f"{len(al['over_allocated'])}").classes("text-xs oy-text-muted oy-gen-allocation")
            if len(decks) >= 2:
                ui.button("Compare proposals", icon="compare_arrows", on_click=self.compare_dialog).props(
                    "dense flat no-caps color=grey-4")
            for d in decks:
                self.render_deck(d)

    def render_deck(self, d: Dict[str, Any]) -> None:
        q = d["quality"]
        v = self.validation.get(d["id"]) or {}
        with ui.expansion(value=False).classes("w-full oy-adv-row oy-gen-deck").props(
                f'dense data-deck-id="{d["id"]}"') as exp:
            with exp.add_slot("header"):
                with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                    ui.label(d["name"]).classes("text-sm font-semibold text-white oy-gen-deck-name")
                    ui.badge(f"Quality {q['quality']:.0f}/100 (est.)", color="purple-9")
                    ui.badge(f"Main {d['sizes']['main']} · Extra {d['sizes']['extra']} · Side {d['sizes']['side']}",
                             color="blue-grey-8")
                    if v.get("fully_owned"):
                        ui.badge("Fully owned (checked " + v["checked"] + ")", color="positive").classes(
                            "oy-gen-owned")
                    elif v.get("short"):
                        ui.badge(f"Missing {sum(v['short'].values())} copies", color="red-8")
                    if d.get("incomplete"):
                        ui.badge("Incomplete", color="red-8")
                    if d.get("unmet_requirements"):
                        ui.badge("Requirement not met", color="amber-9")
            self.render_deck_body(d)

    def render_deck_body(self, d: Dict[str, Any]) -> None:
        q = d["quality"]
        v = self.validation.get(d["id"]) or {}
        rep = (self.result or {}).get("report") or {}
        with ui.column().classes("w-full gap-2"):
            with ui.row().classes("gap-x-4 gap-y-1 flex-wrap text-xs oy-text-muted"):
                ui.label(f"Strategy: {d.get('strategy')} ({d.get('strategy_kind')})")
                ui.label(f"Primary: {d.get('primary_archetype') or '–'}"
                         + (f" · secondary: {', '.join(d['secondary'])}" if d.get("secondary") else ""))
                ui.label("Mechanics: " + (", ".join(CLASS_LABELS.get(m, m) for m in d["mechanics"]) or "–"))
                ui.label(f"Synergy {q['synergy']} · consistency {q['consistency']}% starter in 5 · cohesion "
                         f"{q['cohesion']}%")
                ui.label(f"Card pool: {rep.get('history') or 'All editions'}")
                ui.label(f"Banlist: {self.banlist_meta.get('name') or '–'}"
                         + (f" (effective {self.banlist_meta['date']})" if self.banlist_meta.get("date") else ""))
                ui.label(f"Ownership checked against collection revision {v.get('collection_revision', '?')}")
            if d.get("incomplete"):
                for x in d["incomplete"]:
                    ui.label(x).classes("text-xs text-red-400")
            with ui.row().classes("gap-6 flex-wrap"):
                with ui.column().classes("gap-0"):
                    ui.label("Strengths").classes("text-xs font-semibold oy-text-green")
                    for s in d.get("strengths") or ["–"]:
                        ui.label(s).classes("text-xs")
                with ui.column().classes("gap-0"):
                    ui.label("Weaknesses").classes("text-xs font-semibold text-amber-300")
                    for s in d.get("weaknesses") or ["–"]:
                        ui.label(s).classes("text-xs")
            mc = q.get("monte_carlo") or {}
            p = q["probabilities"]
            ui.label(f"Exact: ≥1 starter in 5 {p['starter_5']}% · in 6 {p['starter_6']}% · ≥1 searcher "
                     f"{p['searcher_5']}% · ≥1 interruption {p['interruption_5']}%. Monte Carlo ({mc.get('hands')} "
                     f"hands, seed {mc.get('seed')}): no starter/searcher {mc.get('no_starter_or_searcher')}% · brick "
                     f"{mc.get('brick_hand')}% · starter + follow-up {mc.get('starter_plus_followup')}% · duplicate "
                     f"situational {mc.get('duplicate_situational')}%. Estimates for the role classification, not win "
                     "rates.").classes("text-[11px] oy-text-faint")
            eng = d.get("engine")
            if eng:
                if eng.get("error"):
                    ui.label(f"Engine validation unavailable: {eng['error']}").classes("text-[11px] text-amber-300")
                elif eng.get("hands"):
                    ui.label(f"Measured with the rules engine ({eng['hands']} hands, going first): legal play "
                             f"{eng['any_legal_play']}% · starter usable {eng['starter_legal_play']}% · no legal play "
                             f"{eng['no_legal_play']}% (first legal actions).")\
                        .classes("text-[11px] oy-text-green oy-gen-engine")
                self.render_lines(eng.get("lines"))
            if d.get("optimization"):
                self.render_optimization(d["optimization"])
            if v.get("short"):
                with ui.row().classes("items-baseline gap-1 flex-wrap"):
                    ui.label("Not owned right now:").classes("text-xs text-red-400")
                    for cid, n in v["short"].items():
                        ui.label(f"{n}×").classes("text-xs")
                        self.link(int(cid), "text-xs")
            self.render_lists(d)
            self.render_strategy(d)
            up = self.upgrades.get(d["id"])
            if up:
                with ui.column().classes("gap-1 oy-gen-upgrade"):
                    ui.label(f"Upgrade suggestions (known cost €{up['known_cost']:.2f}"
                             + (f", {up['unknown_price_copies']} copies without known price" if
                                up["unknown_price_copies"] else "")
                             + (f"; {up['unknown_price_held_back']} copies without known price left out by the budget"
                                if up.get("unknown_price_held_back") else "") + ")").classes("text-xs font-semibold")
                    for a in up["add"]:
                        with ui.row().classes("items-baseline gap-1"):
                            ui.label(f"+{a['copies']}").classes("text-xs oy-text-green")
                            self.link(a["card_id"], "text-xs")
                            ui.label(f"(buy {a['buy']}, " + (f"€{a['price']:.2f}" if a["price"] is not None
                                                             else "price unknown") + ")").classes("text-[11px]")
                    for rm in up["remove"]:
                        with ui.row().classes("items-baseline gap-1"):
                            ui.label(f"−{rm['copies']}").classes("text-xs text-red-400")
                            self.link(rm["card_id"], "text-xs")
            self.render_actions(d)

    def render_lines(self, m: Optional[Dict[str, Any]]) -> None:
        if not m:
            return
        p, i = m.get("passive") or {}, m.get("interrupt") or {}

        def pct(v):
            return f"{round(100 * (v or 0))}%"
        with ui.column().classes("gap-0 oy-gen-lines"):
            ui.label(f"Engine-explored lines ({m.get('hands')} hands, {m.get('scope')}, beam {m.get('beam')}, "
                     f"up to {m.get('depth')} actions):").classes("text-[11px] oy-text-green")
            ui.label(f"No interruption: boss monster reached {pct(p.get('boss_rate'))} · starter executed "
                     f"{pct(p.get('starter_executed_rate'))} · searched {p.get('searched_avg')} card(s) · "
                     f"{p.get('extra_avg')} Extra Deck summon(s) · {p.get('monsters_avg')} monster(s) on board · "
                     f"{p.get('interaction_avg')} interaction held · {p.get('resources_avg')} cards left in hand · "
                     f"{p.get('alt_endings_avg')} different boss endings").classes("text-[11px]")
            if i:
                ui.label(f"Opponent interrupts once (hand trap): boss reached {pct(i.get('boss_rate'))} · "
                         f"{i.get('monsters_avg')} monster(s) · searched {i.get('searched_avg')}"
                         + (f" · recovery {pct(m.get('recovery_ratio'))} of the uninterrupted rate"
                            if m.get("recovery_ratio") is not None else "")).classes("text-[11px]")
            ui.label("Legal lines found by the rules engine within the budget; not proof of the strongest line and "
                     "not a win rate.").classes("text-[10px] oy-text-faint")

    def render_optimization(self, o: Dict[str, Any]) -> None:
        imp = o.get("improvement") or {}
        with ui.expansion(f"Optimised by engine feedback (engine score {imp.get('engine_score', 0):+.3f}, "
                          f"confidence {o.get('confidence')})", icon="trending_up") \
                .classes("w-full text-xs oy-gen-optimization").props("dense"):
            ui.label(f"Boss reached {imp.get('boss_rate', 0):+.0%} · Extra Deck summons {imp.get('extra_avg', 0):+} · "
                     f"monsters {imp.get('monsters_avg', 0):+} · interaction {imp.get('interaction_avg', 0):+} · "
                     f"after interruption {imp.get('recovery_boss_rate', 0):+.0%}").classes("text-[11px]")
            for c in o.get("changes") or []:
                with ui.row().classes("items-baseline gap-1 flex-nowrap"):
                    delta = c["to"] - c["from"]
                    ui.label(f"{delta:+d}").classes("text-[11px] " + ("oy-text-green" if delta > 0 else "text-red-400"))
                    self.link(int(c["card_id"]), "text-[11px]")
                    ui.label(f"({c['from']} → {c['to']}): {c['reason']}").classes("text-[11px] oy-text-muted")
            ui.label(o.get("limitations", "")).classes("text-[10px] oy-text-faint")
            orig = o.get("original") or {}
            ui.button("Show original deck", icon="history", on_click=lambda: self.preview_dialog(
                {"name": "Original (before optimisation)", "main": orig.get("main", []),
                 "extra": orig.get("extra", []), "side": []})).props("dense flat no-caps color=grey-4")

    def render_lists(self, d: Dict[str, Any]) -> None:
        reasons = {c["card_id"]: c for c in d["explanation"]["cards"]}
        for zone in ("main", "extra", "side"):
            ids = d[zone]
            if not ids:
                continue
            ui.label(f"{zone.capitalize()} Deck ({len(ids)})").classes("text-xs font-semibold text-white mt-1")
            with ui.column().classes("w-full gap-0 oy-gen-list"):
                for cid, n in Counter(ids).most_common():
                    info = reasons.get(cid) or {}
                    with ui.row().classes("w-full items-start gap-2 flex-nowrap oy-gen-card").props(
                            f'data-card-id="{cid}"'):
                        ui.label(f"{n}×").classes("text-xs w-6 shrink-0")
                        with ui.column().classes("gap-0 min-w-0"):
                            with ui.row().classes("items-baseline gap-2 flex-wrap"):
                                self.link(cid, "text-xs font-semibold")
                                if info.get("roles"):
                                    ui.label(", ".join(info["roles"][:4])).classes("text-[10px] oy-text-faint")
                            if info.get("reason"):
                                ui.label(info["reason"]).classes("text-[11px] oy-text-muted")
                            for e in (info.get("evidence") or [])[:1]:
                                self.evidence_text(e["text"])

    def evidence_text(self, parts: List[Any]) -> None:
        with ui.element("div").classes("text-[11px] oy-text-faint"):
            for p in parts:
                if isinstance(p, dict) and "card" in p:
                    self.link(int(p["card"]), "text-[11px]")
                else:
                    ui.label(str(p)).classes("inline")

    @ui.refreshable
    def custom_fields(self) -> None:
        if self.s.get("effort") != "custom":
            return
        c = self.s.setdefault("custom", {"time": 300, "hands": 20, "beam": 3, "depth": 6, "rounds": 2, "decks": 3})
        with ui.row().classes("items-end gap-2 flex-wrap oy-gen-custom"):
            for key, label, lo, hi in (("time", "Time limit (s)", 10, 1800), ("hands", "Engine hands", 4, 60),
                                       ("beam", "Beam width", 1, 6), ("depth", "Actions per line", 2, 10),
                                       ("rounds", "Improvement rounds", 0, 5), ("decks", "Decks analysed", 1, 10)):
                ui.number(label, value=c.get(key), min=lo, max=hi, step=1,
                          on_change=lambda e, k=key: c.__setitem__(k, int(e.value or 0))).props(
                    "dense outlined dark").classes("w-32")

    def render_strategy(self, d: Dict[str, Any]) -> None:
        n = d["explanation"]["narrative"]
        with ui.expansion("How this deck works", icon="menu_book").classes("w-full text-xs oy-gen-strategy") \
                .props("dense"):
            for label, key in (("Core cards", "core"), ("Starters", "starters"), ("Search targets", "search_targets"),
                               ("Extenders", "extenders"), ("Boss monsters", "bosses"),
                               ("Defensive options", "defensive"), ("Removal", "removal"),
                               ("Situational cards", "situational"), ("Flexible support", "flexible")):
                if n.get(key):
                    with ui.row().classes("items-baseline gap-2 flex-nowrap"):
                        ui.label(label).classes("text-[11px] oy-adv-crit w-32 shrink-0")
                        self.cards_inline(n[key], 10)
            for r in n.get("summoning_routes") or []:
                with ui.row().classes("items-baseline gap-1 flex-wrap"):
                    ui.label("Summoning route:").classes("text-[11px] oy-adv-crit")
                    self.link(r["card_id"], "text-[11px]")
                    ui.label("with").classes("text-[11px]")
                    self.cards_inline(r["materials"], 4)
            for loop in n.get("resource_loops") or []:
                with ui.row().classes("items-baseline gap-1"):
                    ui.label("Resource loop:").classes("text-[11px] oy-adv-crit")
                    self.cards_inline(loop, 2)
            comp = d.get("composition") or {}
            if comp:
                ui.label("Composition: " + " · ".join(f"{v} {k}" for k, v in comp.items())).classes(
                    "text-[11px] oy-text-muted oy-gen-composition")
            for r in (d.get("static_routes") or [])[:6]:
                with ui.row().classes("items-baseline gap-1 flex-wrap oy-gen-route"):
                    ui.label("Engine route (static):").classes("text-[11px] oy-adv-crit")
                    for i, cid in enumerate(r["cards"]):
                        if i:
                            ui.label("→").classes("text-[11px]")
                        self.link(int(cid), "text-[11px]")
            measured = (d.get("engine") or {}).get("lines") or {}
            if measured.get("routes_seen"):
                ui.label("Routes reproduced by the rules engine: " + "; ".join(measured["routes_seen"][:4])).classes(
                    "text-[11px] oy-gen-route-verified")
            for c in n.get("combos") or []:
                with ui.row().classes("items-baseline gap-1"):
                    ui.label("Suggested combination (unverified):").classes("text-[11px] oy-adv-crit")
                    self.cards_inline(c["cards"], 2)
            for w in n.get("restrictions") or []:
                self.evidence_text(["⚠ "] + list(w["text"]))

    def render_actions(self, d: Dict[str, Any]) -> None:
        with ui.row().classes("gap-1 flex-wrap mt-1"):
            ui.button("Preview", icon="visibility", on_click=lambda: self.preview_dialog(d)).props(
                "dense flat no-caps color=grey-4")
            ui.button("Save as new deck", icon="save", on_click=lambda: self.save_dialog(d)).props(
                "dense no-caps color=secondary").classes("oy-gen-save")
            ui.button("Export YDK", icon="download", on_click=lambda: ui.download(
                generator_service.to_ydk(d).encode(), f"{d['name']}.ydk")).props("dense flat no-caps color=grey-4")
            ui.button("Test opening hands", icon="science", on_click=lambda: self.test_hands(d)).props(
                "dense flat no-caps color=grey-4").classes("oy-gen-test")
            ui.button("Check ownership", icon="inventory", on_click=lambda: self.recheck(d)).props(
                "dense flat no-caps color=grey-4")
            ui.button("Storage pull-list", icon="inventory_2", on_click=lambda: self.pull_list(d)).props(
                "dense flat no-caps color=grey-4")
            ui.button("Optimise further", icon="tune", on_click=lambda: self.optimise(d)).props(
                "dense flat no-caps color=grey-4")
            ui.button("Generate alternative", icon="alt_route", on_click=lambda: self.alternative(d)).props(
                "dense flat no-caps color=grey-4")
            ui.button("Missing-card suggestions", icon="shopping_cart", on_click=lambda: self.upgrade(d)).props(
                "dense flat no-caps color=grey-4")

    # ------------------------------------------------------------------ actions
    def preview_dialog(self, d: Dict[str, Any]) -> None:
        with self.root, ui.dialog() as dlg, ui.card().classes("p-4 max-w-[900px] oy-gen-preview"):
            ui.label(d["name"]).classes("text-base font-semibold")
            for zone in ("main", "extra", "side"):
                if not d[zone]:
                    continue
                ui.label(f"{zone.capitalize()} ({len(d[zone])})").classes("text-sm font-semibold mt-2")
                with ui.grid(columns="repeat(auto-fill, minmax(70px, 1fr))").classes("w-full gap-1"):
                    for cid in d[zone]:
                        src = self.image(cid)
                        with ui.element("div").classes("oy-adv-thumb").on(
                                "click", lambda _=None, c=cid: self.preview_card(c)).tooltip(self.name(cid)):
                            if src:
                                ui.html(f'<img src="{src}" loading="lazy" alt="">')
            ui.button("Close", on_click=dlg.close).props("flat no-caps")
        dlg.open()

    def save_dialog(self, d: Dict[str, Any]) -> None:
        groups = []
        try:
            groups = persistence.list_deck_groups()
        except Exception:
            groups = ["main"]
        with self.root, ui.dialog() as dlg, ui.card().classes("p-4 min-w-[360px] oy-gen-save-dialog"):
            ui.label("Save generated deck as a new deck").classes("text-base font-semibold")
            ui.label("A new deck file is created; existing decks are never overwritten.").classes(
                "text-xs oy-text-muted")
            name = ui.input("Deck name", value=d["name"][:60]).props("outlined dense").classes("w-full oy-gen-name")
            group = ui.select(groups, value="main", label="Folder").props("outlined dense").classes("w-full")
            v = self.validation.get(d["id"]) or {}
            if v.get("short") and self.s["ownership"] == "owned":
                ui.label("Warning: the current inventory no longer covers this deck.").classes("text-xs text-red-400")

            async def confirm() -> None:
                fresh = await asyncio.to_thread(generator_service.revalidate, d, await self.settings_for_job())
                self.validation[d["id"]] = fresh
                saved = await asyncio.to_thread(generator_service.save, d, name.value, group.value or "main")
                dlg.close()
                ui.notify(f"Saved as “{saved}” in {group.value}.", type="positive")
                self._last_saved = (saved, group.value or "main")
                self.after_save_dialog(saved, group.value or "main")
                self.render_results.refresh()

            with ui.row().classes("gap-2"):
                ui.button("Cancel", on_click=dlg.close).props("flat no-caps")
                ui.button("Save", on_click=confirm).props("no-caps color=secondary").classes("oy-gen-confirm-save")
        dlg.open()

    def after_save_dialog(self, name: str, group: str) -> None:
        with self.root, ui.dialog() as dlg, ui.card().classes("p-4 oy-gen-after-save"):
            ui.label(f"“{name}” saved.").classes("text-base font-semibold")
            with ui.row().classes("gap-2"):
                ui.button("Open in Deck Builder", icon="edit_note",
                          on_click=lambda: (dlg.close(), ui.navigate.to(
                              "/decks?" + urlencode({"deck": name, "group": group, "view": "editor"})))).props(
                    "no-caps color=secondary").classes("oy-gen-open")
                ui.button("Start automated duel", icon="gavel",
                          on_click=lambda: (dlg.close(), ui.navigate.to(
                              "/playtest?" + urlencode({"mode": "solo", "p1": name, "p1_group": group})))).props(
                    "no-caps outline color=secondary").classes("oy-gen-duel")
                ui.button("Close", on_click=dlg.close).props("flat no-caps")
        dlg.open()

    async def test_hands(self, d: Dict[str, Any]) -> None:
        if not 40 <= len(d["main"]) <= 60:
            ui.notify("Opening-hand tests need a 40–60 card Main Deck.", type="warning")
            return
        if not advisor_service._duel_bundle_installed():
            ui.notify("Opening-hand tests need the optional duel engine (Settings → Duel Engine).", type="warning")
        else:
            ui.notify("Dealing 200 opening hands and exploring 20 first turns with the duel engine…")
        sim = await advisor_service.simulate({"main": d["main"], "extra": d["extra"]}, None, hands=200)
        if sim.get("ok"):
            d["engine"] = sim["before"]
            # multi-step lines in the background worker (never blocks the server)
            await generator_service._lines(d, {"hands": 20, "beam": 3, "depth": 6, "decks": 1}, 1, time.time() + 90)
        else:
            d["engine"] = {"error": sim.get("error")}
        self.render_results.refresh()

    async def recheck(self, d: Dict[str, Any]) -> None:
        self.validation[d["id"]] = await asyncio.to_thread(generator_service.revalidate, d,
                                                           await self.settings_for_job())
        v = self.validation[d["id"]]
        ui.notify("Fully owned with the current inventory." if v.get("fully_owned") else
                  f"{sum(v['short'].values())} copies are not available right now.",
                  type="positive" if v.get("fully_owned") else "warning")
        self.render_results.refresh()

    async def pull_list(self, d: Dict[str, Any]) -> None:
        from src.core.models import Deck
        from src.services.storage import build_deck_pull_list
        cols = self.s["collections"] or [c for c in persistence.list_collections()]
        col = await asyncio.to_thread(persistence.load_collection, cols[0]) if cols else None
        pl = build_deck_pull_list(Deck(name=d["name"], main=d["main"], extra=d["extra"], side=d["side"]), col,
                                  getattr(self.page, "api_card_map", None))
        with self.root, ui.dialog() as dlg, ui.card().classes("p-4 min-w-[420px] oy-gen-pull"):
            ui.label(f"Storage pull-list · {cols[0] if cols else 'no collection'}").classes("text-base font-semibold")
            ui.label(f"Needed {pl.total_cards_needed} · owned {pl.total_cards_owned} · missing "
                     f"{pl.total_cards_missing}").classes("text-xs")
            for g in pl.groups:
                ui.label(f"{g.display_name} ({g.total_cards})").classes("text-sm font-semibold mt-1")
                for item in g.entries:
                    ui.label(f"{item.quantity_to_pull}× {item.card_name} · {item.set_code} {item.rarity} "
                             f"{item.language}" + (f" · {item.storage_position}" if item.storage_position else ""))\
                        .classes("text-xs")
            if pl.missing_cards:
                ui.label("Missing").classes("text-sm font-semibold mt-1 text-red-400")
                for m in pl.missing_cards:
                    ui.label(f"{m.missing}× {m.card_name}").classes("text-xs")
            ui.button("Close", on_click=dlg.close).props("flat no-caps")
        dlg.open()

    async def optimise(self, d: Dict[str, Any]) -> None:
        self.s.update({"effort": "advanced", "archetype": d.get("primary_archetype") or self.s["archetype"],
                       "count": max(3, self.s["count"]), "diversity": "variants",
                       "time_budget": max(60, self.s["time_budget"])})
        ui.notify("Optimising further (advanced budget: engine-measured lines, variants of this strategy)…")
        await self.run("generate")

    async def alternative(self, d: Dict[str, Any]) -> None:
        self.s.update({"archetype": "", "diversity": "max", "seed": int(self.s["seed"]) + 1})
        settings_avoid = [c["card_id"] for c in d["explanation"]["cards"][:8]]
        self.s["avoid"] = settings_avoid
        ui.notify("Generating alternatives that avoid this deck's core…")
        await self.run("generate")
        self.s.pop("avoid", None)

    async def upgrade(self, d: Dict[str, Any]) -> None:
        settings = await self.settings_for_job()
        settings.update({"deck": {"main": d["main"], "extra": d["extra"]}, "deck_id": d["id"]})
        cards = set(d["main"] + d["extra"])
        prices = {}
        from src.services.data_services import valuation_service
        cheapest = await asyncio.to_thread(valuation_service.cheapest_by_card)
        if cheapest is not None:
            # Every card that may be suggested needs its price, or the budget could not hold it back.
            prices = {str(cid): value for cid, (value, _) in cheapest.items()}
        else:
            from src.ui.components.deck_advisor_panel import DeckAdvisorPanel
            for cid in cards:
                c = self.card(cid)
                if c is not None:
                    p = await asyncio.to_thread(DeckAdvisorPanel.price_lookup, c)
                    if p[0] is not None:
                        prices[str(cid)] = p[0]
        settings["prices"] = prices
        self.job = generator_service.start("upgrade", settings)
        if self._timer is None:
            self._timer = page_timer(0.5, self._poll)
        else:
            self._timer.activate()

    def compare_dialog(self) -> None:
        decks = (self.result or {}).get("decks") or []
        with self.root, ui.dialog() as dlg, ui.card().classes("p-4 max-w-[1000px] oy-gen-compare"):
            ui.label("Compare proposals (estimates)").classes("text-base font-semibold")
            rows = [("Quality (est.)", lambda d: d["quality"]["quality"]),
                    ("Synergy", lambda d: d["quality"]["synergy"]),
                    ("≥1 starter in 5", lambda d: f"{d['quality']['probabilities']['starter_5']}%"),
                    ("Interaction density", lambda d: f"{d['quality']['interaction_density']}%"),
                    ("Main / Extra / Side", lambda d: f"{d['sizes']['main']}/{d['sizes']['extra']}/{d['sizes']['side']}"),
                    ("Primary archetype", lambda d: d.get("primary_archetype") or "–"),
                    ("Mechanics", lambda d: ", ".join(d["mechanics"]))]
            with ui.grid(columns=len(decks) + 1).classes("gap-x-4 gap-y-1 text-xs"):
                ui.label("")
                for d in decks:
                    ui.label(d["name"]).classes("font-semibold")
                for label, fn in rows:
                    ui.label(label).classes("oy-text-muted")
                    for d in decks:
                        ui.label(str(fn(d)))
            ui.button("Close", on_click=dlg.close).props("flat no-caps")
        dlg.open()
