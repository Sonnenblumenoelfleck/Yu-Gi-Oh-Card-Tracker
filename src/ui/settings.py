import asyncio

from nicegui import app, run, ui

from src.core.config import config_manager
from src.services.auth_service import AUTH_REVISION_KEY, auth_service
from src.services.sample_generator import generate_sample_collection
from src.services.data_services import update_manager
from src.services.ygo_api import ygo_service
from src.ui.components.data_sources_panel import data_sources_section
from src.ui.components.deck_advisor_settings import deck_advisor_section
from src.ui.components.duel_engine_panel import duel_engine_section
from src.ui.theme import page_header


def settings_page() -> None:
    """Render application preferences, account security, and data tools."""
    page_header(
        'Configuration',
        'Global preferences, credentials, and local database management.',
    ).classes('q-mb-md')

    with ui.grid(columns=1).classes('w-full gap-4 lg:grid-cols-2'):
        with ui.card().classes('w-full q-pa-lg'):
            ui.label('Application').classes('text-h6')
            ui.label('Display language and page sizes').classes('text-caption text-grey-5 q-mb-md')
            language = ui.select(
                ['en', 'de', 'fr', 'it', 'pt'],
                label='Language',
                value=config_manager.get_language(),
            ).props('outlined').classes('w-full')
            deck_page_size = ui.number(
                'Cards Per Page (Deck Builder)',
                value=config_manager.get_deck_builder_page_size(),
                min=1,
                max=100,
            ).props('outlined').classes('w-full')
            bulk_page_size = ui.number(
                'Cards Per Page (Bulk Add)',
                value=config_manager.get_bulk_add_page_size(),
                min=1,
                max=100,
            ).props('outlined').classes('w-full')

            async def save_application_settings() -> None:
                try:
                    deck_size = int(deck_page_size.value)
                    bulk_size = int(bulk_page_size.value)
                    if not 1 <= deck_size <= 100 or not 1 <= bulk_size <= 100:
                        raise ValueError('Page sizes must be between 1 and 100.')

                    await run.io_bound(
                        config_manager.set_application_settings,
                        language.value,
                        deck_size,
                        bulk_size,
                    )
                    ui.notify('Application settings saved.', type='positive')
                except (TypeError, ValueError) as error:
                    ui.notify(str(error), type='negative')

            ui.button(
                'Save application settings',
                icon='save',
                on_click=save_application_settings,
            ).props('color=secondary').classes('w-full q-mt-md')

        with ui.card().classes('w-full q-pa-lg'):
            ui.label('Account security').classes('text-h6')
            ui.label('Changing either credential requires your current password.').classes(
                'text-caption text-grey-5 q-mb-md'
            )
            account_username = ui.input(
                'Username', value=config_manager.get_auth_username()
            ).props('outlined autocomplete=username maxlength=64').classes('w-full')
            current_password = ui.input(
                'Current password', password=True, password_toggle_button=True
            ).props('outlined autocomplete=current-password').classes('w-full')
            new_password = ui.input(
                'New password', password=True, password_toggle_button=True
            ).props('outlined autocomplete=new-password hint="Leave blank to keep current password"').classes('w-full')
            confirm_password = ui.input(
                'Confirm new password', password=True, password_toggle_button=True
            ).props('outlined autocomplete=new-password').classes('w-full')

            async def save_credentials() -> None:
                try:
                    await run.io_bound(
                        auth_service.update_credentials,
                        current_password.value,
                        account_username.value,
                        new_password.value,
                        confirm_password.value,
                    )
                except ValueError as error:
                    ui.notify(str(error), type='negative')
                    return

                app.storage.user[AUTH_REVISION_KEY] = auth_service.revision()
                current_password.set_value('')
                new_password.set_value('')
                confirm_password.set_value('')
                account_username.set_value(config_manager.get_auth_username())
                ui.notify('Credentials updated. Other sessions have been signed out.', type='positive')

            ui.button('Save credentials', icon='lock', on_click=save_credentials).props(
                'color=secondary'
            ).classes('w-full q-mt-md')

    with ui.card().classes('w-full q-pa-lg q-mt-md'):
        ui.label('Data management').classes('text-h6')
        ui.label('Refresh card metadata and cached imagery. Large downloads can take a while.').classes(
            'text-caption text-grey-5 q-mb-md'
        )

        async def run_action(message, action, success_message):
            notification = ui.notification(message, type='info', spinner=True, timeout=None)
            try:
                result = await action()
                ui.notify(success_message(result), type='positive')
            except Exception as error:  # external service errors are surfaced to the user
                ui.notify(f'Operation failed: {error}', type='negative')
            finally:
                notification.dismiss()

        async def run_progress_action(title, description, action, success_message):
            progress_dialog = ui.dialog().props('persistent')
            with progress_dialog, ui.card().classes('w-96'):
                ui.label(title).classes('text-h6')
                ui.label(description).classes('text-sm text-grey')
                # NiceGUI otherwise renders its raw 0.0–1.0 value in the bar.
                # Keep a single, readable percentage status for the user instead.
                progress_bar = ui.linear_progress(0, show_value=False).classes('w-full q-my-md')
                status_label = ui.label('0%').props('role=status aria-live=polite')

            def update_progress(value):
                progress = max(0.0, min(1.0, float(value)))
                progress_bar.set_value(progress)
                status_label.set_text(f'{int(progress * 100)}%')

            progress_dialog.open()
            # Let NiceGUI flush the newly opened dialog before the action starts.
            # This matters when an action spends time preparing its first request.
            await asyncio.sleep(0)
            try:
                result = await action(update_progress)
                update_progress(1.0)
                ui.notify(success_message(result), type='positive')
            except Exception as error:  # external service errors are surfaced to the user
                ui.notify(f'Operation failed: {error}', type='negative')
            finally:
                progress_dialog.close()

        def _db_message(result):
            report = result.get('report') or {}
            message = f"Database updated. {result.get('cards', 0):,} cards loaded."
            if report:
                message += (
                    f" YAML Yugi: +{report.get('cards_added', 0):,} cards, "
                    f"+{report.get('printings_added', 0):,} localized printings."
                )
            return message

        async def update_db():
            # YGOPRODeck + YAML Yugi supplement + Cardmarket mapping refresh.
            await run_progress_action(
                'Updating Card Database',
                'Fetching card metadata (YGOPRODeck) and localized printings (YAML Yugi)...',
                lambda progress_callback: update_manager.update_card_database(
                    config_manager.get_language(), lambda value, _message: progress_callback(value)
                ),
                _db_message,
            )

        async def update_all_dbs():
            def summary(result):
                message = f"All databases updated ({result.get('cards', 0):,} cards)."
                if result.get('errors'):
                    message += f" Failed: {', '.join(result['errors'])}."
                return message

            await run_progress_action(
                'Updating All Language Databases',
                'Fetching card metadata and localized printings for every supported language...',
                lambda progress_callback: update_manager.update_all_languages(
                    lambda value, _message: progress_callback(value)
                ),
                summary,
            )

        async def download_set_info():
            await run_progress_action(
                'Downloading Set Info & Images',
                'Updating global set statistics and downloading pack art...',
                lambda progress_callback: ygo_service.download_set_statistics_and_images(
                    progress_callback=progress_callback
                ),
                lambda _: 'Set information and images downloaded.',
            )

        async def download_yugipedia_images():
            await run_progress_action(
                'Downloading Set Images (Yugipedia)',
                'Searching for and downloading high-quality set images...',
                lambda progress_callback: ygo_service.download_set_images_from_yugipedia(
                    progress_callback=progress_callback
                ),
                lambda _: 'Yugipedia set images downloaded.',
            )

        async def download_low_resolution_images():
            await run_progress_action(
                'Downloading All Low-Resolution Images',
                'This may take a while...',
                lambda progress_callback: ygo_service.download_all_images(
                    progress_callback=progress_callback,
                    language=config_manager.get_language(),
                ),
                lambda _: 'All low resolution images downloaded.',
            )

        async def download_high_resolution_images():
            await run_progress_action(
                'Downloading All High-Resolution Images',
                'This may take a while and use significant disk space...',
                lambda progress_callback: ygo_service.download_all_images_high_res(
                    progress_callback=progress_callback,
                    language=config_manager.get_language(),
                ),
                lambda _: 'All high resolution images downloaded.',
            )

        async def generate_sample():
            await run_action(
                'Generating sample collection...',
                generate_sample_collection,
                lambda filename: f'Sample collection created: {filename}',
            )

        with ui.grid(columns=1).classes('w-full gap-3 sm:grid-cols-2 lg:grid-cols-3'):
            ui.button('Update card database', icon='cloud_download', on_click=update_db).classes('w-full')
            ui.button('Update all languages', icon='cloud_sync', on_click=update_all_dbs).classes('w-full')
            ui.button('Download set info & images', icon='photo_library', on_click=download_set_info).classes('w-full')
            ui.button('Download Yugipedia set images', icon='image', on_click=download_yugipedia_images).classes('w-full')
            ui.button('Download low-res card images', icon='download', on_click=download_low_resolution_images).classes('w-full')
            ui.button('Download high-res card images', icon='high_quality', on_click=download_high_resolution_images).classes('w-full')
            ui.button('Generate sample collection', icon='playlist_add', on_click=generate_sample).props(
                'color=positive'
            ).classes('w-full')

    data_sources_section()
    duel_engine_section()
    deck_advisor_section()
