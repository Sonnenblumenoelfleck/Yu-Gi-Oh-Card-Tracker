"""Settings → Duel Engine: installation status, versions, coverage, updates and rollback."""
from __future__ import annotations

from typing import Any, Dict

from nicegui import ui
from src.ui.components.page_timer import page_timer

from src.core.config import config_manager
from src.services.duel import resources_client
from src.services.duel.manager import duel_manager


def _short(c: Dict[str, Any]) -> str:
    commit = (c or {}).get("commit") or ""
    date = ((c or {}).get("date") or "")[:10]
    return f"{commit[:10]} ({date})" if commit else "–"


def duel_engine_section() -> None:
    with ui.card().classes("w-full q-pa-lg q-mt-md"):
        ui.label("Duel Engine").classes("text-h6")
        ui.label("Automated duels use the Project Ignis engine (ygopro-core), CardScripts and card database in an "
                 "isolated duel service. Running duels keep the resource version they started with; updates are "
                 "validated with a test duel before they are activated, and the previous version is kept for "
                 "rollback.").classes("text-caption text-grey-5 q-mb-md")

        @ui.refreshable
        def body() -> None:
            st = resources_client.status()
            if not st["installed"]:
                ui.label("Not installed.").classes("text-amber-300")
            checks = st.get("checks") or {}
            cov = st.get("coverage") or {}
            rows = [
                ("Installation", "installed" if st["installed"] else "not installed"),
                ("Bundle", st.get("bundle_id") or "–"),
                ("Protocol", st.get("protocol") or "–"),
                ("Engine (ygopro-core)", _short(st.get("engine"))),
                ("Engine API", checks.get("engine_api") or "–"),
                ("CardScripts", _short(st.get("scripts"))),
                ("Duel database (BabelCDB)", _short(st.get("database"))),
                ("Database files", ", ".join((st.get("database") or {}).get("files") or []) or "–"),
                ("Cards in duel database", str(cov.get("cards", "–"))),
                ("Playable cards (script available)", str(cov.get("playable", "–"))),
                ("Missing scripts", str(cov.get("missing_scripts", "–"))),
                ("Compatibility check", ("passed" if st.get("compatible") else "FAILED") if st["installed"] else "–"),
                ("Last successful update", st.get("last_update") or "–"),
                ("Previous versions (rollback)", str(len(st.get("previous") or []))),
                ("Active duels", str(duel_manager.active_count())),
            ]
            with ui.grid(columns=2).classes("w-full gap-x-6 gap-y-1 text-sm"):
                for k, v in rows:
                    ui.label(k).classes("text-grey-5")
                    ui.label(v).classes("break-all")
            err = st.get("last_error")
            if err:
                ui.label(f"Last error ({err.get('at')}): {err.get('message')}").classes("text-negative text-sm q-mt-sm")
            for w in checks.get("script_errors") or []:
                ui.label(f"Warning: {w}").classes("text-amber-300 text-xs")
            if st.get("running"):
                ui.label(f"Running: {st['running']} …").classes("text-sm q-mt-sm")
                ui.code("\n".join(st.get("output") or [])).classes("w-full text-xs")

        body()

        async def run(action):
            ui.notify(f"Duel engine: {action} started (this can take a few minutes)")
            res = await {"install": lambda: resources_client.install(False),
                         "update": lambda: resources_client.install(True),
                         "verify": resources_client.verify,
                         "rollback": resources_client.rollback}[action]()
            ui.notify(f"Duel engine {action}: {'done' if res.get('ok') else 'failed – ' + str(res.get('error') or '')}",
                      type="positive" if res.get("ok") else "negative", multi_line=True)
            body.refresh()

        with ui.row().classes("gap-2 q-mt-md flex-wrap"):
            ui.button("Install pinned versions", icon="download", on_click=lambda: run("install")).props("no-caps")
            ui.button("Update to latest (validated)", icon="update", on_click=lambda: run("update")).props(
                "no-caps outline")
            ui.button("Verify", icon="fact_check", on_click=lambda: run("verify")).props("no-caps outline")
            ui.button("Roll back", icon="undo", on_click=lambda: run("rollback")).props("no-caps outline")
            ui.button("Refresh", icon="refresh", on_click=body.refresh).props("no-caps flat")
        days = int(config_manager.get_value("duel_auto_update_days", 0) or 0)
        ui.select({0: "Off (manual updates only)", 7: "Weekly", 30: "Monthly"}, value=days,
                  label="Automatic duel resource updates",
                  on_change=lambda e: config_manager.set_values({"duel_auto_update_days": int(e.value or 0)})
                  ).classes("min-w-[280px] q-mt-sm")
        ui.label("Manual install from a shell: python -m duel_service.resources install (needs git, meson, ninja, "
                 "g++). Source code & licences: /duel/licenses").classes("text-caption text-grey-5 q-mt-sm")
        page_timer(3.0, lambda: body.refresh() if resources_client.status().get("running") else None)
