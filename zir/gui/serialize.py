"""zir/views.py content -> JSON for the window's JavaScript.

Rich Text becomes "spans": [[text, classes], ...]. The classes name a meaning, not
a colour, so the light and the dark theme pick their own: r (bad), y (warning),
g (good), c (accent), d1 / d2 / d3 (less and less important), b (bold).
"""

from __future__ import annotations

import functools

from rich.console import Console
from rich.style import Style
from rich.text import Span, Text

from .. import views
from ..i18n import _
from ..views import ChartView, Gauge, LogLines, ServicesView

_console = Console(width=10**6, color_system="truecolor", force_terminal=True, legacy_windows=False,
                   no_color=False, highlight=False)

COLORS = {
    "red": "r", "bright_red": "r", "yellow": "y", "bright_yellow": "y", "green": "g", "bright_green": "g",
    "cyan": "c", "bright_cyan": "c", "blue": "c",
    "grey70": "d1", "grey62": "d1", "grey58": "d2", "grey50": "d2", "grey42": "d3", "grey37": "d3", "grey23": "d3",
}


@functools.lru_cache(maxsize=256)
def _classes(style: Style | None) -> str:
    if style is None:
        return ""
    names = []
    if style.bold:
        names.append("b")
    if style.color is not None:
        color = COLORS.get(style.color.name)
        if color:
            names.append(color)
    return " ".join(names)


def spans(value) -> list[list[str]]:
    if value is None:
        return []
    if not isinstance(value, Text):
        value = Text(str(value))
    if value.style:  # Text.render() leaves the style of the whole text to the console: apply it here
        whole = value.style
        value = value.copy()
        value.style = ""
        value.spans.insert(0, Span(0, len(value), whole))
    out: list[list[str]] = []
    for segment in value.render(_console, end=""):
        if not segment.text:
            continue
        cls = _classes(segment.style)
        if out and out[-1][1] == cls:
            out[-1][0] += segment.text
        else:
            out.append([segment.text, cls])
    return out


def _history(state, name: str | None) -> list[float]:
    if not name:
        return []
    return [round(value, 3) for value in state.history[name]]


def _value(key: str, value, state) -> dict:
    if key == "gauges":
        return {"k": "gauges", "items": [{"label": g.label, "pct": round(max(0.0, min(100.0, g.percent)), 1),
                                          "detail": g.detail} for g in value if isinstance(g, Gauge)]}
    if isinstance(value, ServicesView):
        groups = [{"label": label, "chips": [spans(views.service_chip(s)) for s in items]}
                  for label, items in views.service_groups(value.services)]
        return {"k": "services", "groups": groups,
                "empty": _("No known services found (systemd units or processes).")}
    if isinstance(value, ChartView):
        return {"k": "chart", "title": value.title, "note": value.note, "fmt": value.fmt, "max": value.maximum,
                "alert": value.alert_at, "data": _history(state, value.series),
                "mirror": _history(state, value.mirror) if value.mirror else None}
    if isinstance(value, LogLines):
        return {"k": "log", "lines": [spans(line) for line in value.lines]}
    if isinstance(value, bool):
        return {"k": "flag", "v": value}
    if isinstance(value, list):
        return {"k": "table", "rows": [[spans(cell) for cell in row] for row in value]}
    return {"k": "text", "s": spans(value)}


def section(content: dict, state) -> dict:
    return {key: _value(key, value, state) for key, value in content.items()}


def columns() -> dict:
    """Translated column labels of every table: {table id: [label, ...]}."""
    result = {table: [_(label) for label in labels]
              for tables in views.TABLE_COLUMNS.values() for table, labels in tables.items()}
    result["fleet"] = [_(label) if label else "" for _key, label in views.FLEET_COLUMNS]
    return result
