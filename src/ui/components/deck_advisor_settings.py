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
            ui.button("Refresh status", icon="refresh", on_click=status.refresh).props("flat no-caps color=secondary")


def index_sync_section() -> None:
    """Settings → Deck Advisor / Generator data synchronisation."""
    from src.services.advisor.runtime import index_sync
    from src.services.advisor.sync import INTERVALS, SYNC_DEFAULTS
    from src.services.history.service import edition_service

    def g(key):
        v = config_manager.get_value(key, SYNC_DEFAULTS[key])
        return SYNC_DEFAULTS[key] if v is None else v

    with ui.card().classes("w-full q-pa-lg q-mt-md oy-settings-sync"):
        ui.label("Deck Advisor & Generator data").classes("text-h6")
        ui.label("Collections, the card relationship index and the historical edition index are kept current "
                 "automatically. Adding or removing cards only refreshes ownership data; the card relationship "
                 "index is rebuilt only when card data or duel resources change.").classes(
            "text-caption text-grey-5 q-mb-md")
        with ui.row().classes("items-center gap-6 flex-wrap"):
            ui.switch("Check for updates when opening the Advisor or Generator", value=bool(g("advisor_sync_on_open")),
                      on_change=lambda e: _set("advisor_sync_on_open", bool(e.value)))
            ui.switch("Update automatically after collection changes", value=bool(g("advisor_sync_on_change")),
                      on_change=lambda e: _set("advisor_sync_on_change", bool(e.value)))
            ui.switch("Periodic background checks", value=bool(g("advisor_sync_periodic")),
                      on_change=lambda e: _set("advisor_sync_periodic", bool(e.value)))
            ui.select({i: f"every {i} min" for i in INTERVALS}, value=int(g("advisor_sync_interval")),
                      label="Background check interval",
                      on_change=lambda e: _set("advisor_sync_interval", int(e.value))).classes("w-48")
            ui.switch("Incremental updates", value=bool(g("advisor_sync_incremental")),
                      on_change=lambda e: _set("advisor_sync_incremental", bool(e.value)))

        @ui.refreshable
        def status() -> None:
            st = index_sync.status()
            ed = edition_service.status()
            rows = [
                ("Collection revision", st["collection_revision"]),
                ("Collections indexed", ", ".join(f"{v['name']} ({v['copies']} copies)"
                                                  for v in st["collections"].values()) or "none found"),
                ("Last background / open check", (st.get("last_check") or "–").replace("T", " ")
                 + (f" ({st['last_check_ms']} ms)" if st.get("last_check_ms") is not None else "")),
                ("Last successful update", (st.get("last_update") or "–").replace("T", " ")),
                ("Last collection refresh", (st.get("last_collection_refresh") or "–").replace("T", " ")
                 + (f" ({st['last_collection_ms']} ms)" if st.get("last_collection_ms") is not None else "")),
                ("Card relationship index", f"built {(st['global_index'].get('built') or '–').replace('T', ' ')}"
                 + (" · update pending" if st["global_index"].get("stale") else "")
                 + (" · building…" if st["global_index"].get("building") else "")),
                ("Historical edition index", ("present" if ed["present"] else "not built")
                 + (f" · {ed['meta'].get('built', '').replace('T', ' ')}" if ed.get("meta") else "")
                 + (" · building…" if ed["building"] else "")),
                ("Pending changes", ", ".join(f"{k} since {v}" for k, v in st["pending"].items()) or "none"),
                ("Errors", st.get("last_error") or ed.get("last_error") or "none"),
            ]
            if ed.get("stats"):
                eu = ed["stats"]["eu"]["cards"]
                rows.insert(7, ("Release dates (European TCG)", f"{eu['verified']} verified · {eu['inferred']} inferred "
                                                                 f"· {eu['unknown']} unknown · "
                                                                 f"{ed['stats']['editions']} editions"))
            with ui.grid(columns=2).classes("gap-x-6 gap-y-1 q-mt-md oy-sync-status"):
                for k, v in rows:
                    ui.label(k).classes("text-grey-5")
                    ui.label(str(v))

        status()

        async def _load_current() -> None:
            # stat check (milliseconds); shows current data even when background checks are off
            await asyncio.to_thread(index_sync.ensure_collections_current)
            await asyncio.to_thread(edition_service.index)      # release-date coverage (loaded once, ~0.3 s)
            status.refresh()

        ui.timer(0.1, _load_current, once=True)

        async def refresh_collections() -> None:
            res = await asyncio.to_thread(index_sync.refresh_collections)
            ui.notify(f"Collection availability refreshed ({res.get('ms')} ms, revision {res.get('revision')}).")
            status.refresh()

        async def check_all() -> None:
            ui.notify("Checking all indexes…")
            res = await index_sync.check_all("manual")
            ui.notify(f"Checked in {res['ms']} ms.")
            status.refresh()

        async def rebuild_all() -> None:
            ui.notify("Rebuilding all indexes in the background…")
            await asyncio.to_thread(index_sync.refresh_collections, True)
            await advisor_service.ensure_index(force=True)
            await edition_service.ensure(force=True)
            ui.notify("All indexes rebuilt.", type="positive")
            status.refresh()

        with ui.row().classes("gap-2 q-mt-sm"):
            ui.button("Refresh collection availability", icon="sync", on_click=refresh_collections).props("no-caps")
            ui.button("Check all indexes", icon="fact_check", on_click=check_all).props("no-caps outline color=secondary")
            ui.button("Rebuild all indexes", icon="build", on_click=rebuild_all).props("no-caps flat color=red-4")
            ui.button("Refresh status", icon="refresh", on_click=status.refresh).props("flat no-caps color=secondary")


