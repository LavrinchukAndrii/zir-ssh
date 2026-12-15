"""What every host section shows, for both interfaces.

The functions here turn a HostState into the content of a section: Rich Text for
lines, rows for tables, ChartView for charts. The TUI (widgets/host_view.py)
puts them into Textual widgets; the desktop window (zir/gui) sends them as JSON.
Keys are the ids of the TUI widgets ("web-head", "chart-web-rps", ...).

Only `width` differs between the two: the TUI truncates long cells to the
terminal width, the window lets CSS do it (width=None).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from rich.text import Text

from .collector import HostReading
from .formatting import SEVERITY_COLORS, human_bytes, human_ms, human_rate, human_uptime, net_total_rate
from .glyphs import plain
from .i18n import _, _n
from .probes import Finding, evaluate
from .store import OFF, PENDING, HostState

# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------

SECTIONS = (
    ("overview", "Overview"),
    ("web", "Web"),
    ("db", "Database"),
    ("php", "PHP"),
    ("attacks", "Attacks"),
    ("procs", "Processes"),
    ("disks", "Disks"),
    ("network", "Network"),
    ("services", "Services"),
    ("logs", "Logs"),
    ("terminal", "Terminal"),
    ("files", "Files"),
    ("snippets", "Snippets"),
)
# Sections that work without monitoring data (host down, disabled, still connecting).
TOOL_SECTIONS = {"terminal", "files", "snippets"}

TABLE_COLUMNS = {  # section -> table -> column labels
    "procs": {"procs-table": ("PID", "USER", "CPU%", "MEM%", "RSS", "TIME", "STAT", "COMMAND")},
    "disks": {"disks-table": ("FILESYSTEM", "MOUNT", "SIZE", "USED", "FREE", "USE", "INODE")},
    "network": {"iface-table": ("IFACE", "RX", "TX", "RX TOTAL", "TX TOTAL"),
                "ports-table": ("PROTO", "LISTEN", "PROCESS")},
    "services": {"failed-table": ("UNIT", "STATE", "DESCRIPTION"),
                 "key-services": ("SERVICE", "UNIT", "STATE", "RUNNING FOR", "MEMORY", "RESTARTS", "AUTOSTART")},
    "web": {"web-ips": ("IP", "REQ/S", "SHARE"), "web-paths": ("URL", "REQ/S"), "web-sites": ("SITE", "REQ/S")},
    "db": {"db-queries": ("SEC", "USER", "DB", "STATE", "QUERY")},
    "php": {"php-pools": ("POOL", "PM", "WORKERS", "BUSY", "MAX", "LOAD", "CPU", "RAM")},
    "attacks": {"atk-peers": ("IP", "CONNECTIONS"), "atk-ips": ("IP", "REQ/S", "SHARE")},
}

GROUP_LABELS = {
    "web": "Web", "php": "PHP", "db": "Databases", "ftp": "FTP", "mail": "Mail",
    "dns": "DNS", "panel": "Panels", "system": "System",
}
SERVICE_STATE = {  # state -> (mark, style)
    "ok": ("●", "green"), "warn": ("▲", "yellow"), "crit": ("■", "bold red"), "off": ("○", "grey42"),
}
KIND_NAMES = {"nginx": "nginx", "apache": "Apache", "litespeed": "LiteSpeed", "caddy": "Caddy"}

BADGE_MARKS = {
    "ok": "●",
    "warn": "▲",
    "crit": "■",
    "error": "×",
    PENDING: "·",
    OFF: plain("⊘"),
}
BADGE_COLORS = {**SEVERITY_COLORS, PENDING: "grey50", OFF: "grey42"}
STALE_MARK = "~"
PAUSED_MARK = "‖"
DASH = "—"

FLEET_COLUMNS = (
    ("mark", ""),
    ("host", "HOST"),
    ("state", "STATE"),
    ("cpu", "CPU"),
    ("mem", "MEM"),
    ("load", "LOAD"),
    ("disk", "DISK"),
    ("failed", "FAILED"),
    ("net", "NET"),
    ("services", "SERVICES"),
    ("rps", "REQ/S"),
    ("qps", "QPS"),
    ("uptime", "UPTIME"),
    ("latency", "LATENCY"),
    ("tags", "TAGS"),
)


@dataclass
class ChartView:
    """A chart over `series` of the host's history (and `mirror` drawn downwards)."""

    series: str
    title: str
    note: str = ""
    fmt: str = "rate"  # pct, load, rate
    maximum: float | None = None
    alert_at: float | None = None
    mirror: str | None = None


@dataclass
class Gauge:
    label: str
    percent: float
    detail: str


@dataclass
class ServicesView:
    """The Services panel of Overview: drawn per interface (it wraps by width)."""

    services: list = field(default_factory=list)


