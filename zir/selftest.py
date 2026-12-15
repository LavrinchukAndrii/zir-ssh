"""ZIR_SELF_TEST=1 zir: start the UI without a screen and exit.

The build runs this on every platform, so a module missing from the single-file
binary (PyInstaller leaves out what it was told to) fails the build instead of
the user's first start. `--report` alone never imports the UI.

When the desktop window is installed (or ZIR_SELF_TEST_WINDOW=1 demands it, as the
builds with the window do), the window opens too, off screen, and its page walks
through the Fleet, every section of a demo host, the terminal and every dialog.
"""

from __future__ import annotations

import io
import tarfile


def _tar_round_trip() -> None:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w|", format=tarfile.GNU_FORMAT) as tar:
        info = tarfile.TarInfo("файл.txt")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"ok"))
    buffer.seek(0)
    with tarfile.open(fileobj=buffer, mode="r|") as tar:
        names = [member.name for member in tar]
    assert names == ["файл.txt"], names


def run() -> int:
    _tar_round_trip()

    from .app import ZirApp
    from .collector import build_collectors, demo_specs
    from .config import Settings
    from .store import Session
    from .widgets.file_dialogs import ViewerScreen
    from .widgets.files_section import FilesSection

    specs = demo_specs(2)
    app = ZirApp(specs, build_collectors(specs, 8.0, 5, demo=True), Settings(), Session(), None,
                 persist_session=False)
    problems: list[str] = []

    async def pilot(pilot) -> None:
        try:
            await pilot.pause(0.5)  # let the start-up settle (it picks the initial tab)
            app.servers.active = app.pane_ids[specs[0].name]  # the first server tab
            await pilot.pause(0.3)
            view = app._active_view()
            view.show_section("files")
            for _attempt in range(100):
                await pilot.pause(0.05)
                sections = view.query(FilesSection)
                if sections and sections.first().panel("right").path is not None:
                    break
            else:
                problems.append("the Files section did not load")
            await app.push_screen(ViewerScreen("self test", "text", save=None))
            await pilot.pause(0.2)
        except Exception as exc:  # noqa: BLE001 - reported below
            problems.append(f"{type(exc).__name__}: {exc}")
        finally:
            app.exit()

    app.run(headless=True, auto_pilot=pilot, size=(120, 36))
    if problems:
        print("self test failed: " + "; ".join(problems))
        return 1
    print("self test ok")
    return run_window()


def run_window() -> int:
    """The desktop window, off screen: 0 when its page went through every view without errors."""
    import os

    from .gui import available

    if not available():
        if os.environ.get("ZIR_SELF_TEST_WINDOW") == "1":
            print("self test failed (window): PySide6 with WebEngine is missing")
            return 1
        return 0
    from .collector import build_collectors, demo_specs
    from .config import Settings
    from .gui.backend import GuiContext
    from .gui.main import run_gui
    from .store import Session

    from .cli import pick_language
    from .i18n import set_language

    set_language(pick_language())  # ZIR_LANG or the saved choice, as a normal start
    specs = demo_specs(int(os.environ.get("ZIR_SELF_TEST_HOSTS", "2")))
    settings = Settings()
    context = GuiContext(specs, build_collectors(specs, settings.timeout, settings.connect_timeout, demo=True),
                         settings, Session(), [spec.name for spec in specs], None, demo=True, demo_hosts=len(specs),
                         persist_session=False)
    return run_gui(context, self_test=True)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(run())
