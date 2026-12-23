"""Historical card pool filter controls (shared by the Deck Advisor and the Deck Generator)."""
from __future__ import annotations

import datetime as _dt
from typing import Callable, Dict, List, Optional

from nicegui import ui

from src.services.history.editions import REGION_LABELS
from src.services.history.filters import ERA_LABELS, MODES, HistoryFilter
from src.services.history.service import edition_service

_options_cache: Dict[str, Dict[str, str]] = {}


def edition_options(region: str) -> Dict[str, str]:
    """{edition id: "CODE – Name – year"} in chronological order (localized names appended for search)."""
    ix = edition_service.index()
    if ix is None:
        return {}
    key = f"{region}:{ix.meta.get('fingerprint')}"
    if key not in _options_cache:
        out: Dict[str, str] = {}
        for e in ix.search("", region, limit=0):
            extra = [n for lang, n in (e.get("names") or {}).items() if lang != "en" and n and n != e["name"]][:1]
            label = e["label"] + (f" ({extra[0]})" if extra else "")
            if e["confidence"] == "inferred":
                label += " ≈"
            out[e["id"]] = label
        _options_cache.clear()
        _options_cache[key] = out
    return _options_cache[key]


def history_filter_controls(spec: HistoryFilter, on_change: Callable[[], None], compact: bool = False) -> None:
    """Render controls bound to ``spec`` (mutated in place); ``on_change`` fires after each change."""

    def set_(attr: str, value) -> None:
        setattr(spec, attr, value)
        body.refresh()
        on_change()

    @ui.refreshable
    def body() -> None:
        ix = edition_service.index()
        with ui.row().classes("w-full items-end gap-3 flex-wrap oy-history-filter"):
            ui.select(MODES, value=spec.mode, label="Card pool",
                      on_change=lambda e: set_("mode", e.value)).props("dense options-dense outlined dark") \
                .classes("w-full sm:w-72 oy-history-mode")
            ui.select(REGION_LABELS, value=spec.region, label="Region",
                      on_change=lambda e: set_("region", e.value)).props("dense options-dense outlined dark") \
                .classes("w-full sm:w-52 oy-history-region")
            ui.select({"logical": "Original card availability", "strict": "Strict historical printings"},
                      value=spec.eligibility, label="Eligibility",
                      on_change=lambda e: set_("eligibility", e.value)).props("dense options-dense outlined dark") \
                .classes("w-full sm:w-64 oy-history-eligibility")
        if spec.mode == "all" and not spec.exclude_editions:
            if ix is None:
                ui.label("Edition index not built yet (built automatically in the background).").classes(
                    "text-xs oy-text-faint")
            return
        if ix is None:
            ui.label("The edition index is not available yet; historical filters cannot be applied.").classes(
                "text-xs text-amber-300")
            return
        opts = edition_options(spec.region)
        with ui.row().classes("w-full items-end gap-3 flex-wrap"):
            if spec.mode in ("upto", "from", "between"):
                ui.select(opts, value=spec.edition_a if spec.edition_a in opts else None, with_input=True,
                          label="Up to and including edition" if spec.mode == "upto" else "From edition",
                          on_change=lambda e: set_("edition_a", e.value)).props(
                    "dense options-dense outlined dark clearable").classes("w-full sm:w-auto sm:min-w-[380px] oy-history-edition-a")
            if spec.mode == "between":
                ui.select(opts, value=spec.edition_b if spec.edition_b in opts else None, with_input=True,
                          label="Until edition", on_change=lambda e: set_("edition_b", e.value)).props(
                    "dense options-dense outlined dark clearable").classes("w-full sm:w-auto sm:min-w-[380px]")
            if spec.mode in ("before_date", "date_range"):
                if spec.mode == "date_range":
                    ui.input("From date (YYYY-MM-DD)", value=spec.date_a or "",
                             on_change=lambda e: set_("date_a", _date(e.value))).props(
                        "dense outlined dark debounce=600").classes("w-full sm:w-48")
                ui.input("Until date (YYYY-MM-DD)", value=spec.date_b or "",
                         on_change=lambda e: set_("date_b", _date(e.value))).props(
                    "dense outlined dark debounce=600").classes("w-full sm:w-48")
            if spec.mode == "era":
                ui.select({k: v for k, v in ERA_LABELS.items()}, value=spec.era, label="Era",
                          on_change=lambda e: set_("era", e.value)).props("dense options-dense outlined dark") \
                    .classes("w-full sm:w-60")
                ui.switch("Only cards first released in the era", value=spec.era_only,
                          on_change=lambda e: set_("era_only", bool(e.value))).props("dense")
            if spec.mode == "only":
                ui.select(opts, value=[x for x in spec.editions if x in opts], multiple=True, with_input=True,
                          label="Editions", on_change=lambda e: set_("editions", list(e.value or []))).props(
                    "dense options-dense outlined dark use-chips").classes("w-full sm:w-auto sm:min-w-[380px] flex-grow")
        with ui.row().classes("w-full items-end gap-3 flex-wrap"):
            ui.select(opts, value=[x for x in spec.exclude_editions if x in opts], multiple=True, with_input=True,
                      label="Exclude editions", on_change=lambda e: set_("exclude_editions", list(e.value or []))) \
                .props("dense options-dense outlined dark use-chips").classes("w-full sm:w-auto sm:min-w-[300px] flex-grow")
            ui.switch("Allow dates inferred from the North American release (≈)", value=spec.allow_inferred,
                      on_change=lambda e: set_("allow_inferred", bool(e.value))).props("dense")
        if not compact:
            ui.label("Cut-offs are inclusive and use the selected region's release date; all products released on "
                     "the same day are included. Cards with unknown release dates are excluded. Card availability is "
                     "not a historical format: card texts, banlists and Master Rules are separate.").classes(
                "text-[11px] oy-text-faint")

    body()


def _date(value: str) -> Optional[str]:
    try:
        return _dt.date.fromisoformat((value or "").strip()).isoformat()
    except ValueError:
        return None


def summary_chip(rule) -> List[str]:
    return [rule.description] + rule.errors
