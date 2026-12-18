"""Settings → Deck Advisor: enablement, defaults, scoring weights, index status and rebuild."""
from __future__ import annotations

import asyncio
from typing import Any, Dict

from nicegui import ui

from src.core.config import config_manager
from src.services.advisor.recommender import CRITERIA, CRITERIA_LABELS, DEFAULT_WEIGHTS, MODES
from src.services.advisor.service import CONFIG_DEFAULTS, OWNERSHIP_CHOICES, advisor_service


def _get(key: str) -> Any:
    val = config_manager.get_value(key, CONFIG_DEFAULTS.get(key))
    return CONFIG_DEFAULTS.get(key) if val is None and CONFIG_DEFAULTS.get(key) is not None else val


def _set(key: str, value: Any) -> None:
    config_manager.set_values({key: value})


def deck_advisor_section() -> None:
    with ui.card().classes("w-full q-pa-lg q-mt-md oy-settings-advisor"):
        ui.label("Deck Advisor").classes("text-h6")
        ui.label("Local card-relationship analysis for the Deck Builder. Recommendations are heuristic and "
                 "explainable; no external service, account or GPU is used. Ownership and prices only filter or "
                 "re-rank when you enable that explicitly.").classes("text-caption text-grey-5 q-mb-md")
        with ui.row().classes("items-center gap-6 flex-wrap"):
            ui.switch("Enable Deck Advisor", value=bool(_get("advisor_enabled")),
                      on_change=lambda e: _set("advisor_enabled", bool(e.value)))
            ui.switch("Refresh recommendations automatically while editing", value=bool(_get("advisor_auto_refresh")),
                      on_change=lambda e: _set("advisor_auto_refresh", bool(e.value)))
            ui.switch("Rebuild index automatically when card data changes", value=bool(_get("advisor_auto_index")),
                      on_change=lambda e: _set("advisor_auto_index", bool(e.value)))
            ui.switch("Use co-occurrence in my saved decks", value=bool(_get("advisor_cooccurrence")),
                      on_change=lambda e: _set("advisor_cooccurrence", bool(e.value)))
            ui.switch("Engine-assisted analysis (experimental)", value=bool(_get("advisor_simulation")),
                      on_change=lambda e: _set("advisor_simulation", bool(e.value))).tooltip(
                "Measures legal plays from opening hands with the installed duel engine.")
        with ui.row().classes("items-end gap-4 flex-wrap q-mt-sm"):
            ui.select({k: v["label"] for k, v in MODES.items()}, value=_get("advisor_mode"), label="Default mode",
                      on_change=lambda e: _set("advisor_mode", e.value)).classes("w-64")
            ui.select(OWNERSHIP_CHOICES, value=_get("advisor_ownership"), label="Default ownership filter",
                      on_change=lambda e: _set("advisor_ownership", e.value)).classes("w-64")
            ui.number("Default max price per card (€)", value=_get("advisor_max_price"), min=0, step=0.5,
                      on_change=lambda e: _set("advisor_max_price", e.value if e.value not in ("", None) else None)
                      ).props("clearable").classes("w-56")
            ui.number("Default budget (€)", value=_get("advisor_budget"), min=0, step=1,
                      on_change=lambda e: _set("advisor_budget", e.value if e.value not in ("", None) else None)
                      ).props("clearable").classes("w-48")
            ui.number("Suggestions shown", value=_get("advisor_limit"), min=5, max=100, step=5,
                      on_change=lambda e: _set("advisor_limit", int(e.value or 30))).classes("w-40")
        with ui.expansion("Default scoring weights", icon="tune").classes("w-full q-mt-sm"):
            ui.label("Multipliers on the built-in weights (priority order of the criteria is preserved by the "
                     "defaults).").classes("text-caption text-grey-5")
            weights: Dict[str, float] = dict(_get("advisor_weights") or {})

            def setw(c: str, v: float) -> None:
                weights[c] = float(v)
                _set("advisor_weights", dict(weights))

            with ui.grid(columns="repeat(auto-fill, minmax(260px, 1fr))").classes("w-full gap-x-6"):
                for c in CRITERIA:
                    with ui.column().classes("gap-0"):
                        ui.label(f"{CRITERIA_LABELS[c]} (base {DEFAULT_WEIGHTS[c]:.2f})").classes("text-xs")
                        ui.slider(min=0, max=2, step=0.1, value=float(weights.get(c, 1.0)),
                                  on_change=lambda e, c=c: setw(c, e.value)).props("label-always")

        @ui.refreshable
        def status() -> None:
            st = advisor_service.status()
            rows = [
                ("Index", "building…" if st["building"] else ("present" if st["present"] else "not built")
                 + (" (update pending)" if st["stale"] else "")),
                ("Cards indexed", st.get("cards") or "–"),
                ("Built", (st.get("built") or "–").replace("T", " ")),
                ("Build duration", f"{st['seconds']} s" if st.get("seconds") else "–"),
                ("Index size", f"{round((st.get('bytes') or 0) / 1024)} KB" if st.get("bytes") else "–"),
                ("Engine metadata", st.get("facts_bundle") or "not used (duel engine not installed)"),
                ("Last check", (st.get("checked") or "–").replace("T", " ")),
            ]
            if st.get("last_error"):
                rows.append(("Last error", st["last_error"]))
            with ui.grid(columns=2).classes("gap-x-6 gap-y-1 q-mt-md oy-advisor-status"):
                for k, v in rows:
                    ui.label(k).classes("text-grey-5")
                    ui.label(str(v))

        status()

        async def rebuild() -> None:
            ui.notify("Rebuilding the Deck Advisor index in the background…")
            task = asyncio.create_task(advisor_service.ensure_index(force=True))
            status.refresh()
            res = await task
            status.refresh()
            ui.notify("Deck Advisor index rebuilt." if res.get("ok") else f"Rebuild failed: {res.get('error')}",
                      type="positive" if res.get("ok") else "negative")

        with ui.row().classes("gap-2 q-mt-sm"):
            ui.button("Rebuild index", icon="build", on_click=rebuild).props("no-caps")
            ui.button("Refresh status", icon="refresh", on_click=status.refresh).props("flat no-caps")
