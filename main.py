import sys

if __name__ == "__main__" and sys.argv[1:2] == ["--read-pdf"]:
    # The packaged app starts itself to read a PDF (src/services/import_drafts/pdf.py). Before every other import.
    from src.services.import_drafts import pdf_child

    pdf_child.run(sys.argv[2:])
    sys.exit()

import os
import multiprocessing
from src.core import startup_timing  # first: the start is timed from here
from src.services import memory_budget
memory_budget.configure_allocator()  # before any thread: fewer glibc heaps that keep freed memory
from nicegui import ui, app
from fastapi import Request
from fastapi.responses import JSONResponse

# Ensure src is in the python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from src.core.logging_setup import setup_logging
setup_logging()

from src.ui.layout import create_layout
from src.ui.dashboard import dashboard_page
from src.ui.collection import collection_page
from src.ui.deck_builder import deck_builder_page
from src.ui.playtest import playtest_page
from src.ui.duel_page import duel_page, mode_tabs
from src.ui.advisor_routes import register_advisor_tasks
from src.ui.duel_routes import register_duel_routes
from src.ui.import_tools import import_tools_page
from src.ui.browse_sets import browse_sets_page
from src.ui.bulk_add import bulk_add_page
from src.ui.scan import scan_page
from src.ui.db_editor import db_editor_page
from src.ui.storage import storage_page
from src.ui.auth import complete_login_callback, login_page
from src.ui.settings import settings_page
from src.ui.history import history_page
from src.ui.purchases import purchases_page
from src.core.audit import audit
from src.core.persistence import CollectionBusyError
from src.ui.theme import install_global_styles
from src.api.routes import router as api_router
from src.api.auth_routes import router as api_auth_router
from src.api.backup_routes import router as api_backup_router
from src.api.docs import build_docs_router
from src.services.auth_middleware import AuthenticationMiddleware
from src.services.auth_service import get_storage_secret
from src.services import data_services

# Multi-source card data: every card database update (UI, scheduler, first
# start) supplements YGOPRODeck with YAML Yugi localized printings.
data_services.install()



@app.exception_handler(CollectionBusyError)
async def _collection_busy(_request, exc: CollectionBusyError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=503, headers={"Retry-After": "2"})


app.include_router(api_router)
app.include_router(api_auth_router)
app.include_router(api_backup_router)
app.include_router(build_docs_router([api_router, api_auth_router, api_backup_router]))
# Write any history entries that were spooled because a previous write failed.
app.on_startup(startup_timing.timed("audit recovery", audit.recover))
# Finish changes of several files that a crash interrupted, before any page or request sees them.
def _recover_operations() -> None:
    from src.services.updates import catalog_updates  # the catalog repair finishes its own part of an operation

    catalog_updates.repair.operations.recover()


app.on_startup(startup_timing.timed("unfinished operations", _recover_operations))


def _migrate_scanner_timestamps() -> None:
    import threading
    from src.core.persistence import persistence
    from src.services.scan_timestamp_migration import migrate_all

    threading.Thread(target=migrate_all, args=(persistence,), name="scan-timestamp-migration", daemon=True).start()


# #573: move scanner timestamps out of purchase_date once (idempotent, audited, off the event loop).
app.on_startup(startup_timing.timed("scanner timestamps", _migrate_scanner_timestamps))


def _migrate_manual_mappings() -> None:
    import logging
    import threading

    logger = logging.getLogger("openyugi.migration")

    def run() -> None:
        try:
            from src.services.data_services import migrate_manual_mappings

            counts = migrate_manual_mappings()
            if counts.get("carried"):
                logger.info("Manual Cardmarket mappings carried over to stated links: %s", counts)
        except Exception:
            logger.exception("Carrying over manual Cardmarket mappings failed; the old file is unchanged")

    threading.Thread(target=run, name="manual-mapping-migration", daemon=True).start()


# Phase 5: manual Cardmarket mappings of the older pricing become stated links of the price book (idempotent).
app.on_startup(startup_timing.timed("manual mappings", _migrate_manual_mappings))
# Keep retrying them in the background (every 60 s while any are waiting).
app.on_startup(startup_timing.timed("audit retry worker", audit.start_retry_worker))
# One-time: move catalog edits made before the overlay existed into it (retries while offline).
from src.services.ygo_api import ygo_service as _ygo_service
app.on_startup(startup_timing.timed("overlay migration check", _ygo_service.start_overlay_migration))
from src.services.updates import update_scheduler
app.on_startup(startup_timing.timed("update scheduler", update_scheduler.start))
# Save edits still waiting for their delayed save, then stop the updates; the history worker stops last.
from src.services.app_shutdown import save_then_stop
from src.services.collection_autosave import flush_all as _flush_collection_edits
app.on_shutdown(lambda: save_then_stop(_flush_collection_edits, update_scheduler.stop))
app.on_shutdown(lambda: audit.stop_retry_worker())  # NiceGUI would pass the app as its timeout
register_duel_routes()
register_advisor_tasks()
app.add_middleware(AuthenticationMiddleware)
install_global_styles()