def deck_generator_settings_section() -> None:
    from src.services.generator.optimizer import GOALS
    from src.services.generator.service import GEN_DEFAULTS
    from src.services.history.editions import REGION_LABELS

    def g(key):
        v = config_manager.get_value(key, GEN_DEFAULTS[key])
        return GEN_DEFAULTS[key] if v is None else v

    with ui.card().classes("w-full q-pa-lg q-mt-md oy-settings-generator"):
        ui.label("Deck Generator").classes("text-h6")
        ui.label("Defaults for automatic deck generation from your collection. Generation runs in a separate "
                 "worker process with a memory limit and can be cancelled.").classes("text-caption text-grey-5 q-mb-md")
        with ui.row().classes("items-end gap-4 flex-wrap"):
            try:
                from src.core.persistence import persistence
                cols = {c: c.rsplit(".", 1)[0] for c in persistence.list_collections()}
            except Exception:
                cols = {}
            ui.select(cols, value=[c for c in g("generator_collections") if c in cols], multiple=True,
                      label="Default collections (empty = all)",
                      on_change=lambda e: _set("generator_collections", list(e.value or []))).classes("min-w-[240px]")
            ui.select(REGION_LABELS, value=g("generator_region"), label="Default region",
                      on_change=lambda e: _set("generator_region", e.value)).classes("w-56")
            ui.select({"logical": "Original card availability", "strict": "Strict historical printings"},
                      value=g("generator_eligibility"), label="Historical eligibility",
                      on_change=lambda e: _set("generator_eligibility", e.value)).classes("w-64")
            ui.number("Default Main Deck size", value=g("generator_main_size"), min=40, max=60,
                      on_change=lambda e: _set("generator_main_size", int(e.value or 40))).classes("w-44")
            ui.select({k: v["label"] for k, v in GOALS.items()}, value=g("generator_goal"), label="Default goal",
                      on_change=lambda e: _set("generator_goal", e.value)).classes("w-60")
            from src.services.generator.budgets import labels as _budget_labels
            _bl = _budget_labels()
            ui.select({k: v.split(" (")[0] for k, v in _bl.items() if k != "custom"},
                      value=g("generator_effort") if g("generator_effort") in _bl else "advanced",
                      label="Optimisation effort", on_change=lambda e: _set("generator_effort", e.value)).classes("w-40")
            ui.number("Maximum generation time (s)", value=g("generator_time_budget"), min=5, max=600,
                      on_change=lambda e: _set("generator_time_budget", int(e.value or 30))).classes("w-56")
            ui.number("Maximum simultaneous workers", value=g("generator_max_workers"), min=1, max=4,
                      on_change=lambda e: _set("generator_max_workers", int(e.value or 1))).classes("w-56")
            ui.number("Worker memory limit (MB)", value=g("generator_memory_mb"), min=512, max=3072, step=128,
                      on_change=lambda e: _set("generator_memory_mb", int(e.value or 1536))).classes("w-52")
            ui.switch("Engine-assisted validation (opening hands)", value=bool(g("generator_engine_validation")),
                      on_change=lambda e: _set("generator_engine_validation", bool(e.value)))
