"""One host tab: Overview, Web, Database, PHP, Attacks, Processes, Disks, Network, Services, Logs,
Terminal, Files, Snippets.

Everything is sized in fr/% so the view fills the terminal and follows resizes;
bars and truncation are computed from the current width.
"""

from __future__ import annotations

import asyncio

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, Vertical
from textual.css.query import NoMatches
from textual.message import Message
from textual.widgets import (
    ContentSwitcher,
    DataTable,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)

from .. import views
from ..i18n import _
from ..store import HostState
from ..views import SECTIONS, TOOL_SECTIONS, ChartView, LogLines, ServicesView, pct_style, short_rate
from .chart import Chart
from ..filesystems import LocalFS
from .files_section import FilesSection
from .snippets_section import SnippetsSection
from .stack_sections import STACK_COLUMNS, STACK_CSS, StackSections, services_panel
from .tables import fill
from .terminal_section import TerminalSection

__all__ = ["HostView", "SECTIONS", "TOOL_SECTIONS", "TABLE_COLUMNS"]

NARROW = 100
TABLE_COLUMNS = {  # section -> table -> column labels
    section: {f"#{table}": labels for table, labels in views.TABLE_COLUMNS[section].items()}
    for section in ("procs", "disks", "network", "services")
}


def _gauge(label: str, percent: float, detail: str, width: int = 22) -> Text:
    percent = max(0.0, min(100.0, percent))
    filled = round(width * percent / 100)
    text = Text()
    text.append(f"{label:<7} ", style="bold")  # fits ПАМ'ЯТЬ
    text.append("[", style="grey50")
    text.append("█" * filled, style=pct_style(percent))
    text.append("░" * (width - filled), style="grey23")
    text.append("] ")
    text.append(f"{percent:5.1f}%", style="bold")
    text.append(f"  {detail}", style="grey70")
    return text


def _pct(value: float) -> str:
    return f"{value:.0f}%"


def _load(value: float) -> str:
    return f"{value:.1f}" if value < 10 else f"{value:.0f}"


