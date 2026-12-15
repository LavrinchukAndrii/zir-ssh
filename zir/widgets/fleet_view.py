"""The `Fleet` tab: every host in one table, Enter jumps to the host tab."""

from __future__ import annotations

import time

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import DataTable, Static

from .. import views
from ..i18n import _
from ..store import HostStore
from ..views import FLEET_COLUMNS as COLUMNS
from .tables import cell_key

__all__ = ["COLUMNS", "FleetView"]


class FleetView(Vertical):
    DEFAULT_CSS = """
    FleetView {
        width: 1fr;
        height: 1fr;
    }
    FleetView > DataTable {
        width: 1fr;
        height: 1fr;
    }
    FleetView > #fleet-summary {
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text-muted;
    }
    """

    class OpenHost(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    def __init__(self, store: HostStore, interval_of, **kwargs) -> None:
        super().__init__(**kwargs)
        self.store = store
        self.interval_of = interval_of
        self._signatures: dict[str, tuple] = {}  # per host: what its row was last built from
        self._shown: dict[str, list[Text]] = {}  # per host: the cells on screen

    def compose(self) -> ComposeResult:
        yield DataTable(id="fleet-table", cursor_type="row", zebra_stripes=True)
        yield Static("", id="fleet-summary")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        for key, label in COLUMNS:
            table.add_column(_(label) if label else "", key=key)
        for state in self.store:
            self.add_host(state)

    def add_host(self, state) -> None:
        cells = self._cells(state, time.time())
        self.query_one(DataTable).add_row(*cells, key=state.spec.name)
        self._shown[state.spec.name] = cells
        self._signatures.pop(state.spec.name, None)

    def remove_host(self, name: str) -> None:
        table = self.query_one(DataTable)
        if name in table.rows:
            table.remove_row(name)
        self._shown.pop(name, None)
        self._signatures.pop(name, None)
        self._render_summary()

    def focus_table(self) -> None:
        self.query_one(DataTable).focus()

    def selected_host(self) -> str | None:
        table = self.query_one(DataTable)
        if not table.row_count:
            return None
        key = table.coordinate_to_cell_key((table.cursor_row, 0)).row_key
        return str(key.value) if key.value is not None else None

    def _cells(self, state, now: float) -> list[Text]:
        return views.fleet_cells(state, now, self.interval_of(state.spec.name))

    def refresh_data(self, force: bool = False) -> None:
        if not self.is_mounted or not self.query(DataTable):
            return
        now = time.time()
        table = self.query_one(DataTable)
        changed = False
        for state in self.store:
            name = state.spec.name
            signature = (state.version, state.paused, state.disabled, state.title,
                         state.is_stale(now, self.interval_of(name)))
            if signature == self._signatures.get(name) and not force:
                continue
            self._signatures[name] = signature
            changed = True
            # Only the cells whose value changed: every update makes the table redraw
            # and may re-measure the whole column.
            old = self._shown.get(name)
            cells = self._cells(state, now)
            for index, ((key, _label), value) in enumerate(zip(COLUMNS, cells)):
                if old is None or cell_key(old[index]) != cell_key(value):
                    table.update_cell(name, key, value, update_width=True)
            self._shown[name] = cells
        if changed or force:
            self._render_summary()

    def _render_summary(self) -> None:
        self.query_one("#fleet-summary", Static).update(views.fleet_summary(self.store, _("Enter → open host tab")))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        key = getattr(event.row_key, "value", None)
        if key:
            self.post_message(self.OpenHost(str(key)))
