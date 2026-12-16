# PyInstaller spec for OilApp (blueprint section 13: one-folder build,
# "Windows build on Windows, Linux build on Linux", no installer, config
# folder beside the app, not bundled inside it).
#
# Build with:  pyinstaller OilApp.spec
# Output:      dist/OilApp/  (Linux: dist/OilApp/OilApp, Windows: dist/OilApp/OilApp.exe)
#
# Inbox/, Archive/, Index.xlsx, Backups/, Logs/, config/ are created and read
# beside the executable at runtime (see _app_root() in src/oilapp/ui/main_window.py),
# not inside this bundle, so none of them are listed as datas here.

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    ["src/oilapp/ui/main_window.py"],
    pathex=["src"],
    binaries=[],
    datas=[("config/Oil_Analysis_PDF_Scanning_Manifest.json", "config")],
    hiddenimports=[
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
        "fitz",  # PyMuPDF
        "pdfminer",
        "pdfminer.high_level",
        "fontTools",
        "fontTools.ttLib",
        "openpyxl",
        "pdfplumber",
    ],
    hookspath=[],
    runtime_hooks=[],
    # pkg_resources is pulled in transitively (not imported by oilapp itself)
    # and its PyInstaller runtime hook fails without platformdirs bundled
    # alongside it. The app has no runtime need for pkg_resources, so it is
    # simplest to exclude it rather than chase its hook's own dependencies.
    excludes=["pkg_resources"],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OilApp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="OilApp",
)
