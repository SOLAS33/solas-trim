"""The local web server behind Solas Trim's window. 127.0.0.1 only; every API call must carry the
token the app opened the window with."""
import json
import mimetypes
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION
from . import core as C
from . import store


def ui_dir():
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, "solas_trim", "ui")
    return os.path.join(os.path.dirname(__file__), "ui")


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset("idle")

    def reset(self, kind):
        self.kind, self.running, self.stop = kind, False, False
        self.done = self.total = 0
        self.current = self.message = self.error = ""
        self.result = None
        self.started = time.time()

    def view(self):
        return {"kind": self.kind, "running": self.running, "done": self.done, "total": self.total,
                "current": self.current, "message": self.message, "error": self.error,
                "elapsed": round(time.time() - self.started), "result": None if self.running else self.result}


class App:
    def __init__(self, memory=None):
        self.mem = memory or store.Memory()
        self.job = Job()
        self.tree = None
        self.last_seen = time.time()
        self.lock = threading.RLock()

    def opts(self):
        s = self.mem.settings
        return int(s["limit"]), int(s["pct"]), int(s["minlen"])

    def start(self, kind, fn):
        with self.job.lock:
            if self.job.running:
                raise RuntimeError("Something is already running. Wait for it, or press Stop.")
            self.job.reset(kind)
            self.job.running = True

        def go():
            try:
                self.job.result = fn()
            except Exception as e:
                self.job.error = str(e) if e.__class__.__name__ in ("ZipProblem", "Stopped") else f"{type(e).__name__}: {e}"
            finally:
                self.job.running = False
        threading.Thread(target=go, daemon=True).start()

    def replan(self):
        limit, pct, minlen = self.opts()
        return C.plan(self.tree, limit, pct, minlen)

    def results(self):
        if not self.tree:
            return {"scanned": False}
        limit, pct, _ = self.opts()
        t = self.tree
        return {"scanned": True, "kind": t.kind, "root": t.root, "source": t.source or t.root,
                "encrypted": getattr(t, "encrypted", 0), "unreadable": t.unreadable[:20],
                "summary": C.summary(t, limit, pct), "renames": C.renames(t, limit, pct),
                "long": C.long_entries(t, limit, pct)}


