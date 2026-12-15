"""Windows: background programs must not flash console windows over the desktop window."""

import ast
import sys
from pathlib import Path

from zir import paths
from zir.paths import CREATE_NO_WINDOW, no_window

ZIR = Path(paths.__file__).parent
# desktop.py opens Windows Terminal / conhost on purpose: those windows are wanted.
ALLOWED = {"desktop.py"}
SPAWNERS = {"Popen", "run", "create_subprocess_exec", "create_subprocess_shell"}


def test_no_window_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert no_window() == {"creationflags": CREATE_NO_WINDOW}


def test_no_window_elsewhere(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert no_window() == {}


def _spawns_without_flag(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        if node.func.attr not in SPAWNERS or not isinstance(owner, ast.Name):
            continue
        if owner.id not in {"subprocess", "asyncio"} or (owner.id, node.func.attr) == ("asyncio", "run"):
            continue
        hidden = any(
            keyword.arg is None and isinstance(keyword.value, ast.Call)
            and getattr(keyword.value.func, "id", None) == "no_window"
            for keyword in node.keywords
        )
        if not hidden:
            missing.append(node.lineno)
    return missing


def test_every_background_launch_hides_its_console():
    offenders = {}
    for path in sorted(ZIR.rglob("*.py")):
        if path.name in ALLOWED:
            continue
        lines = _spawns_without_flag(path)
        if lines:
            offenders[str(path.relative_to(ZIR))] = lines
    assert offenders == {}, f"add **no_window() to these launches: {offenders}"