@dataclass
class LogLines:
    lines: list[Text] = field(default_factory=list)


def pct_style(percent: float) -> str:
    if percent >= 85:
        return "red"
    if percent >= 70:
        return "yellow"
    return "green"


def truncate(value: str, length: int | None) -> str:
    value = " ".join(value.split())
    if length is None:
        return value
    return value if len(value) <= length else value[: length - 1] + "…"


def short_rate(value: float) -> str:
    """Compact numbers for chart axes: 950, 1.2k, 3.4M."""
    for limit, suffix in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if value >= limit:
            return f"{value / limit:.1f}{suffix}"
    return f"{value:.0f}" if value >= 10 else f"{value:.1f}".rstrip("0").rstrip(".") or "0"


def bar(fraction: float, width: int = 12) -> Text:
    fraction = max(0.0, min(1.0, fraction))
    filled = round(fraction * width)
    color = "red" if fraction >= 0.9 else "yellow" if fraction >= 0.7 else "green"
    return Text.assemble(("█" * filled, color), ("░" * (width - filled), "grey23"))


def kv(label: str, value: str, style: str = "") -> Text:
    return Text.assemble((f"{label}: ", "grey58"), (value, style or "bold"))


def join(parts: list[Text], sep: str = "   ") -> Text:
    text = Text()
    for index, part in enumerate(parts):
        if index:
            text.append(sep)
        text.append_text(part)
    return text


def service_state_text(service) -> str:
    if service.state == "crit":
        return _("failed") if service.active == "failed" else _("stopped")
    if service.state == "warn":
        return _("starting") if service.active == "activating" else service.active
    if service.state == "off":
        return _("disabled")
    return _("running")


def service_chip(service) -> Text:
    """● nginx 3d 4h · ■ Pure-FTPd stopped"""
    mark, style = SERVICE_STATE[service.state]
    # PHP-FPM / PM2 can run several units: show which one (php8.2-fpm).
    name = service.unit if service.name in ("PHP-FPM", "PM2") else service.name
    chip = Text.assemble((mark + " ", style), (name, "bold" if service.state != "off" else "grey50"))
    if service.state != "ok":
        chip.append(" " + service_state_text(service), style=style)
    elif service.since is not None:
        chip.append(" " + human_uptime(service.since), style="grey42")
    return chip


def service_groups(services) -> list[tuple[str, list]]:
    """[(translated group label, [service, ...]), ...] in the usual order."""
    by_group: dict[str, list] = {}
    for service in services:
        by_group.setdefault(service.group, []).append(service)
    return [(_(GROUP_LABELS[group]), by_group[group]) for group in GROUP_LABELS if by_group.get(group)]


def services_panel(services, width: int) -> Text:
    """One line per group: ● nginx  ● PHP-FPM 8.2  ■ Pure-FTPd stopped …"""
    if not services:
        return Text(_("No known services found (systemd units or processes)."), style="grey58")
    groups = service_groups(services)
    text = Text()
    label_w = max(len(label) for label, _items in groups) + 2
    for label, items in groups:
        if text:
            text.append("\n")
        text.append(f"{label:<{label_w}}", style="grey58")
        line_len = label_w
        for service in items:
            chip = service_chip(service)
            if line_len + chip.cell_len + 3 > width and line_len > label_w:
                text.append("\n" + " " * label_w)
                line_len = label_w
            text.append_text(chip)
            text.append("   ")
            line_len += chip.cell_len + 3
    return text


def site_name(path: str) -> str:
    """/var/log/nginx/example.com.access.log -> example.com, access-wms01.log -> wms01,
    /home/domains/example.com/logs/access.log -> example.com"""
    parts = path.split("/")
    name = parts[-1]
    for suffix in (".access.log", "-access.log", "_access.log", ".access_log", "access.log", ".log"):
        if name.endswith(suffix) and len(name) > len(suffix):
            name = name[: -len(suffix)].rstrip("._-") or name
            break
    for prefix in ("access-", "access_", "access."):
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix):]
    if name == "access" and len(parts) >= 3 and parts[-2] == "logs" and parts[-3]:
        return parts[-3]
    return name


def findings_of(state: HostState, reading: HostReading) -> list[Finding]:
    """Findings of `reading`: the store evaluated the current one already."""
    if reading is state.reading and not reading.error:
        return list(state.findings)
    return evaluate(reading.snapshot, reading.metrics)


# --------------------------------------------------------------------------
# Badges and Fleet
# --------------------------------------------------------------------------


