"""
Launcher entry point for the bundled .exe.

Boots Streamlit's server in-process (no subprocess), points it at the
bundled app.py, and opens the user's browser. Works both when running
from source (`py run.py`) and when frozen by PyInstaller into a .exe.
"""

from __future__ import annotations

import os
import sys
import webbrowser
from pathlib import Path


def _resource_dir() -> Path:
    """Where bundled data files live — temp dir under PyInstaller, repo otherwise."""
    if getattr(sys, "frozen", False):
        # PyInstaller --onedir: data is next to the exe.
        # PyInstaller --onefile: data is unpacked into sys._MEIPASS.
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).parent
    return Path(__file__).parent


def main() -> None:
    app_path = _resource_dir() / "app.py"
    if not app_path.exists():
        print(f"ERROR: cannot find {app_path}", file=sys.stderr)
        sys.exit(1)

    # Streamlit config — disable usage stats, run headless so it
    # doesn't try to open a browser before we do it ourselves.
    os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    os.environ.setdefault("STREAMLIT_SERVER_HEADLESS", "true")
    os.environ.setdefault("STREAMLIT_GLOBAL_DEVELOPMENT_MODE", "false")
    os.environ.setdefault("STREAMLIT_SERVER_PORT", "8501")

    # Open the browser after a tiny delay (server needs a moment to bind).
    import threading
    import time as _time

    def _open_browser() -> None:
        _time.sleep(2.0)
        webbrowser.open("http://localhost:8501")

    threading.Thread(target=_open_browser, daemon=True).start()

    # Run Streamlit in-process via its CLI module.
    from streamlit.web import cli as stcli

    sys.argv = [
        "streamlit", "run", str(app_path),
        "--global.developmentMode=false",
        "--server.headless=true",
        "--browser.gatherUsageStats=false",
    ]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()
