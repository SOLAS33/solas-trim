"""What the app remembers between runs (settings), and where run journals are kept: the user's profile."""
import json
import os
import tempfile
import threading

APP = "Solas Trim"


def home():
    base = os.environ.get("SOLAS_TRIM_HOME") or os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP)
    os.makedirs(base, exist_ok=True)
    return base


def runs_dir():
    d = os.path.join(home(), "runs")
    os.makedirs(d, exist_ok=True)
    return d


DEFAULTS = {"source": "", "extract_to": "", "limit": 260, "pct": 90, "minlen": 8}


class Memory:
    def __init__(self, path=None):
        self.path = path or os.path.join(home(), "memory.json")
        self.lock = threading.Lock()
        self.settings = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8-sig") as f:
                d = json.load(f)
            self.settings.update({k: v for k, v in d.get("settings", {}).items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def save(self):
        with self.lock:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "settings": self.settings}, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.path)
