"""Host sections for the software stack: Web, Database, PHP, Attacks.

A mixin for HostView: compose_* yield the widgets of each section. What they show
comes from zir/views.py (shared with the desktop window).
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Button, DataTable, Static

from ..i18n import _
from ..views import GROUP_LABELS, TABLE_COLUMNS, service_state_text, services_panel, short_rate
from ..views import site_name as _site
from .chart import Chart

__all__ = ["GROUP_LABELS", "STACK_COLUMNS", "STACK_CSS", "DbAccessRequested", "StackSections",
           "service_state_text", "services_panel", "short_rate", "_site"]

STACK_COLUMNS = {  # section -> table -> column labels
    section: {f"#{table}": labels for table, labels in TABLE_COLUMNS[section].items()}
    for section in ("web", "db", "php", "attacks")
}

STACK_CSS = """
HostView .stack { width: 1fr; height: 1fr; }
HostView .stack-head { height: auto; padding: 0 1; }
HostView .stack-note { height: auto; padding: 0 1; color: $text-muted; }
HostView .stack-row { height: auto; }
HostView .stack-tables { height: 1fr; min-height: 8; }
HostView .stack-tables DataTable { width: 1fr; height: 1fr; margin-right: 1; }
HostView .stack-row Chart { margin-right: 1; }
HostView #atk-verdict { height: auto; border: round $panel; padding: 0 1; }
HostView #db-setup { margin: 0 1 1 1; display: none; }
HostView.narrow .stack-tables { layout: vertical; }
"""


class DbAccessRequested(Message):
    """The user wants to enter database credentials for this host."""


class StackSections:
    # -- composition -----------------------------------------------------

    def compose_web(self) -> ComposeResult:
        with VerticalScroll(classes="stack"):
            yield Static(id="web-head", classes="stack-head")
            yield Chart(_("Requests per second"), "rps", fmt=short_rate, id="chart-web-rps")
            yield Static(id="web-status", classes="stack-head")
            with Horizontal(classes="stack-tables"):
                yield DataTable(id="web-ips", zebra_stripes=True, cursor_type="row")
                yield DataTable(id="web-paths", zebra_stripes=True, cursor_type="row")
                yield DataTable(id="web-sites", zebra_stripes=True, cursor_type="row")
            yield Static(id="web-note", classes="stack-note")

    def compose_db(self) -> ComposeResult:
        with VerticalScroll(classes="stack"):
            yield Static(id="db-head", classes="stack-head")
            yield Button(_("Set up database access"), id="db-setup", variant="warning")
            with Horizontal(classes="stack-row"):
                yield Chart(_("Queries per second"), "qps", fmt=short_rate, id="chart-db-qps")
                yield Chart(_("Connections"), "conn", fmt=short_rate, id="chart-db-conn")
            yield Static(id="db-stats", classes="stack-head")
            with Horizontal(classes="stack-tables"):
                yield DataTable(id="db-queries", zebra_stripes=True, cursor_type="row")
            yield Static(id="db-note", classes="stack-note")

    def compose_php(self) -> ComposeResult:
        with VerticalScroll(classes="stack"):
            yield Static(id="php-head", classes="stack-head")
            yield Chart(_("Busy PHP workers"), "php", fmt=short_rate, id="chart-php")
            with Horizontal(classes="stack-tables"):
                yield DataTable(id="php-pools", zebra_stripes=True, cursor_type="row")
            yield Static(id="php-note", classes="stack-note")

    def compose_attacks(self) -> ComposeResult:
        with VerticalScroll(classes="stack"):
            yield Static(id="atk-verdict")
            yield Static(id="atk-stats", classes="stack-head")
            with Horizontal(classes="stack-tables"):
                yield DataTable(id="atk-peers", zebra_stripes=True, cursor_type="row")
                yield DataTable(id="atk-ips", zebra_stripes=True, cursor_type="row")
            yield Static(id="atk-note", classes="stack-note")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "db-setup":
            event.stop()
            self.post_message(DbAccessRequested())

    # -- helpers -------------------------------------------------------------

    def _q(self, selector, expect_type=None):
        """query_one, remembered: render code looks up the same widgets on every poll."""
        widget = self._widgets.get(selector)
        if widget is None:
            widget = self.query_one(selector, expect_type) if expect_type else self.query_one(selector)
            self._widgets[selector] = widget
        return widget
