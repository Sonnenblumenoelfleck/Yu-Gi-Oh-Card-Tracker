"""Settings: the opt-in TCGTracking source (``config.json`` → ``updates.sources.tcgtracking``)."""

from __future__ import annotations

from nicegui import ui


TCGTRACKING_EXPLANATION = (
    "TCGTracking's open API tells which Cardmarket product belongs to which TCGplayer product (CardTrader's links). "
    "OpenYuGi uses it as one piece of evidence to tell versions of a card apart, for example the Super Rare and the "
    "Collector's Rare of the same number; it only counts where Cardmarket's own list agrees. With it, about 90 % of "
    "English and 94 % of German printings get a confirmed product; without it, about 81 % and 88 %. "
    "The operator has not published terms of use yet, so this stays off until you switch it on. When on, the app asks "
    "once a week, only for sets that changed, one request per second (the first time about 12 minutes). "
    "Switching it off stops the requests and the links are rebuilt without it; a file downloaded earlier stays on "
    "disk and is not used. Cardmarket prices, TCGplayer prices and links you confirmed yourself work either way."
)


def tcgtracking_section() -> None:
    """The switch for the opt-in TCGTracking source (``config.json`` → ``updates.sources.tcgtracking``)."""
    from src.services.async_utils import io_bound
    from src.services.sources import UpdateSettings

    ui.separator().classes('q-my-md')
    ui.label('Marketplace identity links (TCGTracking)').classes('text-subtitle1 font-bold')
    ui.label(TCGTRACKING_EXPLANATION).classes('text-sm text-grey-5').props('data-testid="tcgtracking-explanation"')
    current = bool(UpdateSettings().get()["sources"].get("tcgtracking"))

    async def changed(e) -> None:
        try:
            await io_bound(UpdateSettings().update, sources={"tcgtracking": bool(e.value)})
        except ValueError as exc:
            ui.notify(str(exc), type='negative')
            return
        ui.notify('TCGTracking switched on: the first weekly run starts with the next update round.' if e.value else
                  'TCGTracking switched off: no more requests; the links are rebuilt without it.', type='positive')

    ui.switch('Use TCGTracking to link printings to marketplace products (opt-in)', value=current,
              on_change=changed).props('data-testid="tcgtracking-switch"')

