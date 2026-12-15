"""The desktop window (Qt WebEngine). `zir --gui`; zir.app / zir.exe / the Linux menu entry start it."""

from __future__ import annotations

import importlib.util

# The help window of the desktop app: (keys, what they do). Translated where shown.
KEYS = (
    ("Ctrl+Tab / Ctrl+Shift+Tab", "next / previous tab"),
    ("Alt+1..9", "jump to tab by number (1 = Local, 2 = Fleet)"),
    ("Ctrl+K", "find a host by name, tag or address"),
    ("Ctrl+N", "add a new server"),
    ("Ctrl+W", "close the current tab"),
    ("Ctrl+R", "poll every host now"),
    ("Ctrl+]", "in the terminal: Zir SSH menu (snippets, passwords, sections, tabs)"),
    ("Ctrl+= / Ctrl+- / Ctrl+0", "in the terminal: larger / smaller / normal text"),
    ("F3 F4 F5 F6 F7 F8", "Files: view / edit / copy / move / new folder / delete"),
    ("Tab / Ins / F9", "Files: other panel / mark a file / open as another user (su)"),
    ("F1", "this help"),
)


def available() -> bool:
    """Are the window parts (PySide6 with WebEngine) installed?"""
    try:
        return importlib.util.find_spec("PySide6.QtWebEngineWidgets") is not None
    except (ImportError, ValueError):
        return False