def badge(state: HostState, now: float, interval: float) -> Text:
    """`●`, `▲3`, `■1`, `×`, `·`, plus `~` when stale and `‖` when paused."""
    level = state.level
    text = Text(BADGE_MARKS[level], style=BADGE_COLORS[level])
    if state.findings and level in ("warn", "crit"):
        text.append(str(len(state.findings)), style=BADGE_COLORS[level])
    if state.is_stale(now, interval):
        text.append(STALE_MARK, style="bold yellow")
    if state.paused:
        text.append(PAUSED_MARK, style="grey70")
    return text


def _host_cell(state) -> Text:
    """Human name in bold, the technical one dimmed next to it."""
    if state.title and state.title != state.spec.name:
        return Text.assemble((state.title, "bold"), ("  " + state.spec.name, "grey50"))
    return Text(state.spec.name, style="bold")


def _services_cell(services) -> Text:
    """✓ 9 when all run, otherwise the first broken one: ■ php8.2-fpm +2."""
    if not services:
        return Text(DASH, style="grey42")
    bad = [s for s in services if s.state in ("crit", "warn")]
    running = sum(1 for s in services if s.state == "ok")
    if not bad:
        return Text(plain(f"✓ {running}"), style="green")
    first = bad[0]
    text = Text(("■ " if first.state == "crit" else "▲ ") + first.unit,
                style="bold red" if first.state == "crit" else "yellow")
    if len(bad) > 1:
        text.append(f" +{len(bad) - 1}", style="grey58")
    return text


def _rate_cell(value: float | None, baseline: float | None) -> Text:
    if value is None:
        return Text(DASH, style="grey42")
    hot = baseline is not None and baseline >= 1 and value >= max(baseline * 5, baseline + 50)
    return Text(f"{value:.0f}", style="bold red" if hot else "")


def fleet_cells(state: HostState, now: float, interval: float) -> list[Text]:
    """One Fleet row, in FLEET_COLUMNS order."""
    reading = state.reading
    level = state.level
    color = BADGE_COLORS[level]
    tags = Text(", ".join(state.spec.tags), style="grey50")
    if reading is None or reading.snapshot is None or level == OFF:
        note = DASH if reading is None or level == OFF else (reading.error or DASH)
        latency = human_ms(reading.latency) if reading else DASH
        return [
            badge(state, now, interval),
            _host_cell(state),
            Text({PENDING: _("pending"), OFF: _("disabled")}.get(level, _("down")), style=color),
            *(Text(DASH) for _column in range(10)),
            Text(latency),
            Text(note, style=color if reading else "grey50"),
        ]

    snapshot = reading.snapshot
    metrics = reading.metrics
    disk = snapshot.worst_disk
    failed = len(snapshot.failed_services)
    return [
        badge(state, now, interval),
        _host_cell(state),
        Text(_("stale") if reading.error else _(level), style=color),
        Text(f"{metrics.cpu_pct:.0f}%" if metrics.cpu_pct is not None else DASH),
        Text(f"{snapshot.mem_percent:.0f}%"),
        Text(f"{snapshot.load[0]:.2f}"),
        Text(f"{disk.percent:.0f}% {disk.mount}" if disk else DASH),
        Text(str(failed), style="red" if failed else ""),
        Text(human_rate(net_total_rate(snapshot, metrics))),
        _services_cell(snapshot.stack.services),
        _rate_cell(metrics.stack.rps, metrics.stack.rps_baseline),
        _rate_cell(metrics.stack.qps, None),
        Text(human_uptime(snapshot.uptime)),
        Text(human_ms(reading.latency)),
        tags,
    ]


def fleet_summary(store, enter_hint: str | None = None) -> str:
    counts = store.counts()
    parts = [_n("{n} host", "{n} hosts", len(store))]
    for key, label in (("ok", "ok"), ("warn", "warn"), ("crit", "crit"), ("error", "down"), (PENDING, "pending"),
                       (OFF, "disabled")):
        if counts[key]:
            parts.append(f"{counts[key]} {_(label)}")
    paused = sum(1 for state in store if state.paused)
    if paused:
        parts.append(f"{paused} {_('paused')}")
    parts.append(time.strftime("%H:%M:%S"))
    if enter_hint:
        parts.append(enter_hint)
    return " · ".join(parts)


# --------------------------------------------------------------------------
# A host that has no data to show
# --------------------------------------------------------------------------


