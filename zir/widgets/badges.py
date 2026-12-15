"""Status badges shown in tab titles and the Fleet table."""

from __future__ import annotations

from rich.text import Text
from textual.content import Content

from ..store import HostState
from ..views import BADGE_COLORS, BADGE_MARKS, PAUSED_MARK, STALE_MARK, badge

__all__ = ["BADGE_COLORS", "BADGE_MARKS", "PAUSED_MARK", "STALE_MARK", "badge", "tab_label"]


def tab_label(state: HostState, now: float, interval: float) -> Content:
    """Tab titles are Textual Content, not Rich Text."""
    return Content.from_rich_text(Text.assemble(state.label, " ", badge(state, now, interval)))
