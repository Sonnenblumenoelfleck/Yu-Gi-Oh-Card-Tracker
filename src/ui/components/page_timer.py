"""A ``ui.timer`` for pages that may be closed before the timer first runs.

NiceGUI's timer waits for the page's connection and then enters its parent element. If the page was left in the
meantime (fast navigation, or a tab switch while the page was still loading), the parent is gone and NiceGUI logs
"The parent slot of the element has been deleted" as an error. This timer simply ends then: a deleted timer would
stop at once anyway.
"""

from contextlib import AbstractContextManager, nullcontext

from nicegui import ui


class page_timer(ui.timer):  # noqa: N801 - used like ui.timer
    def _get_context(self) -> AbstractContextManager:
        if self.is_deleted:
            return nullcontext()
        try:
            return super()._get_context()
        except RuntimeError:  # the parent slot was deleted with the page
            return nullcontext()
