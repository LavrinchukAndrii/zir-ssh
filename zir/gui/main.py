"""The desktop window: Qt WebEngine (the same Chromium on macOS, Windows and Linux).

The page lives in zir/assets/gui and is served from the private zir:// scheme
(file:// pages may not load JavaScript modules). Python and JavaScript talk over
QWebChannel through the Backend object.
"""

from __future__ import annotations

import mimetypes
import os
import sys
from pathlib import Path
from importlib import resources

from .. import glyphs

SCHEME = b"zir"
HOST = "app"
ASSETS = {"gui": "assets/gui", "term": "assets/term"}
MIME = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html",
        ".woff2": "font/woff2", ".png": "image/png", ".svg": "image/svg+xml", ".txt": "text/plain"}


def _asset(path: str) -> bytes | None:
    """zir://app/<path>: gui/... and term/... files of the package, plus qwebchannel.js."""
    path = path.lstrip("/")
    if path == "qwebchannel.js":
        from PySide6.QtCore import QFile, QIODevice

        handle = QFile(":/qtwebchannel/qwebchannel.js")
        if not handle.open(QIODevice.OpenModeFlag.ReadOnly):
            return None
        return bytes(handle.readAll())
    if path in ("", "index.html"):
        path = "gui/index.html"
    top, _sep, rest = path.partition("/")
    base = ASSETS.get(top)
    if base is None or not rest or ".." in rest.split("/"):
        return None
    try:
        return resources.files("zir").joinpath(base).joinpath(rest).read_bytes()
    except (OSError, ValueError):
        return None


def register_scheme() -> None:
    """Before QApplication exists."""
    from PySide6.QtWebEngineCore import QWebEngineUrlScheme

    scheme = QWebEngineUrlScheme(SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme | QWebEngineUrlScheme.Flag.LocalScheme
                    | QWebEngineUrlScheme.Flag.LocalAccessAllowed | QWebEngineUrlScheme.Flag.CorsEnabled)
    QWebEngineUrlScheme.registerScheme(scheme)


def _window_state():
    from ..prefs import load_prefs

    value = load_prefs().get("gui_window")
    return value if isinstance(value, dict) else {}


def _find_webengine_helper() -> None:
    """In a built app, tell Qt where its page process, resources and locales are.

    Some builds (seen with macOS CI) put them in another folder of the framework than Qt looks in.
    """
    if not getattr(sys, "frozen", False):
        return
    base = Path(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))).parent
    process = "QtWebEngineProcess.exe" if sys.platform == "win32" else "QtWebEngineProcess"
    wanted = {"QTWEBENGINEPROCESS_PATH": process, "QTWEBENGINE_RESOURCES_PATH": "qtwebengine_resources.pak",
              "QTWEBENGINE_LOCALES_PATH": "qtwebengine_locales"}
    wanted = {key: name for key, name in wanted.items() if not os.environ.get(key)}
    for path in base.rglob("*"):
        for key, name in list(wanted.items()):
            if path.name != name or path.is_symlink():
                continue
            if key == "QTWEBENGINEPROCESS_PATH" and path.is_file() and os.access(path, os.X_OK):
                os.environ[key] = str(path)
            elif key == "QTWEBENGINE_RESOURCES_PATH" and path.is_file():
                os.environ[key] = str(path.parent)
            elif key == "QTWEBENGINE_LOCALES_PATH" and path.is_dir():
                os.environ[key] = str(path)
            else:
                continue
            del wanted[key]
        if not wanted:
            return