@ui.page('/login')
def login(request: Request):
    login_page(request.query_params.get('next'))


@ui.page('/login/callback')
async def login_callback(request: Request):
    destination = await complete_login_callback(
        request.query_params.get('token'), request.query_params.get('next')
    )
    ui.navigate.to(destination or '/login')

@ui.page('/')
def home():
    create_layout(dashboard_page)

@ui.page('/collection')
def collection():
    create_layout(collection_page)

@ui.page('/storage')
def storage(request: Request):
    create_layout(
        lambda: storage_page(
            initial_location=request.query_params.get('location'),
            initial_position=request.query_params.get('position'),
            initial_collection=request.query_params.get('collection'),
        )
    )

@ui.page('/sets')
def sets():
    create_layout(browse_sets_page)

@ui.page('/decks')
def decks(request: Request):
    create_layout(
        lambda: deck_builder_page(
            initial_deck=request.query_params.get('deck'),
            initial_group=request.query_params.get('group') or request.query_params.get('folder'),
            initial_view=request.query_params.get('view'),
        )
    )

@ui.page('/playtest')
def playtest(request: Request):
    mode = request.query_params.get('mode', 'manual')
    if mode != 'manual':
        # Engine-enforced modes (automated, solo practice, AI, multiplayer, history)
        q = request.query_params
        create_layout(lambda: duel_page(mode, q.get('p1'), q.get('p1_group'), q.get('p2'), q.get('p2_group'),
                                        q.get('format'), q.get('seed')))
        return
    create_layout(
        lambda: (
            mode_tabs('manual'),
            playtest_page(
                initial_p1=request.query_params.get('p1'),
                initial_p1_group=request.query_params.get('p1_group'),
                initial_p2=request.query_params.get('p2'),
                initial_p2_group=request.query_params.get('p2_group'),
            ),
        )
    )

@ui.page('/bulk_add')
def bulk_add():
    create_layout(bulk_add_page)

@ui.page('/import')
def import_tools():
    create_layout(import_tools_page)

@ui.page('/scan')
def scan():
    create_layout(scan_page)

@ui.page('/db_editor')
def db_editor():
    create_layout(db_editor_page)

@ui.page('/settings')
def settings():
    create_layout(settings_page)

@ui.page('/purchases')
def purchases(request: Request):
    order_id = request.query_params.get('order')
    create_layout(lambda: purchases_page(order_id))

@ui.page('/prices/review')
def prices_review():
    from src.ui.price_review import price_review_page
    create_layout(price_review_page)

@ui.page('/history')
def history(request: Request):
    create_layout(lambda: history_page(dict(request.query_params)))

# Serve images
os.makedirs('data/images', exist_ok=True)
os.makedirs('data/img', exist_ok=True)
os.makedirs('data/collections/storage', exist_ok=True)
os.makedirs('data/flags', exist_ok=True)
app.add_static_files('/images', 'data/images')
app.add_static_files('/data/img', 'data/img') # Serve data/img for Art Match if used
app.add_static_files('/sets', 'data/sets')
app.add_static_files('/storage', 'data/collections/storage')
app.add_static_files('/flags', 'data/flags')
if os.environ.get('OPENYUGI_ENABLE_DEBUG_STATIC', '').lower() in {'1', 'true', 'yes'}:
    app.add_static_files('/debug', 'debug')

async def start_data_services():
    import threading
    # The older pricing's files are loaded in the background: the port must not wait for them (they grow with
    # the catalog; values come from the price book, and a quote loads them itself if it comes first).
    threading.Thread(target=data_services.warm_up, name="pricing-warm-up", daemon=True).start()
    data_services.install(start_scheduler=True)


app.on_startup(startup_timing.timed("data services", start_data_services))


@app.on_shutdown
async def stop_data_services():
    await data_services.update_manager.stop_scheduler()


# Handle Chrome DevTools probe to prevent 404 warnings
@app.get('/.well-known/appspecific/com.chrome.devtools.json')
def chrome_devtools_probe():
    return JSONResponse(content={})

# Registered last: says when the port opens (handlers run in the order they were registered).
app.on_startup(startup_timing.finished)

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # Disable reload to prevent restart loops when writing to data/ directory (images, db)
    ui.run(
        title='OpenYuGi',
        favicon='🃏',
        reload=False,
        # Optional deployment overrides (defaults match upstream: 0.0.0.0:8080, open browser).
        host=os.environ.get('OPENYUGI_HOST', '0.0.0.0'),
        port=int(os.environ.get('OPENYUGI_PORT', '8080')),
        show=os.environ.get('OPENYUGI_SHOW_BROWSER', 'true').lower() not in {'0', 'false', 'no'},
        storage_secret=get_storage_secret(),
        # Open event streams (/api/v1/openings/events) never end by themselves; don't wait for them.
        timeout_graceful_shutdown=3,
        session_middleware_kwargs={
            'same_site': 'lax',
            'https_only': os.environ.get('OPENYUGI_SECURE_COOKIES', '').lower() in {'1', 'true', 'yes'},
        },
    )
