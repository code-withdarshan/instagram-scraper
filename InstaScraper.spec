# PyInstaller spec for the Instagram scraper.
# Build with:   py -m PyInstaller InstaScraper.spec --clean --noconfirm

from PyInstaller.utils.hooks import collect_all, copy_metadata

datas = []
binaries = []
hiddenimports = []

# Streamlit ships static assets + a runtime metadata read; both must be bundled.
for pkg in [
    "streamlit",
    "altair",
    "pyarrow",
    "pandas",
    "numpy",
    "bs4",
    "requests",
    "selenium",
    "trio",
    "trio_websocket",
    "websocket",
    "blinker",
    "watchdog",
    "tornado",
    "validators",
]:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

# Streamlit reads its own package metadata at runtime.
for pkg in ["streamlit", "altair", "pyarrow", "pandas", "numpy", "click"]:
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

# Bundle the actual app file next to the launcher.
datas += [("app.py", ".")]

block_cipher = None

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + [
        "streamlit.web.cli",
        "streamlit.runtime.scriptrunner.magic_funcs",
        "streamlit.runtime.scriptrunner.script_runner",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # Trim some big optional deps we don't use.
        "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6",
        "tkinter", "test", "tests",
    ],
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="InstaScraper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,       # keep a console so users can see Streamlit logs
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="InstaScraper",
)