def host_message(state: HostState, add_key_hint: str, enable_hint: str) -> Text | None:
    """The text instead of the sections (disabled, connecting, down); None: show the data.

    The hints name the key or the button of the interface that asks.
    """
    reading = state.reading
    name = state.spec.name
    if state.disabled:
        return Text.assemble(
            (plain("⊘ ") + name, "bold grey70"), "\n\n",
            _("This host is disabled: Zir SSH does not connect to it at all."), "\n",
            (enable_hint, "bold cyan"),
        )
    if reading is None:
        return Text.assemble((name, "bold"), "\n\n", _("connecting…"))
    if reading.snapshot is not None:
        return None
    text = Text()
    text.append(plain("✖ ") + f"{name}\n\n", style="bold red")
    text.append(reading.error or _("no data"), style="red")
    if reading.hint:
        text.append("\n\n" + reading.hint, style="grey70")
    port = f" -p {reading.spec.port}" if reading.spec.port else ""
    text.append("\n\n" + _("Check:") + f" ssh -o BatchMode=yes{port} {reading.spec.target} true", style="grey50")
    if "permission denied" in (reading.error or "").lower():
        text.append("\n\n" + add_key_hint, style="bold cyan")
    if state.failures:
        text.append(
            "\n\n" + _n("{n} failed attempt, retrying with backoff",
                         "{n} failed attempts, retrying with backoff", state.failures),
            style="grey50",
        )
    return text


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------


