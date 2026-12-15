"""PyInstaller entry point (needs a script, not a package module)."""

import os
import sys

# Only the newest Rich unicode table is bundled (see zir.spec).
os.environ.pop("UNICODE_VERSION", None)

from zir.keysetup import answer_askpass  # noqa: E402

if __name__ == "__main__":
    # ssh runs zir.exe as SSH_ASKPASS while adding a key (Windows).
    if answer_askpass():
        raise SystemExit(0)

    from zir.cli import main
    from zir.desktop import (
        close_terminal_window,
        gui_available,
        hide_console,
        opened_from_app_bundle,
        owns_console,
        reopen_in_terminal,
        reopen_in_windows_terminal,
        resize_terminal,
        started_from_app_bundle,
        started_in_legacy_console,
    )

    if os.environ.get("ZIR_SELF_TEST") == "1":  # the build's UI check: no windows, no Terminal
        raise SystemExit(main())
    double_click = len(sys.argv) == 1
    # The app icon (zir.app, zir.exe from Explorer): the desktop window.
    if double_click and gui_available() and (started_from_app_bundle() or owns_console()):
        hide_console()
        raise SystemExit(main(["--gui"]))
    # The single-file builds have no window: the text interface in a terminal.
    if started_from_app_bundle() and double_click:
        raise SystemExit(reopen_in_terminal())
    if started_in_legacy_console() and double_click and reopen_in_windows_terminal():
        raise SystemExit(0)
    if opened_from_app_bundle() and double_click:
        resize_terminal()
        try:
            raise SystemExit(main())
        finally:
            close_terminal_window()  # no leftover "[Process completed]" window
    raise SystemExit(main())
