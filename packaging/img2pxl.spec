# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for img2pxl — single cross-platform definition.

One spec, three platforms. We gate the macOS-only ``BUNDLE(...)`` block
behind ``sys.platform == 'darwin'`` and use existence-guarded icon paths
so the spec works before any icon assets are dropped into
``packaging/icons/``. See ``ARCHITECTURE.md`` § Packaging for the full
rationale on hidden imports, the exclude list, and the one-folder
decision.

This file is invoked by the per-platform build scripts under
``packaging/``; do not run pyinstaller against it directly without
first running ``uv sync --extra packaging``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
# ``__file__`` is not defined when PyInstaller execs a spec; ``SPECPATH`` is
# injected by PyInstaller and points at the directory containing this file.
SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent
SRC_DIR = REPO_ROOT / "src"
ICON_DIR = SPEC_DIR / "icons"

# Make ``img2pxl`` importable at spec-parse time so we can read the version
# directly from the package's single source of truth
# (src/img2pxl/__init__.py).
sys.path.insert(0, str(SRC_DIR))
from img2pxl import __version__ as APP_VERSION  # noqa: E402

# ---------------------------------------------------------------------------
# Icons (optional — picked up automatically once a file lands at the path)
# ---------------------------------------------------------------------------
def _icon_for_platform() -> str | None:
    """Return the icon path for the current platform, or None if absent."""
    candidate = {
        "darwin": ICON_DIR / "img2pxl.icns",
        "win32": ICON_DIR / "img2pxl.ico",
    }.get(sys.platform, ICON_DIR / "img2pxl.png")
    return str(candidate) if candidate.exists() else None


ICON_PATH = _icon_for_platform()

# ---------------------------------------------------------------------------
# Hidden imports
# ---------------------------------------------------------------------------
# PyInstaller's scipy hook is conservative and historically misses a handful
# of submodules under heavy compile-time indirection. We pre-list the ones
# we either *use* (kmeans2, cKDTree) or have seen flagged in scipy/PyInstaller
# issue threads. Listing extras is cheap; debugging a frozen-only ImportError
# is not.
HIDDEN_IMPORTS = [
    # Used directly in src/img2pxl/core/stages/quantize.py
    "scipy.cluster.vq",
    "scipy.spatial",
    "scipy.spatial.ckdtree",
    # Defensive — historical PyInstaller scipy hook gaps
    "scipy.special.cython_special",
    "scipy._lib.array_api_compat",
    "scipy._lib.array_api_compat.numpy",
    "scipy._lib.array_api_compat.numpy.fft",
    "scipy.sparse.csgraph._validation",
    "scipy._cyutility",
]

# ---------------------------------------------------------------------------
# Excludes
# ---------------------------------------------------------------------------
# PySide6 ships a *lot* of Qt modules we never touch. Excluding the unused
# ones trims the bundle by ~80-120 MB. Rule for editing this list: when a new
# feature pulls in (say) QtSvg or QtNetwork, remove the matching entry here
# AND add a one-liner to ARCHITECTURE.md § Packaging explaining why.
EXCLUDES = [
    # Web stack
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    # Multimedia / charts / data viz
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    # QML / Quick
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtQmlModels",
    # Test / SQL / Net
    "PySide6.QtTest",
    "PySide6.QtSql",
    "PySide6.QtNetwork",
    # Wireless / sensors / location
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtSerialPort",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    # Inter-process / state machines / speech
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtTextToSpeech",
    # 3D stack
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    # PDF, help, designer
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtHelp",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    # Stdlib GUI we never use
    "tkinter",
    "tcl",
    "tk",
    # Heavy Python libs not in our import graph
    "matplotlib",
    "IPython",
    "jupyter",
    # Dev-only — never need in a frozen build
    "pytest",
    "pytest_qt",
]

# ---------------------------------------------------------------------------
# Datas
# ---------------------------------------------------------------------------
# The Pillow hook usually handles this, but ``collect_data_files`` is cheap
# insurance against a hook regression that silently strips PIL plugin data.
DATAS: list = []
DATAS += collect_data_files("PIL")

# ---------------------------------------------------------------------------
# Build graph
# ---------------------------------------------------------------------------
# We point the analysis at __main__.py (which forwards to gui.app:main) so
# the console_scripts shim is bypassed. ``pathex`` lets PyInstaller resolve
# ``img2pxl.*`` against the src/ layout.
a = Analysis(
    [str(SRC_DIR / "img2pxl" / "__main__.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=DATAS,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="img2pxl",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # GUI app — no terminal window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,  # set via PyInstaller CLI flag, not here
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON_PATH,
)

# One-folder distribution (not --onefile): Qt plugin discovery on macOS
# misbehaves when binaries are extracted to a temp dir on every launch,
# and cold-cache startup is noticeably faster. The .dmg / .AppImage
# wrapper hides the folder structure from users.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="img2pxl",
)

# ---------------------------------------------------------------------------
# macOS app bundle
# ---------------------------------------------------------------------------
# BUNDLE wraps the COLLECT output in a proper .app with Info.plist. Only
# active on Darwin; on other platforms PyInstaller ignores this block.
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="img2pxl.app",
        icon=ICON_PATH,
        bundle_identifier="com.digster.img2pxl",
        version=APP_VERSION,
        info_plist={
            "CFBundleName": "img2pxl",
            "CFBundleDisplayName": "img2pxl",
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            # Respect the user's Light/Dark choice instead of forcing Aqua.
            "NSRequiresAquaSystemAppearance": False,
        },
    )