def overview(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    snapshot = reading.snapshot
    metrics = reading.metrics

    cpu_pct = metrics.cpu_pct if metrics.cpu_pct is not None else 0.0
    cpu_detail = _("warming up…")
    if metrics.cpu_pct is not None:
        cpu_detail = _("{cpus} vCPU · load {l1} {l5} {l15}", cpus=snapshot.cpus,
                       l1=f"{snapshot.load[0]:.2f}", l5=f"{snapshot.load[1]:.2f}", l15=f"{snapshot.load[2]:.2f}")
    mem_detail = (
        _("{used} / {total} · cache {cache}", used=human_bytes(snapshot.mem_used),
          total=human_bytes(snapshot.mem_total), cache=human_bytes(snapshot.cached))
        if snapshot.mem_total else _("not available")
    )
    if snapshot.swap_total:
        swap_pct = snapshot.swap_percent
        swap_detail = f"{human_bytes(snapshot.swap_used)} / {human_bytes(snapshot.swap_total)}"
    else:
        swap_pct = 0.0
        swap_detail = _("not configured")
    disk = snapshot.worst_disk
    disk_detail = (
        _n("{mount} · {used} / {size} · {n} mount", "{mount} · {used} / {size} · {n} mounts",
           len(snapshot.disks), mount=disk.mount, used=human_bytes(disk.used), size=human_bytes(disk.size))
        if disk else _("no data")
    )
    gauges = [
        Gauge(_("CPU"), cpu_pct, cpu_detail),
        Gauge(_("MEM"), snapshot.mem_percent, mem_detail),
        Gauge(_("SWAP"), swap_pct, swap_detail),
        Gauge(_("DISK"), disk.percent if disk else 0.0, disk_detail),
    ]

    info = Text()

    def row(label: str) -> None:
        if info:
            info.append("\n")
        info.append(f"{label:<12}", style="grey50")

    row(_("host"))
    info.append(snapshot.hostname, style="bold")
    if snapshot.ip:
        info.append(f"  {snapshot.ip}", style="grey70")
    row(_("os"))
    info.append(snapshot.os)
    row(_("kernel"))
    info.append(snapshot.kernel)
    row(_("uptime"))
    info.append(human_uptime(snapshot.uptime))
    info.append("  " + _("(boot {at})", at=time.strftime('%Y-%m-%d %H:%M', time.localtime(snapshot.boot_time))),
                style="grey70")
    row(_("activity"))
    info.append(
        _n("{n} process", "{n} processes", snapshot.procs_total) + " · "
        + _n("{n} service", "{n} services", snapshot.running_services) + " · "
        + _n("{n} logged in", "{n} logged in", len(snapshot.who))
    )
    row(_("docker"))
    info.append(_n("{n} running", "{n} running", len(snapshot.docker)) if snapshot.docker
                else _("not installed / not running"))
    row(_("sampled"))
    info.append(time.strftime('%H:%M:%S', time.localtime(reading.at)))
    info.append(f" · {human_ms(reading.latency)}", style="grey70")
    if state.paused:
        info.append("  " + _("PAUSED"), style="bold yellow")

    waiting = _("collecting data…")
    stack = snapshot.stack
    return {
        "gauges": gauges,
        "hostinfo": info,
        "attention": attention(state, reading),
        "svc-panel": ServicesView(list(stack.services)),
        "chart-cpu": ChartView("cpu", _("CPU"), waiting, fmt="pct", maximum=100, alert_at=85),
        "chart-mem": ChartView("mem", _("Memory"), waiting, fmt="pct", maximum=100, alert_at=90),
        "chart-load": ChartView("load", _("Load average") + f" · {snapshot.cpus} vCPU", waiting, fmt="load",
                                alert_at=float(snapshot.cpus * 2) if snapshot.cpus else None),
        "chart-net": ChartView("rx", _("Network ↓ in / ↑ out"), waiting, mirror="tx"),
        "chart-rps": ChartView(
            "rps", _("Requests per second"),
            _("no web server") if not stack.web_server else
            (waiting if stack.web.files else
             _("no permission to read access logs") if stack.web.unreadable else _("no access logs found")),
        ),
        "chart-qps": ChartView(
            "qps", _("Database queries per second"),
            _("no MySQL / MariaDB") if stack.mysql.state == "absent" else
            (_("no access to the database") if stack.mysql.state != "ok" else waiting),
        ),
    }


def attention(state: HostState, reading: HostReading) -> Text:
    findings = findings_of(state, reading)
    if reading.error:
        findings.insert(0, Finding("crit", _("stale data — {error}", error=reading.error)))
    text = Text()
    if not findings:
        text.append(plain("✓ ") + _("all good") + "\n", style="bold green")
        text.append(_("No failed units, disks and memory below thresholds."), style="grey70")
        return text
    for finding in findings[:6]:
        color = "red" if finding.level == "crit" else "yellow"
        mark = plain("✖") if finding.level == "crit" else "▲"
        text.append(f"{mark} ", style=color)
        text.append(finding.message, style=f"bold {color}")
        text.append("\n")
    if len(findings) > 6:
        text.append(_("+{n} more", n=len(findings) - 6) + "\n", style="grey50")
    if reading.hint:
        text.append("\n" + reading.hint, style="grey70")
    return text


def processes(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    snapshot = reading.snapshot
    command_width = max(20, width - 70) if width else None
    rows = []
    for process in snapshot.procs[:30]:
        command = process.args
        if command == process.comm:
            command = f"[{process.comm}]"
        rows.append((
            str(process.pid),
            process.user,
            Text(f"{process.cpu:.1f}", style=pct_style(process.cpu)),
            f"{process.mem:.1f}",
            human_bytes(process.rss),
            process.etime,
            process.state,
            truncate(command, command_width),
        ))
    summary = Text(_("Top {top} of {total} processes · sorted by CPU", top=len(snapshot.procs),
                     total=snapshot.procs_total), style="grey70")
    return {"procs-summary": summary, "procs-table": rows}


def disks(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    snapshot = reading.snapshot
    ordered = sorted(snapshot.disks, key=lambda disk: disk.percent, reverse=True)
    fs_width = max(12, width // 4) if width else None
    rows = [
        (
            truncate(disk.filesystem, fs_width),
            disk.mount,
            human_bytes(disk.size),
            human_bytes(disk.used),
            human_bytes(disk.available),
            Text(f"{disk.percent:.0f}%", style=pct_style(disk.percent)),
            Text(f"{disk.inode_percent:.0f}%", style=pct_style(disk.inode_percent)),
        )
        for disk in ordered
    ]
    summary = Text(
        _n("{n} mount", "{n} mounts", len(ordered)) + " · " + _("sorted by usage · inode usage in the last column"),
        style="grey70",
    )
    return {"disks-summary": summary, "disks-table": rows}


def network(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    snapshot = reading.snapshot
    rates = reading.metrics.net_rates
    ordered = sorted(snapshot.net.items(), key=lambda item: sum(rates.get(item[0], (0.0, 0.0))), reverse=True)
    rows = []
    for name, counters in ordered:
        rx_rate, tx_rate = rates.get(name, (0.0, 0.0))
        rows.append((
            name,
            human_rate(rx_rate) if name in rates else DASH,
            human_rate(tx_rate) if name in rates else DASH,
            human_bytes(counters.rx),
            human_bytes(counters.tx),
        ))
    total_rx = sum(rate[0] for rate in rates.values())
    total_tx = sum(rate[1] for rate in rates.values())
    summary = Text(
        _n("{n} interface", "{n} interfaces", len(snapshot.net))
        + f" · rx {human_rate(total_rx)} · tx {human_rate(total_tx)}"
        + (" · " + _("warming up…") if not rates else ""),
        style="grey70",
    )
    note = ""
    if not snapshot.listening:
        note = _("ss is not available (or returned nothing). Process names are hidden for non-root users.")
    return {
        "network-summary": summary,
        "iface-table": rows,
        "ports-summary": Text(_("Listening sockets · {n}", n=len(snapshot.listening)), style="grey70"),
        "ports-table": [(socket.proto, socket.local, socket.process or DASH) for socket in snapshot.listening[:30]],
        "network-note": Text(note, style="grey50"),
    }


def services(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    snapshot = reading.snapshot
    rows = []
    for service in snapshot.stack.services:
        mark, style = SERVICE_STATE[service.state]
        rows.append((
            Text(f"{mark} {service.name}", style=style if service.state != "ok" else ""),
            service.unit,
            Text(service_state_text(service), style=style),
            human_uptime(service.since) if service.since is not None else DASH,
            human_bytes(service.memory) if service.memory else DASH,
            Text(str(service.restarts), style="yellow" if service.restarts else ""),
            {"enabled": _("yes"), "disabled": _("no")}.get(service.enabled, service.enabled or DASH),
        ))
    failed = snapshot.failed_services
    if not snapshot.init:
        summary = _("systemd not detected — service checks are unavailable")
    else:
        summary = _("{running} running · {failed} failed",
                    running=_n("{n} service", "{n} services", snapshot.running_services), failed=len(failed))
    return {
        "services-summary": Text(summary, style="grey70"),
        "key-services": rows,
        "failed-title": _("Failed units"),
        "failed-table": [(Text(service.unit, style="red"), service.state, service.description) for service in failed],
        "services-note": Text(_("Everything is running.") if snapshot.init and not failed else "", style="green"),
    }


def log_line(line: str) -> Text:
    lowered = line.lower()
    if any(word in lowered for word in ("error", "crit", "fatal", "failure")):
        style = "red"
    elif "warn" in lowered:
        style = "yellow"
    else:
        style = "grey70"
    return Text(line, style=style)


def logs(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    snapshot = reading.snapshot
    lines = [log_line(line) for line in snapshot.logs[-60:]]
    if not snapshot.logs:
        lines = [Text(_("No warnings in this boot — or journalctl is not accessible.") + "\n", style="grey50")]
    summary = Text(
        "journalctl -p warning -b · "
        + _n("last {n} line", "last {n} lines", len(snapshot.logs)) + " · "
        + _n("{n} user logged in", "{n} users logged in", len(snapshot.who)),
        style="grey70",
    )
    return {"logs-summary": summary, "log-view": LogLines(lines)}


def web(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    stack = reading.snapshot.stack
    rates = reading.metrics.stack
    servers = stack.web_kinds()
    head = Text()
    if not servers:
        head.append(_("No web server found (nginx, Apache, LiteSpeed, Caddy)."), style="grey58")
    for kind in servers:
        groups = stack.of(kind)
        if not groups:
            # Known only from systemd: its processes are hidden from this SSH user.
            service = stack.web_service(kind)
            memory = service.memory if service else None
            head.append_text(join([
                Text(KIND_NAMES[kind], style="bold cyan"),
                kv(_("RAM"), human_bytes(memory) if memory else DASH),
                Text(_("processes are not visible to this user"), style="grey58"),
            ]))
            head.append("\n")
            continue
        cpu = sum(rates.group_cpu.get(f"{g.kind}|{g.group}", 0.0) for g in groups)
        head.append_text(join([
            Text(KIND_NAMES[kind], style="bold cyan"),
            kv(_("processes"), str(sum(g.count for g in groups))),
            kv(_("CPU"), f"{cpu:.0f}%"),
            kv(_("RAM"), human_bytes(sum(g.rss for g in groups))),
        ]))
        head.append("\n")
    if servers:
        head.append_text(join([
            kv(_("connections to :80/:443"), str(stack.web_connections)),
            kv(_("all TCP connections"), str(stack.established)),
        ]))

    rps = rates.rps
    baseline = rates.rps_baseline
    title = _("Requests per second")
    if baseline:
        title += " · " + _("normal ≈ {n}", n=short_rate(baseline))
    chart_note = (_("Waiting for the second poll…") if stack.web.files else
                  _("Access logs cannot be read.") if stack.web.unreadable else _("No access logs found."))

    status = Text()
    if rps:
        labels = (("2", "2xx", "green"), ("3", "3xx", "cyan"), ("4", "4xx", "yellow"), ("5", "5xx", "red"))
        parts = []
        for key, label, color in labels:
            value = rates.status_rps.get(key, 0.0)
            share = value / rps * 100 if rps else 0
            parts.append(Text.assemble((f"{label} ", color), (f"{share:.0f}%", "bold"),
                                       (f" ({short_rate(value)}/s)", "grey58")))
        status.append_text(join(parts))
        if rates.bruteforce_rps:
            status.append("   ")
            status.append(_("wp-login/xmlrpc: {n}/s", n=f"{rates.bruteforce_rps:.1f}"), style="bold red")

    total = rps or 0.0
    sites = sorted(rates.file_rps.items(), key=lambda item: -item[1])[:10]

    files = len(stack.web.files)
    if files:
        note = _n("Reading {n} access log", "Reading {n} access logs", files)
        if stack.web.unreadable:
            note += " · " + _("no permission to read {n} more", n=len(stack.web.unreadable))
    elif stack.web.unreadable:
        folder = stack.web.unreadable[0].rsplit("/", 1)[0] or "/"
        note = _(
            "Access logs found: {n}, but this SSH user may not read them ({path}). "
            "Debian/Ubuntu: sudo usermod -aG adm $USER, then reconnect. "
            "Other systems: sudo setfacl -m u:$USER:rx,d:u:$USER:r {dir} && sudo setfacl -m u:$USER:r {dir}/*.log",
            n=len(stack.web.unreadable), path=stack.web.unreadable[0], dir=folder,
        )
    else:
        note = _("Access logs were not found in the usual places. Add their paths as web_logs = [...] in hosts.toml.")
    if stack.web.scale > 1:
        note += " · " + _("heavy traffic: counted from a sample of the newest lines")
    return {
        "web-head": head,
        "chart-web-rps": ChartView("rps", title, chart_note),
        "web-status": status,
        "web-ips": [(ip, f"{rate:.1f}", f"{rate / total * 100:.0f}%" if total else DASH) for rate, ip in rates.ip_rps],
        "web-paths": [(path[:60], f"{rate:.1f}") for rate, path in rates.path_rps],
        "web-sites": [(site_name(path), f"{rate:.1f}") for path, rate in sites],
        "web-note": Text(note),
    }


def database(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    mysql = reading.snapshot.stack.mysql
    rates = reading.metrics.stack
    notes = {
        "absent": _("MySQL / MariaDB is not running on this server."),
        "no_client": _("The database runs, but the mysql client is not installed."),
        "no_access": _("No access to the database for this SSH user. As root it usually works through the socket; "
                       "otherwise create ~/.my.cnf with a read-only user."),
        "error": _("Database error: {error}", error=mysql.message[:200]),
    }
    if mysql.state == "no_access" and reading.spec.target.split("@")[0] == "root":
        notes["no_access"] = _("MySQL / MariaDB asks for a password even for root here. Press the button: "
                               "enter it once and Zir SSH saves it to ~/.my.cnf on the server.")
    view: dict = {"db-setup": mysql.state == "no_access"}
    if mysql.state != "ok":
        view.update({
            "db-head": Text(notes.get(mysql.state, mysql.state), style="grey58"),
            "db-stats": Text(""),
            "db-queries": [],
            "chart-db-qps": ChartView("qps", _("Queries per second"), DASH),
            "chart-db-conn": ChartView("dbconn", _("Connections"), DASH),
            "db-note": Text(""),
        })
        return view

    status = mysql.status
    connected = status.get("Threads_connected", 0)
    limit = mysql.max_connections
    auth = {"default": "", "": ""}.get(mysql.auth, mysql.auth)
    view["db-head"] = join([
        Text(mysql.product + (f"  ({_('access')}: {auth})" if auth else ""), style="bold cyan"),
        kv(_("connections"), f"{connected} / {limit}" if limit else str(connected)),
        kv(_("running now"), str(status.get("Threads_running", 0))),
        kv(_("peak connections"), str(status.get("Max_used_connections", 0))),
    ])
    view["chart-db-qps"] = ChartView("qps", _("Queries per second"), _("Waiting for the second poll…"))
    view["chart-db-conn"] = ChartView("dbconn", _("Connections"), maximum=float(limit) if limit else None)

    reads = status.get("Innodb_buffer_pool_read_requests", 0)
    misses = status.get("Innodb_buffer_pool_reads", 0)
    hit = (1 - misses / reads) * 100 if reads else None
    db_rates = rates.db_rates
    parts = [
        kv("SELECT", f"{db_rates.get('Com_select', 0):.0f}/s"),
        kv("INSERT", f"{db_rates.get('Com_insert', 0):.0f}/s"),
        kv("UPDATE", f"{db_rates.get('Com_update', 0):.0f}/s"),
        kv("DELETE", f"{db_rates.get('Com_delete', 0):.0f}/s"),
        kv(_("slow / min"), f"{rates.slow_per_min:.0f}", "bold yellow" if rates.slow_per_min else ""),
        kv(_("failed logins / min"), f"{rates.aborted_per_min:.0f}", "bold red" if rates.aborted_per_min >= 10 else ""),
    ]
    if hit is not None:
        parts.append(kv(_("buffer pool hits"), f"{hit:.1f}%", "bold green" if hit >= 99 else "bold yellow"))
    view["db-stats"] = join(parts)

    sql_width = max(30, width - 60) if width else None
    view["db-queries"] = [
        (Text(str(q.seconds), style="red" if q.seconds >= 10 else "yellow" if q.seconds >= 2 else ""),
         q.user, q.db, q.state[:24], q.sql[:sql_width] if sql_width else q.sql)
        for q in mysql.queries
    ]
    view["db-note"] = Text("" if mysql.queries else _("No running queries right now."))
    return view


def php(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    stack = reading.snapshot.stack
    rates = reading.metrics.stack
    groups = stack.of("php-fpm")
    workers = {g.group: g for g in groups if g.group != "master"}
    pools = {pool.name: pool for pool in stack.php_pools}
    chart = ChartView("php", _("Busy PHP workers"), DASH)
    if not groups:
        head = Text(_("PHP-FPM is not running (PHP may run inside Apache as mod_php)."), style="grey58")
    else:
        names = set(workers) | set(pools)
        limit = sum(pools[n].max_children for n in names if n in pools)
        version = stack.php_version_label()
        masters = len(stack.php_masters) or sum(1 for g in groups if g.group == "master")
        head = join([
            Text("PHP-FPM" + (f" {version}" if version else ""), style="bold cyan"),
            kv(_("masters"), str(masters)),
            kv(_("pools"), str(len(names))),
            kv(_("workers"), f"{sum(g.count for g in workers.values())}" + (f" / {limit}" if limit else "")),
            kv(_("busy now"), str(sum(g.running for g in workers.values()))),
        ])
        chart.maximum = float(limit) if limit else None

    rows = []
    for name in sorted(set(workers) | set(pools)):
        group, pool = workers.get(name), pools.get(name)
        limit = pool.max_children if pool else 0
        count = group.count if group else 0
        rows.append((
            name,
            pool.pm if pool and pool.pm else DASH,
            str(count),
            str(group.running if group else 0),
            str(limit) if limit else DASH,
            bar(count / limit) if limit else Text(DASH),
            f"{rates.group_cpu.get(f'php-fpm|{name}', 0.0):.0f}%",
            human_bytes(group.rss) if group else DASH,
        ))
    note = Text()
    if any(pool.pm == "ondemand" and pool.name not in workers for pool in pools.values()):
        note.append(_("pm = ondemand: workers start on the first request and stop when idle, "
                      "so 0 workers is normal without traffic.") + "\n", style="grey58")
    for master in stack.php_masters:
        note.append(f"{master.exe or '?'}  ·  {master.config}\n", style="grey42")
    for line in stack.php_warnings[-3:]:
        note.append(line[:160] + "\n", style="yellow")
    return {"php-head": head, "chart-php": chart, "php-pools": rows, "php-note": note}


def attacks(state: HostState, reading: HostReading, width: int | None = None) -> dict:
    stack = reading.snapshot.stack
    rates = reading.metrics.stack
    findings = [f for f in findings_of(state, reading) if f.topic == "ddos"]
    verdict = Text()
    if findings:
        verdict.append(_("Signs of an attack or abuse:") + "\n", style="bold red")
        for finding in findings:
            color = "red" if finding.level == "crit" else "yellow"
            verdict.append((plain("✖ ") if finding.level == "crit" else "▲ ") + finding.message + "\n", style=color)
    else:
        verdict.append(plain("✓ ") + _("No signs of DDoS or brute force right now."), style="bold green")

    used, limit = stack.conntrack
    parts = [
        kv(_("requests/s"), short_rate(rates.rps) if rates.rps is not None else DASH),
        kv(_("normal"), short_rate(rates.rps_baseline) if rates.rps_baseline else DASH),
        kv(_("established"), str(stack.established)),
        kv("SYN-RECV", str(stack.syn_recv), "bold red" if stack.syn_recv >= 100 else ""),
        kv(_("TIME-WAIT"), str(stack.tcp_states.get("TIME-WAIT", 0))),
    ]
    if limit:
        parts.append(kv("conntrack", f"{used}/{limit} ({used / limit * 100:.0f}%)"))
    total = rates.rps or 0.0
    return {
        "atk-verdict": verdict,
        "atk-stats": join(parts),
        "atk-peers": [(ip, str(count)) for count, ip in stack.peers],
        "atk-ips": [(ip, f"{rate:.1f}", f"{rate / total * 100:.0f}%" if total else DASH) for rate, ip in rates.ip_rps],
        "atk-note": Text(_("Zir SSH only watches. To block an IP, use the Snippets tab (firewall commands) or "
                           "fail2ban.")),
    }


BUILDERS = {
    "overview": overview,
    "web": web,
    "db": database,
    "php": php,
    "attacks": attacks,
    "procs": processes,
    "disks": disks,
    "network": network,
    "services": services,
    "logs": logs,
}


def section(name: str, state: HostState, width: int | None = None) -> dict | None:
    """The content of a data section; None when the host has no snapshot or `name` is a tool section."""
    reading = state.reading
    builder = BUILDERS.get(name)
    if builder is None or reading is None or reading.snapshot is None:
        return None
    return builder(state, reading, width)