def make_handler(app, token):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json; charset=utf-8"):
            if not isinstance(body, (bytes, bytearray)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path.startswith("/api/"):
                return self.api("GET", path[5:], {})
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            base = ui_dir()
            full = os.path.normpath(os.path.join(base, name))
            if not full.startswith(base + os.sep) or not os.path.isfile(full):
                return self.send(404, {"error": "not found"})
            with open(full, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self.send(200, body, ctype)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                data = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                return self.send(400, {"error": "bad request"})
            self.api("POST", self.path.split("?")[0][5:], data)

        def api(self, method, name, data):
            if self.headers.get("X-Token") != token or self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
                return self.send(403, {"error": "This window isn't the one the app opened. Close it and start the app again."})
            app.last_seen = time.time()
            fn = ROUTES.get((method, name))
            if not fn:
                return self.send(404, {"error": "unknown"})
            try:
                self.send(200, fn(app, data) or {"ok": True})
            except (ValueError, RuntimeError, OSError) as e:
                self.send(400, {"error": str(e)})
            except Exception as e:
                self.send(500, {"error": f"{type(e).__name__}: {e}"})
    return H


# -- routes -------------------------------------------------------------------

def r_state(app, d):
    return {"version": VERSION, "settings": app.mem.settings, "job": app.job.view(), "scanned": bool(app.tree)}


def r_pick(app, d):
    from .picker import pick_folder, pick_zip
    if d.get("what") == "zip":
        return {"path": pick_zip(d.get("start") or "")}
    return {"path": pick_folder(d.get("title") or "Choose a folder", d.get("start") or "")}


def _num(v, lo, hi, name):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number.")
    if not lo <= n <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}.")
    return n


def r_settings(app, d):
    s = app.mem.settings
    if "limit" in d:
        s["limit"] = _num(d["limit"], 30, 32767, "The limit")
    if "pct" in d:
        s["pct"] = _num(d["pct"], 50, 100, "The target")
    if "minlen" in d:
        s["minlen"] = _num(d["minlen"], 3, 60, "The shortest folder name")
    app.mem.save()
    with app.lock:
        if app.tree:
            app.replan()
        return app.results()


def r_scan(app, d):
    src = str(d.get("source") or "").strip().strip('"')
    if not src:
        raise ValueError("Choose a folder or a zip file first.")
    is_zip = src.lower().endswith(".zip")
    if is_zip and not os.path.isfile(src):
        raise ValueError(f"Can't find {src}.")
    if not is_zip and not os.path.isdir(src):
        raise ValueError(f"Can't find the folder {src}.")
    extract_to = str(d.get("extract_to") or "").strip().strip('"') if is_zip else ""
    app.mem.settings.update(source=src, extract_to=extract_to)
    r_settings(app, {k: d[k] for k in ("limit", "pct", "minlen") if k in d})
    job = app.job

    def go():
        job.message = "Reading the zip" if is_zip else "Reading the folders"

        def prog(n, where):
            job.done, job.current = n, where
        t = C.scan_zip(src, extract_to) if is_zip else C.scan_folder(src, prog, lambda: job.stop)
        with app.lock:
            app.tree = t
            app.replan()
        return {"entries": len(t.entries)}
    app.start("scan", go)


def r_results(app, d):
    with app.lock:
        return app.results()


def r_job(app, d):
    return app.job.view()


def r_stop(app, d):
    app.job.stop = True


def r_edit(app, d):
    with app.lock:
        if not app.tree:
            raise ValueError("Scan first.")
        if d.get("keep"):
            C.keep(app.tree, str(d.get("key") or ""))
        else:
            C.set_name(app.tree, str(d.get("key") or ""), d.get("name"))
        app.replan()
        return app.results()


def r_apply(app, d):
    if d.get("confirm") is not True:
        raise ValueError("Confirm first.")
    with app.lock:
        t = app.tree
        if not t:
            raise ValueError("Scan first.")
        app.replan()                                   # plan again, just before renaming
        bad = [r for r in C.renames(t, *app.opts()[:2]) if r["why"]]
        if bad:
            raise ValueError(f"The folder name \"{bad[0]['new']}\" can't be used: {bad[0]['why']}.")
        if not any(f["new"] != f["orig"] for f in t.folders.values()):
            raise ValueError("There is nothing to rename.")
    job = app.job

    def go():
        job.message = "Writing the zip again" if t.kind == "zip" else "Renaming folders"

        def prog(n, total, name):
            job.done, job.total, job.current = n, total, name

        def zprog(stage, done, total):                 # bytes, shown in MB
            job.message = "Writing the new zip" if stage == "Writing" else "Checking the new zip against the original"
            job.done, job.total, job.current = done >> 20, max(total >> 20, 1), "MB"
        stop = lambda: job.stop
        out = C.apply_zip(t, zprog, stop) if t.kind == "zip" else C.apply_folder(t, prog, stop)
        with app.lock:                                 # read it again, so the window shows what is there now
            app.tree = C.scan_zip(t.source, app.mem.settings.get("extract_to") or "") if t.kind == "zip" else C.scan_folder(t.root + os.sep)
            app.replan()
        return out
    app.start("rename", go)


def r_runs(app, d):
    return {"runs": C.list_runs()}


def r_undo(app, d):
    job = app.job
    run = d.get("run") or ""

    def go():
        def prog(n, total, name):
            job.done, job.total, job.current = n, total, name
        out = C.undo(run, prog)
        with app.lock:
            app.tree = None
        return out
    app.start("undo", go)


def r_open(app, d):
    p = str(d.get("path") or "")
    t = app.tree
    roots = [t.root, os.path.dirname(t.source)] if t else []
    if not any(r and os.path.normcase(os.path.abspath(p)).startswith(os.path.normcase(os.path.abspath(r + os.sep))[:-1]) for r in roots):
        raise ValueError("That location can't be opened from here.")
    while p and not os.path.isdir(C.lp(p)):
        p = os.path.dirname(p)
    if p and hasattr(os, "startfile"):
        os.startfile(p)


def r_ping(app, d):
    return {"ok": True}


def r_quit(app, d):
    if app.job.running:
        raise RuntimeError("Wait for the current job to finish first.")
    threading.Timer(0.3, lambda: os._exit(0)).start()


ROUTES = {
    ("GET", "state"): r_state, ("GET", "job"): r_job, ("GET", "results"): r_results, ("GET", "runs"): r_runs,
    ("POST", "pick"): r_pick, ("POST", "settings"): r_settings, ("POST", "scan"): r_scan, ("POST", "stop"): r_stop,
    ("POST", "edit"): r_edit, ("POST", "apply"): r_apply, ("POST", "undo"): r_undo, ("POST", "open"): r_open,
    ("POST", "ping"): r_ping, ("POST", "quit"): r_quit,
}


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A window closing mid-request is normal: say nothing."""
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def serve(port=0, token="", app=None):
    app = app or App()
    httpd = Server(("127.0.0.1", port), make_handler(app, token))
    httpd.daemon_threads = True
    return httpd, app