class HostView(StackSections, Vertical):
    DEFAULT_CSS = STACK_CSS + """
    HostView {
        width: 1fr;
        height: 1fr;
    }
    HostView #sections, HostView #ov-switch {
        width: 1fr;
        height: 1fr;
    }
    HostView #host-msg {
        width: 1fr;
        height: 1fr;
        padding: 2 3;
    }
    HostView TabPane {
        padding: 0 1;
        height: 1fr;
    }
    HostView .section {
        width: 1fr;
        height: 1fr;
    }
    HostView #overview {
        overflow-y: auto;
    }
    HostView #gauges {
        height: auto;
        padding: 0 1;
        border: round $panel;
    }
    HostView #overview-cols {
        height: auto;
    }
    HostView.narrow #overview-cols {
        layout: vertical;
    }
    HostView #hostinfo, HostView #attention {
        width: 1fr;
        height: auto;
        border: round $panel;
        padding: 0 1;
    }
    HostView #svc-panel {
        height: auto;
        border: round $panel;
        padding: 0 1;
    }
    HostView #charts {
        grid-size: 3 2;
        grid-gutter: 0 1;
        height: 1fr;
        min-height: 14;
    }
    HostView.narrow #charts {
        grid-size: 2 3;
        min-height: 21;
    }
    HostView #charts Chart {
        height: 1fr;
    }
    HostView .tab-head {
        height: auto;
        color: $text-muted;
    }
    HostView #procs-table, HostView #disks-table,
    HostView #ports-table, HostView #failed-table {
        width: 1fr;
        height: 1fr;
    }
    HostView #iface-table {
        width: 1fr;
        height: auto;
        max-height: 40%;
    }
    HostView .note {
        height: auto;
    }
    HostView #log-view {
        width: 1fr;
        height: 1fr;
        border: round $panel;
        padding: 0 1;
    }
    """

    class SectionChanged(Message):
        def __init__(self, host: str, section: str) -> None:
            super().__init__()
            self.host = host
            self.section = section

    def __init__(
        self,
        state: HostState,
        section: str | None = None,
        terminal_command: list[str] | None = None,
        check_runner=None,
        files=None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.files = files  # () -> the server's FileSystem (raises FsError / ProbeError)
        self.state = state
        self.terminal_command = terminal_command or ["ssh", state.spec.target]
        self.check_runner = check_runner
        self.initial_section = section if section in dict(SECTIONS) else "overview"
        self._rendered: tuple | None = None
        # Sections are built the first time they are shown: a host tab costs a few
        # widgets instead of ~120 until the user looks inside. Overview always exists
        # (it holds the connecting / down message).
        self._ready = {"overview", self.initial_section}
        self._building: dict[str, asyncio.Future] = {}
        self._widgets: dict = {}  # see StackSections._q
        self._logs_shown: tuple | None = None

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        with TabbedContent(id="sections", initial=f"sec-{self.initial_section}"):
            with TabPane(_("Overview"), id="sec-overview"):
                yield from self._content("overview")
            with TabPane(_("Web"), id="sec-web"):
                yield from self._initial("web")
            with TabPane(_("Database"), id="sec-db"):
                yield from self._initial("db")
            with TabPane("PHP", id="sec-php"):
                yield from self._initial("php")
            with TabPane(_("Attacks"), id="sec-attacks"):
                yield from self._initial("attacks")
            with TabPane(_("Processes"), id="sec-procs"):
                yield from self._initial("procs")
            with TabPane(_("Disks"), id="sec-disks"):
                yield from self._initial("disks")
            with TabPane(_("Network"), id="sec-network"):
                yield from self._initial("network")
            with TabPane(_("Services"), id="sec-services"):
                yield from self._initial("services")
            with TabPane(_("Logs"), id="sec-logs"):
                yield from self._initial("logs")
            with TabPane(_("Terminal"), id="sec-terminal"):
                yield from self._initial("terminal")
            with TabPane(_("Files"), id="sec-files"):
                yield from self._initial("files")
            with TabPane(_("Snippets"), id="sec-snippets"):
                yield from self._initial("snippets")

    def _initial(self, section: str) -> ComposeResult:
        return self._content(section) if section == self.initial_section else iter(())

    def _content(self, section: str) -> ComposeResult:
        """The widgets inside one section's tab."""
        if section == "overview":
            with ContentSwitcher(id="ov-switch", initial="host-msg"):
                yield Static(_("connecting…"), id="host-msg")
                with Vertical(id="overview", classes="section"):
                    yield Static(id="gauges")
                    with Horizontal(id="overview-cols"):
                        yield Static(id="hostinfo")
                        yield Static(id="attention")
                    yield Static(id="svc-panel")
                    with Grid(id="charts"):
                        yield Chart(_("CPU"), "cpu", maximum=100, fmt=_pct, alert_at=85, id="chart-cpu")
                        yield Chart(_("Memory"), "mem", maximum=100, fmt=_pct, alert_at=90, id="chart-mem")
                        yield Chart(_("Load average"), "load", fmt=_load, id="chart-load")
                        yield Chart(_("Network ↓ in / ↑ out"), "rx", mirror_palette="tx", fmt=short_rate, id="chart-net")
                        yield Chart(_("Requests per second"), "rps", fmt=short_rate, id="chart-rps")
                        yield Chart(_("Database queries per second"), "qps", fmt=short_rate, id="chart-qps")
        elif section == "web":
            yield from self.compose_web()
        elif section == "db":
            yield from self.compose_db()
        elif section == "php":
            yield from self.compose_php()
        elif section == "attacks":
            yield from self.compose_attacks()
        elif section == "procs":
            yield Static(id="procs-summary", classes="tab-head")
            yield DataTable(id="procs-table", zebra_stripes=True, cursor_type="row")
        elif section == "disks":
            yield Static(id="disks-summary", classes="tab-head")
            yield DataTable(id="disks-table", zebra_stripes=True, cursor_type="row")
        elif section == "network":
            yield Static(id="network-summary", classes="tab-head")
            yield DataTable(id="iface-table", zebra_stripes=True, cursor_type="row")
            yield Static(id="ports-summary", classes="tab-head")
            yield DataTable(id="ports-table", zebra_stripes=True, cursor_type="row")
            yield Static("", id="network-note", classes="note")
        elif section == "services":
            yield Static(id="services-summary", classes="tab-head")
            yield DataTable(id="key-services", zebra_stripes=True, cursor_type="row")
            yield Static(_("Failed units"), id="failed-title", classes="tab-head")
            yield DataTable(id="failed-table", zebra_stripes=True, cursor_type="row")
            yield Static("", id="services-note", classes="note")
        elif section == "logs":
            yield Static(id="logs-summary", classes="tab-head")
            yield RichLog(id="log-view", markup=False, wrap=True)
        elif section == "terminal":
            yield TerminalSection(self.terminal_command, host=self.state.spec.name, id="terminal")
        elif section == "files":
            yield self._files_section()
        elif section == "snippets":
            yield SnippetsSection(self.state.spec.name, self.check_runner, id="snippets")

    def _files_section(self) -> FilesSection:
        remote, error = None, ""
        try:
            remote = self.files() if self.files is not None else LocalFS(self.state.spec.name)
        except Exception as exc:  # noqa: BLE001 - e.g. no ssh client: shown in the panel
            error = str(exc)
        return FilesSection(LocalFS(), remote, error, id="files")

    def _add_columns(self, section: str) -> None:
        for selector, labels in {**TABLE_COLUMNS.get(section, {}), **STACK_COLUMNS.get(section, {})}.items():
            self._q(selector, DataTable).add_columns(*(_(label) for label in labels))

    def on_mount(self) -> None:
        self._add_columns(self.initial_section)

    def ensure_section(self, section: str) -> asyncio.Future | None:
        """Build a section's widgets if it was never shown; await the result to use them."""
        if section in self._ready or section not in dict(SECTIONS):
            return None
        building = self._building.get(section)
        if building is None:
            # mount_compose registers the widgets right away; mounting finishes in the task.
            mounting = self._q(f"#sec-{section}", TabPane).mount_compose(self._content(section))
            building = self._building[section] = asyncio.ensure_future(self._finish_section(section, mounting))
        return building

    async def _finish_section(self, section: str, mounting) -> None:
        await mounting
        self._add_columns(section)
        self._ready.add(section)
        self._building.pop(section, None)
        if section == self.section:
            self.refresh_data(force=True)

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < NARROW, "narrow")
        self.refresh_data(force=True)

    # ------------------------------------------------------------------
    # Sections
    # ------------------------------------------------------------------

    @property
    def section(self) -> str:
        try:
            active = self._q("#sections", TabbedContent).active
        except NoMatches:  # not composed yet
            return self.initial_section
        return (active or "sec-overview").removeprefix("sec-")

    def show_section(self, section: str) -> None:
        if section in dict(SECTIONS):
            self.ensure_section(section)
            self._q("#sections", TabbedContent).active = f"sec-{section}"

    def cycle_section(self, delta: int) -> None:
        keys = [key for key, _title in SECTIONS]
        index = keys.index(self.section) if self.section in keys else 0
        self.show_section(keys[(index + delta) % len(keys)])

    async def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.tabbed_content.id != "sections":
            return
        event.stop()  # keep the outer server tabs from seeing section switches
        section = self.section
        self.post_message(self.SectionChanged(self.state.spec.name, section))
        building = self.ensure_section(section)
        if building is not None:
            await building
        if section == "terminal" and self.section == "terminal":
            self.call_later(self._q(TerminalSection).ensure_session)
        if section == "files" and self.section == "files":
            self.call_later(self._q(FilesSection).focus_active)
        self.refresh_data(force=True)  # only the visible section is kept up to date

    async def on_snippets_section_insert(self, event: SnippetsSection.Insert) -> None:
        event.stop()
        self.show_section("terminal")
        building = self.ensure_section("terminal")
        if building is not None:
            await building
        await self._q(TerminalSection).paste(event.command)

    def terminal(self) -> TerminalSection | None:
        """The Terminal section, None until it was first shown."""
        if "terminal" not in self._ready:
            return None
        return self._q(TerminalSection)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def refresh_data(self, force: bool = False) -> None:
        """Re-render if the host has new data (or the size changed)."""
        if not self.is_mounted:
            return
        key = (self.state.version, self.state.paused, self.state.disabled, self.size.width, self.section)
        if key == self._rendered and not force:
            return
        try:
            switcher = self._q("#ov-switch", ContentSwitcher)
            message = self._q("#host-msg", Static)
        except NoMatches:  # children not mounted yet; the next frame renders
            return
        self._rendered = key

        text = views.host_message(
            self.state,
            add_key_hint=_("Press a to enter the server password once: Zir SSH adds your SSH key "
                           "and logs in without a password from then on."),
            enable_hint=_("Press d to enable it again."),
        )
        if text is not None:
            message.update(text)
            switcher.current = "host-msg"
            return

        switcher.current = "overview"
        if self.section not in self._ready:
            self._rendered = None  # still being built: render when it is ready
            return
        # Rendering hidden sections would only cost time: each switch renders the new one.
        content = views.section(self.section, self.state, self.size.width)
        if content is None:
            return
        try:
            self._apply(content)
        except NoMatches:  # the restored section's widgets are still mounting
            self._rendered = None
            self.call_after_refresh(self.refresh_data)

    @property
    def _bar_width(self) -> int:
        return max(10, min(50, self.size.width // 4))

    def _apply(self, content: dict) -> None:
        """Put a section's content (zir/views.py) into its widgets."""
        history = self.state.history
        for key, value in content.items():
            selector = f"#{key}"
            if key == "gauges":
                text = Text()
                for index, gauge in enumerate(value):
                    if index:
                        text.append("\n")
                    text.append_text(_gauge(gauge.label, gauge.percent, gauge.detail, self._bar_width))
                self._q(selector, Static).update(text)
            elif isinstance(value, ServicesView):
                panel = self._q(selector, Static)
                panel.border_title = _("Services")
                panel.update(services_panel(value.services, max(self.size.width - 6, 40)))
            elif isinstance(value, ChartView):
                chart = self._q(selector, Chart)
                chart.maximum = value.maximum
                chart.alert_at = value.alert_at
                chart.set_data(list(history[value.series]), list(history[value.mirror]) if value.mirror else (),
                               title=value.title, note=value.note)
            elif isinstance(value, LogLines):
                log = self._q(selector, RichLog)
                shown = (tuple(line.plain for line in value.lines), self.size.width)
                if shown != self._logs_shown:  # the journal is read on full polls only
                    self._logs_shown = shown
                    log.clear()
                    for line in value.lines:
                        log.write(line)
            elif isinstance(value, bool):
                self._q(selector).display = value
            elif isinstance(value, list):
                fill(self._q(selector, DataTable), value)
            else:
                self._q(selector, Static).update(value)
