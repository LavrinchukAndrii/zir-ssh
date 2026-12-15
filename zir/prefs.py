"""User preferences changed from the UI (separate from the hand-written hosts.toml)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .paths import config_dir


def prefs_path() -> Path:
    return config_dir() / "prefs.json"


def load_prefs(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or prefs_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_prefs(updates: dict, path: Path | None = None, strict: bool = False) -> None:
    """strict: raise ConfigError when the file cannot be written (a choice the user just made must not
    look saved when it is not); otherwise ignore it (window position and the like)."""
    path = path or prefs_path()
    data = {**load_prefs(path), **updates}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        if strict:
            from .config import ConfigError
            from .i18n import _

            raise ConfigError(_("Cannot save {path}: {error}", path=path, error=exc.strerror)) from None
