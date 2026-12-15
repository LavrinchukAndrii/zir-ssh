# PyInstaller spec for zir. Build with `python scripts/build.py`, which sets:
#   ZIR_BIN_NAME  output name, e.g. zir-linux-x86_64
#   ZIR_MODE      "onefile": one executable, the text interface only (no Qt, ~15 MB)
#                 "app":     macOS zir.app with the desktop window
#                 "gui":     Windows / Linux folder with the desktop window (zipped by build.py)

import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

sys.path.insert(0, os.path.abspath(os.path.join(SPECPATH, "..")))
from zir import __version__  # noqa: E402

name = os.environ.get("ZIR_BIN_NAME", "zir")
mode = os.environ.get("ZIR_MODE", "onefile")
root = os.path.abspath(os.path.join(SPECPATH, ".."))
icons = os.path.join(SPECPATH, "icons")
icon = os.path.join(icons, "zir.icns" if sys.platform == "darwin" else "zir.ico")

from rich._unicode_data._versions import VERSIONS  # noqa: E402

# Textual's data files are tree-sitter queries for TextArea, which zir does not use.
datas = [entry for entry in collect_data_files("textual") if "tree-sitter" not in entry[0]]
# Rich loads its unicode width table by dynamic import: only the newest one is used
# (entry.py drops UNICODE_VERSION, which could ask for an older one).
latest_unicode = "rich._unicode_data.unicode" + VERSIONS[-1].replace(".", "-")
hiddenimports = (
    ["rich._unicode_data._versions", latest_unicode]
    # Widgets zir never shows (the command palette is off): Markdown pulls in
    # markdown-it and pydoc, TextArea tree-sitter.
    + [m for m in collect_submodules("textual.widgets")
       if not any(part in m for part in ("markdown", "help_panel", "text_area"))]
    + collect_submodules("zir")
)
excludes = [
    "tkinter", "PyInstaller", "PIL",
    "markdown_it", "mdit_py_plugins", "linkify_it", "rich.markdown", "pydoc", "pydoc_data",
    "textual._markup_playground", "textual.widgets._markdown", "textual.widgets.markdown",
    "textual.widgets._help_panel",  # TextArea stays: the Files viewer / editor (F3 / F4)
    # Standard library parts nothing in zir reaches.
    "multiprocessing", "concurrent.futures.process", "xmlrpc",
    "lzma", "_lzma", "bz2", "_bz2", "_zstd", "compression.zstd",  # tarfile stays: Files copies through tar
    "statistics",  # fractions / decimal stay: rich uses them
    "_codecs_jp", "_codecs_cn", "_codecs_kr", "_codecs_tw", "_codecs_hk", "_codecs_iso2022",
    "_multibytecodec", "pygments.formatters",
]
# Rich highlights Python tracebacks and Textual CSS errors; the other ~250 lexers stay out.
keep_lexers = {"_mapping", "python", "css", "special", "data"}
excludes += [m for m in collect_submodules("pygments.lexers") if m.rsplit(".", 1)[-1] not in keep_lexers]
excludes += [m for m in collect_submodules("rich._unicode_data")
             if m.rsplit(".", 1)[-1].startswith("unicode") and m != latest_unicode]
# Qt parts the desktop window does not use (the web engine, widgets and the web channel stay).
QT_UNUSED = [
    "Qt3DAnimation", "Qt3DCore", "Qt3DExtras", "Qt3DInput", "Qt3DLogic", "Qt3DRender", "QtBluetooth", "QtCharts",
    "QtConcurrent", "QtDataVisualization", "QtDesigner", "QtGraphs", "QtGraphsWidgets", "QtHelp", "QtHttpServer",
    "QtLocation", "QtMultimedia", "QtMultimediaWidgets", "QtNfc", "QtPdf", "QtPdfWidgets", "QtQuick3D",
    "QtRemoteObjects", "QtScxml", "QtSensors", "QtSerialBus", "QtSerialPort", "QtSpatialAudio", "QtSql",
    "QtStateMachine", "QtSvgWidgets", "QtTest", "QtTextToSpeech", "QtUiTools", "QtWebSockets", "QtWebView",
    "QtAxContainer", "QtOpenGLWidgets",
]
window = mode in ("app", "gui")
if window:
    # The desktop window: Qt WebEngine and the page (zir/assets/gui, xterm.js in zir/assets/term).
    datas += [(os.path.join(root, "zir", "assets"), "zir/assets")]
    hiddenimports += ["PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore", "PySide6.QtWebChannel"]
    excludes += [f"PySide6.{module}" for module in QT_UNUSED]
else:
    # The single binary needs only the icon; the window (Qt) stays out.
    datas += [(os.path.join(root, "zir", "assets", "zir.png"), "zir/assets")]
    excludes += ["PySide6", "shiboken6", "zir.gui.main", "zir.gui.backend"]

binaries = []
if sys.platform == "win32":
    # The built-in terminal on Windows: ConPTY through pywinpty (its .pyd and DLLs).
    hiddenimports += collect_submodules("winpty")
    binaries += collect_dynamic_libs("winpty")
    datas += collect_data_files("winpty")

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
    optimize=1,  # drop asserts; docstrings stay (Textual reads some at runtime)
)
pyz = PYZ(a.pure)

if mode == "app":
    # onedir inside the bundle: starts instantly (onefile unpacks itself on
    # every launch, and macOS re-scans the unpacked libraries each time).
    exe = EXE(
        pyz,
        a.scripts,
        exclude_binaries=True,
        name="zir",
        console=True,
        icon=icon,
    )
    coll = COLLECT(exe, a.binaries, a.datas, name="zir")
    app = BUNDLE(
        coll,
        name="zir.app",
        icon=icon,
        bundle_identifier="dev.zir.app",
        version=__version__,
        info_plist={
            "CFBundleName": "Zir SSH",
            "CFBundleDisplayName": "Zir SSH",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "11.0",
            # PyInstaller marks console bundles background-only; the window needs the Dock.
            "LSBackgroundOnly": False,
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "MIT License",
        },
    )
elif mode == "gui":
    # onedir: Qt WebEngine is large; a folder starts instantly (onefile would unpack it every time).
    exe = EXE(
        pyz,
        a.scripts,
        exclude_binaries=True,
        name="zir",
        console=True,  # a terminal still gets the text interface; a double-click hides this console
        icon=icon,
    )
    coll = COLLECT(exe, a.binaries, a.datas, name=name, strip=False, upx=False)
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        name=name,
        console=True,
        icon=icon,
        # Stripping breaks the ad-hoc signature on macOS; safe on Linux.
        strip=sys.platform.startswith("linux"),
        upx=False,
    )
