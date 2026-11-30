"""Start Solas Trim: run the local server and open its window.

The app closes itself a few minutes after its window is closed, unless a
rename is still running.
"""
import argparse
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

from . import VERSION
from .server import serve

IDLE_SECONDS = 180


def _window(url):
    """Open as an app window (Edge or Chrome) if possible, else a browser tab."""
    pf = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    cands = [os.path.join(p, *rel) for p in pf if p for rel in (
        ("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe"))]
    for exe in cands + [shutil.which("msedge") or "", shutil.which("chrome") or ""]:
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1280,880"])
                return
            except OSError:
                pass
    webbrowser.open(url)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="SolasTrim", description="Find paths that are too long and shorten their folders.")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--version", action="version", version=VERSION)
    a = ap.parse_args(argv)
    token = secrets.token_urlsafe(24)
    httpd, app = serve(a.port, token)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/#t={token}"
    if a.no_browser:
        print(url, flush=True)
    else:
        threading.Timer(0.4, _window, [url]).start()

    def watchdog():
        while True:
            time.sleep(15)
            if not app.job.running and time.time() - app.last_seen > IDLE_SECONDS and not a.no_browser:
                os._exit(0)
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