def run_gui(context, self_test: bool = False) -> int:
    """Open the window and run until it closes; the exit code."""
    glyphs.LIMITED = False  # the window has fonts with every symbol
    flags = "--disable-gpu-shader-disk-cache"
    if self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        # CI machines often forbid the namespaces Chromium's sandbox needs; the page is our own.
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        flags += " --disable-gpu --disable-gpu-compositing --disable-logging --log-level=3"
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", flags)
    _find_webengine_helper()

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QTimer, QUrl
    from PySide6.QtGui import QAction, QGuiApplication, QIcon, QKeySequence
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineUrlSchemeHandler
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QMainWindow

    from ..i18n import _
    from ..prefs import save_prefs
    from .backend import Backend

    register_scheme()
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Zir SSH")
    app.setOrganizationName("Zir SSH")
    try:
        icon_bytes = resources.files("zir").joinpath("assets/zir.png").read_bytes()
        from PySide6.QtGui import QPixmap

        pixmap = QPixmap()
        pixmap.loadFromData(icon_bytes)
        app.setWindowIcon(QIcon(pixmap))
    except OSError:
        pass

    class Handler(QWebEngineUrlSchemeHandler):
        def requestStarted(self, job) -> None:  # noqa: N802 - Qt's name
            path = job.requestUrl().path()
            data = _asset(path)
            if data is None:
                job.fail(job.Error.UrlNotFound)
                return
            ext = os.path.splitext(path)[1].lower() or ".html"
            mime = MIME.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
            buffer = QBuffer(job)
            buffer.setData(QByteArray(data))
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            job.reply(mime.encode(), buffer)

    problems: list[str] = []

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source) -> None:  # noqa: N802
            if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                problems.append(f"{source}:{line}: {message}")
                print(f"zir window: {message} ({source}:{line})", file=sys.stderr)

        def acceptNavigationRequest(self, url, kind, main_frame) -> bool:  # noqa: N802
            if url.scheme() in ("http", "https", "mailto"):
                from PySide6.QtGui import QDesktopServices

                QDesktopServices.openUrl(url)
                return False
            return super().acceptNavigationRequest(url, kind, main_frame)

    class Window(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.allow_close = False

        def closeEvent(self, event) -> None:  # noqa: N802
            if self.allow_close or self_test:
                event.accept()
                return
            event.ignore()
            backend.send({"type": "close_requested"})

    window = Window()
    window.setWindowTitle("Zir SSH")
    handler = Handler(app)
    view = QWebEngineView(window)
    page = Page(view.page().profile(), view)
    page.profile().installUrlSchemeHandler(SCHEME, handler)
    view.setPage(page)
    page.setBackgroundColor(app.palette().window().color())

    def quit_now(**_params) -> None:
        window.allow_close = True
        QTimer.singleShot(0, window.close)

    def clipboard_get(**_params) -> str:
        return QGuiApplication.clipboard().text()

    def clipboard_set(text: str = "") -> None:
        QGuiApplication.clipboard().setText(text)

    finished: list[str] = []

    def self_test_result(ok: bool = True, detail: str = "") -> None:
        if not ok:
            problems.append(detail or "the page reported a problem")
        finished.append(detail)
        QTimer.singleShot(0, quit_now)

    def self_test_shot(name: str = "shot") -> bool:
        """ZIR_GUI_SHOTS=folder: save what the window shows (to look at the design while developing)."""
        folder = os.environ.get("ZIR_GUI_SHOTS")
        if not self_test or not folder:
            return False
        return window.grab().save(os.path.join(folder, f"{name}.png"))

    backend = Backend(context, qt_actions={"quit": quit_now, "clipboard_get": clipboard_get,
                                          "self_test_shot": self_test_shot,
                                          "clipboard_set": clipboard_set, "self_test_result": self_test_result})
    channel = QWebChannel(page)
    channel.registerObject("backend", backend)
    page.setWebChannel(channel)

    # Menu: on macOS the application menu (Settings / Quit) is where people look for them.
    menu = window.menuBar()
    app_menu = menu.addMenu("Zir SSH")
    for title, command, keys, role in (
        (_("Settings"), "settings", QKeySequence.StandardKey.Preferences, QAction.MenuRole.PreferencesRole),
        (_("Help"), "help", QKeySequence("F1"), QAction.MenuRole.NoRole),
        (_("Quit"), "quit", QKeySequence.StandardKey.Quit, QAction.MenuRole.QuitRole),
    ):
        action = QAction(title, window)
        action.setShortcut(keys)
        action.setMenuRole(role)
        action.triggered.connect(lambda _checked=False, c=command: backend.send({"type": "command", "name": c}))
        app_menu.addAction(action)
    if sys.platform != "darwin":
        menu.hide()  # the page has its own toolbar; shortcuts still work

    state = _window_state()
    screen = app.primaryScreen().availableGeometry()
    width = min(int(state.get("w", 1440)), screen.width())
    height = min(int(state.get("h", 900)), screen.height())
    window.resize(max(width, 900), max(height, 600))
    if "x" in state and "y" in state:
        window.move(int(state["x"]), int(state["y"]))
    window.setCentralWidget(view)
    window.setMinimumSize(820, 520)

    backend.start()
    url = QUrl(f"{SCHEME.decode()}://{HOST}/gui/index.html" + ("#selftest" if self_test else ""))
    view.load(url)
    if self_test:
        QTimer.singleShot(60_000, lambda: self_test_result(False, "the page did not finish the self test"))
        window.resize(1280, 800)
    window.show()
    if state.get("max"):
        window.showMaximized()
    code = app.exec()

    if not self_test:
        geometry = window.normalGeometry()
        save_prefs({"gui_window": {"x": geometry.x(), "y": geometry.y(), "w": geometry.width(),
                                   "h": geometry.height(), "max": window.isMaximized()}})
    backend.shutdown()
    if self_test:
        if problems or not finished:
            print("self test failed (window): " + ("; ".join(problems[:5]) or "the page never answered"))
            return 1
        print("self test ok (window): " + (finished[0] or "every view opened"))
        return 0
    return code
