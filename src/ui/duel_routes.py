"""Routes for engine duels: guest join page, guest-scoped card images, licence/source page."""
from __future__ import annotations

import atexit
import os
import re

from fastapi import Request
from fastapi.responses import FileResponse, Response
from nicegui import app, ui

from src.services.duel.engine_client import DuelWorker
from src.services.duel.manager import duel_manager

GUEST_PUBLIC_PREFIXES = ("/duel/join/", "/duel/img/", "/duel/licenses")


def register_duel_routes() -> None:
    @ui.page("/duel/join/{code}")
    def duel_join(code: str, request: Request):
        from src.ui.duel_page import guest_page
        guest_page(code.upper(), request.query_params.get("t"))

    @ui.page("/duel/licenses")
    def duel_licenses():
        from src.ui.duel_page import licenses_page
        licenses_page()

    @app.get("/duel/img/{code}/{token}/{card_id}.jpg")
    def duel_image(code: str, token: str, card_id: str):
        room = duel_manager.room(code)
        if room is None or room.role_for_token(token) is None or not re.fullmatch(r"\d{1,10}", card_id):
            return Response(status_code=404)
        path = os.path.join("data", "images", f"{int(card_id)}.jpg")
        if not os.path.isfile(path):
            return Response(status_code=404)
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.on_startup
    async def _duel_resource_updates():
        if os.environ.get("OPENYUGI_DISABLE_SCHEDULER"):
            return
        import asyncio

        from src.core.config import config_manager
        from src.services.duel import resources_client
        asyncio.get_running_loop().create_task(resources_client.auto_update_loop(
            lambda: config_manager.get_value("duel_auto_update_days", 0)))

    @app.on_shutdown
    async def _stop_duels():
        await duel_manager.shutdown()

    atexit.register(DuelWorker.kill_all_sync)
