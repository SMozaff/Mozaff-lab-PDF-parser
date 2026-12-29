# PyInstaller spec for OilApp: single-file build ("Windows build on Windows,
# Linux build on Linux", no installer, per blueprint section 13's "build
# natively per OS" rule; one-file instead of §13's literal one-folder wording,
# per explicit user request).
#
# Build with:  pyinstaller OilApp.spec
# Output:      dist/OilApp      (Linux)
#              dist/OilApp.exe  (Windows)
#
# Inbox/, Archive/, Index.xlsx, Backups/, Logs/, config/ are created and read
# beside the executable at runtime (see _app_root() in src/oilapp/ui/main_window.py).
# sys.executable still points at the real launched binary in a one-file build
# (not the temp extraction dir PyInstaller unpacks into), so _app_root() needs
# no change: Inbox/Archive/config/etc. stay beside the .exe/binary, not in a
# vanishing temp folder.

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    ["src/oilapp/ui/main_window.py"],
    pathex=["src"],
    binaries=[],
    datas=[
        ("config/Oil_Analysis_PDF_Scanning_Manifest.json", "config"),
        # Startup splash image (oilapp.ui.main_window.main).
        ("assets/splash.png", "assets"),
        ("assets/icon.png", "assets"),
        # Farsi font (SIL Open Font License, shipped with it)
        ("assets/fonts", "assets/fonts"),
        # Bundled read-only as the DEFAULT schema source for "New file"
        # (oilapp.config.DEFAULT_SCHEMA_SOURCE / derive_blank_template):
        # never written to, never the user's own data -- only its sheet/
        # table structure is ever copied from it (2026-12-19 decision).
        ("Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx", "."),
    ],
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
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="OilApp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/icon.ico",
)
