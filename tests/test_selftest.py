"""ZIR_SELF_TEST=1: the check the build runs on every binary."""

import os
import subprocess
import sys

import pytest

from zir import selftest
from zir.gui import available


def test_self_test_starts_the_ui_and_the_files_section(capsys, monkeypatch):
    monkeypatch.setattr(selftest, "run_window", lambda: 0)  # its own process below: Qt keeps threads
    assert selftest.run() == 0
    assert "self test ok" in capsys.readouterr().out


@pytest.mark.skipif(not available(), reason="the desktop window (PySide6) is not installed")
def test_self_test_walks_through_the_window(tmp_path):
    env = {**os.environ, "XDG_CONFIG_HOME": str(tmp_path / "config"), "XDG_STATE_HOME": str(tmp_path / "state"),
           "XDG_CACHE_HOME": str(tmp_path / "cache"), "ZIR_LANG": "en"}
    result = subprocess.run([sys.executable, "-c", "from zir.selftest import run_window; raise SystemExit(run_window())"],
                            capture_output=True, text=True, timeout=240, env=env)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    assert "self test ok (window)" in result.stdout


def test_window_required_but_missing(monkeypatch, capsys):
    monkeypatch.setattr("zir.gui.available", lambda: False)
    monkeypatch.setenv("ZIR_SELF_TEST_WINDOW", "1")
    assert selftest.run_window() == 1
    assert "PySide6" in capsys.readouterr().out
