# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for Dokka Auto-Importer
# Entry point: main.py  (tray icon + settings window)
#
# Build command (run on Windows):
#   pyinstaller dokka_importer.spec

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        # watchdog Windows backend
        "watchdog.observers.winapi",
        # pystray Windows backend
        "pystray._win32",
        # Pillow image formats used for the tray icon
        "PIL.Image",
        "PIL.ImageDraw",
        # msal internals
        "msal.application",
        "msal.authority",
        "msal.token_cache",
        # requests stack
        "requests",
        "urllib3",
        "certifi",
        "charset_normalizer",
        "idna",
        # tkinter (usually auto-detected, listed explicitly for safety)
        "tkinter",
        "tkinter.ttk",
        "tkinter.filedialog",
        "tkinter.messagebox",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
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
    name="dokka_importer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    # console=False hides the black CMD window — the app lives in the tray
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
