"""Finding paths that are too long, planning shorter folder names, and renaming safely.

Works on a Tree: the folders and files under one root, read from disk or from a zip archive.
Only folders are renamed; file names are never changed.

Rules:
- A path is "long" when its full length is over the target (a percentage of the limit, 90% of 260 by default).
- Each folder is shortened as gently as will do: tidy, then drop filler words, then abbreviate, then trim.
  The folder you chose (the root) and anything above it are never renamed.
- No two names in one folder may end up the same, and no folder takes a name a sibling has now:
  so renames never collide, and never depend on each other's order.
- Nothing is overwritten. Each rename is checked again just before it happens, written to a journal
  as it happens, and can be undone.
"""
import datetime as dt
import json
import os

from . import shorten as SH
from . import store

LIMIT = 260
SKIP_DIRS = {"$recycle.bin", "system volume information", "found.000"}


def lp(p):
    """A path Windows will accept even when it is over 260 characters."""
    p = os.path.abspath(p)
    if os.name == "nt" and not p.startswith("\\\\?\\"):
        return "\\\\?\\UNC\\" + p[2:] if p.startswith("\\\\") else "\\\\?\\" + p
    return p


def unlp(p):
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


class Tree:
    """Folders keyed by their ORIGINAL parts below the root, e.g. ("Projects", "2024 Bids")."""

    def __init__(self, root, kind="folder", source=""):
        self.root = root.rstrip("\\/")             # "C:" for the top of a drive; lengths add the "\" after it
        self.kind, self.source = kind, source      # source: the zip file for kind "zip"
        self.folders = {}                          # key -> {orig, new, level, fixed}
        self.entries = []                          # {id, parts, name, kind}
        self.names_in = {}                         # parent key -> set of normcased FILE names there
        self.unreadable = []

    def add_folder(self, parts):
        parts = tuple(parts)
        for i in range(1, len(parts) + 1):
            k = parts[:i]
            if k not in self.folders:
                self.folders[k] = {"orig": k[-1], "new": k[-1], "level": 0, "fixed": False}

    def add_file(self, parts, name):
        self.add_folder(parts)
        self.entries.append({"id": len(self.entries), "parts": tuple(parts), "name": name, "kind": "file"})
        self.names_in.setdefault(tuple(parts), set()).add(os.path.normcase(name))

    def finish(self):
        """Empty folders at the bottom of the tree count as entries too: their own path can be too long."""
        parents = {k[:-1] for k in self.folders}
        holding = {e["parts"] for e in self.entries}
        for k in sorted(self.folders):
            if k not in parents and k not in holding:
                self.entries.append({"id": len(self.entries), "parts": k, "name": "", "kind": "folder"})
        return self

    # -- lengths ---------------------------------------------------------------
    def cur(self, k):
        return self.folders[k]["new"]

    def length(self, e, original=False):
        n = len(self.root)
        p = e["parts"]
        for i in range(len(p)):
            n += 1 + len(p[i] if original else self.folders[p[:i + 1]]["new"])
        if e["name"]:
            n += 1 + len(e["name"])
        return n

    def path(self, e, original=False):
        p = e["parts"]
        bits = [p[i] if original else self.folders[p[:i + 1]]["new"] for i in range(len(p))]
        return "\\".join([self.root] + bits + ([e["name"]] if e["name"] else []))


# -- reading ------------------------------------------------------------------

def scan_folder(root, progress=None, cancel=None):
    root = os.path.abspath(root)
    t = Tree(root, "folder")
    base = lp(root)
    for dirpath, dirnames, filenames in os.walk(base, onerror=lambda e: t.unreadable.append(unlp(str(e.filename)))):
        if cancel and cancel():
            break
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, base)
        parts = () if rel == "." else tuple(rel.split(os.sep))
        if parts:
            t.add_folder(parts)
        for fn in filenames:
            t.add_file(parts, fn)
        if progress:
            progress(len(t.entries), unlp(dirpath))
    return t.finish()


def scan_zip(zip_path, extract_to=""):
    """A zip's contents as a Tree whose root is where it would be extracted (by default, as Windows'
    Extract All does: a folder named after the zip, beside it)."""
    from . import ziprename as ZR
    zip_path = os.path.abspath(zip_path)
    entries = ZR.read(zip_path)
    root = extract_to or os.path.splitext(zip_path)[0]
    t = Tree(os.path.abspath(root), "zip", zip_path)
    for ent in entries:
        bits = [b for b in ent["name"].replace("\\", "/").split("/") if b]
        if not bits:
            continue
        if ent["name"].endswith("/"):
            t.add_folder(bits)
        else:
            t.add_file(bits[:-1], bits[-1])
    t.encrypted = sum(1 for e in entries if e["encrypted"])
    return t.finish()


# -- planning -----------------------------------------------------------------

def target_of(limit, pct):
    return int(limit * pct / 100)


def plan(t, limit=LIMIT, pct=90, minlen=8):
    """Choose new folder names so every path fits within the target where folders alone can do it.
    Folders you have edited (fixed) are left as you set them. Returns a summary."""
    target = target_of(limit, pct)
    for f in t.folders.values():
        if not f["fixed"]:
            f["new"], f["level"] = f["orig"], 0
    long_ = sorted((e for e in t.entries if t.length(e, original=True) > target), key=lambda e: -t.length(e, original=True))
    for e in long_:
        keys = [e["parts"][:i + 1] for i in range(len(e["parts"]))]
        free = [k for k in keys if not t.folders[k]["fixed"]]
        guard = 0
        while t.length(e) > target and free and guard < 400:
            guard += 1
            # 1) the gentle steps, longest name first
            lower = [k for k in free if t.folders[k]["level"] < len(SH.STEPS)]
            if lower:
                k = max(lower, key=lambda k: (len(t.cur(k)), -t.folders[k]["level"]))
                f = t.folders[k]
                f["level"] += 1
                f["new"] = SH.ladder(f["orig"], f["level"])
                continue
            # 2) trim the longest names, levelling them down together
            can = sorted((k for k in free if len(t.cur(k)) > minlen), key=lambda k: -len(t.cur(k)))
            if not can:
                break
            k = can[0]
            excess = t.length(e) - target
            nxt = len(t.cur(can[1])) if len(can) > 1 else 0
            want = max(minlen, len(t.cur(k)) - excess, nxt if nxt < len(t.cur(k)) else 0)
            if want >= len(t.cur(k)):
                want = len(t.cur(k)) - 1
            short = SH.trim(t.cur(k), want, minlen)
            if len(short) >= len(t.cur(k)):
                free.remove(k)
                continue
            t.folders[k]["new"] = short
    _relax(t, target)
    _unique(t)
    return summary(t, limit, pct)


def _relax(t, target):
    """Give back what wasn't needed. For each shortened folder, deepest first, use the gentlest version of its name
    (the original first) that keeps every path under it within the target. A folder with a path under it that is
    still too long is left as short as it is."""
    under = {}
    for e in t.entries:
        for i in range(len(e["parts"])):
            under.setdefault(e["parts"][:i + 1], []).append(e)
    for k in sorted((k for k, f in t.folders.items() if f["new"] != f["orig"] and not f["fixed"]), key=lambda k: -len(k)):
        f, ents = t.folders[k], under.get(k, [])
        now = f["new"]
        if any(t.length(e) > target for e in ents):
            continue
        for lv in range(0, len(SH.STEPS) + 1):
            cand = SH.ladder(f["orig"], lv)
            if cand == now or len(cand) <= len(now):
                break
            f["new"] = cand
            if all(t.length(e) <= target for e in ents):
                f["level"] = lv
                break
            f["new"] = now


def _unique(t):
    """No folder may take a name already used in its parent: by a file, by a sibling now, or by a sibling's new name."""
    kids = {}
    for k in t.folders:
        kids.setdefault(k[:-1], []).append(k)
    for parent, ks in kids.items():
        taken = set(t.names_in.get(parent, set())) | {os.path.normcase(t.folders[k]["orig"]) for k in ks}
        for k in sorted(ks):
            f = t.folders[k]
            if f["new"] == f["orig"]:
                continue
            name, n = f["new"], 1
            while os.path.normcase(name) in taken and os.path.normcase(name) != os.path.normcase(f["orig"]):
                n += 1
                name = SH.safe(f"{f['new']} {n}")
            if n > 1 and f["fixed"]:
                f["clash"] = True
            f["new"] = name
            taken.add(os.path.normcase(name))


def summary(t, limit=LIMIT, pct=90):
    target = target_of(limit, pct)
    before = [t.length(e, original=True) for e in t.entries]
    after = [t.length(e) for e in t.entries]
    changed = [k for k, f in t.folders.items() if f["new"] != f["orig"]]
    return {
        "entries": len(t.entries), "folders": len(t.folders), "limit": limit, "pct": pct, "target": target,
        "over_limit_before": sum(1 for n in before if n >= limit), "long_before": sum(1 for n in before if n > target),
        "over_limit_after": sum(1 for n in after if n >= limit), "long_after": sum(1 for n in after if n > target),
        "renames": len(changed), "longest_before": max(before, default=0), "longest_after": max(after, default=0),
    }


def renames(t, limit=LIMIT, pct=90):
    """The planned folder renames, for the window: old and new name, the files helped, characters saved."""
    target = target_of(limit, pct)
    helped = {}
    for e in t.entries:
        if t.length(e, original=True) > target:
            for i in range(len(e["parts"])):
                helped[e["parts"][:i + 1]] = helped.get(e["parts"][:i + 1], 0) + 1
    out = []
    for k, f in sorted(t.folders.items()):
        if f["new"] != f["orig"] or f["fixed"]:
            out.append({"key": "\\".join(k), "depth": len(k), "parent": "\\".join([t.root] + [t.folders[k[:i + 1]]["orig"] for i in range(len(k) - 1)]),
                        "old": f["orig"], "new": f["new"], "saved": len(f["orig"]) - len(f["new"]), "helps": helped.get(k, 0),
                        "edited": f["fixed"], "clash": bool(f.get("clash")), "why": SH.valid(f["new"])})
    return out


def long_entries(t, limit=LIMIT, pct=90, max_items=2000):
    target = target_of(limit, pct)
    out = []
    for e in t.entries:
        b, a = t.length(e, original=True), t.length(e)
        if b > target or a > target:
            why = ""
            if a > target:
                own = len(e["name"]) if e["name"] else 0
                why = (f"the file's own name is {own} characters; files keep their names, so shorten it by hand"
                       if own > target * 0.4 else "the folders can't be shortened any further without losing their meaning")
            out.append({"id": e["id"], "path": t.path(e, original=True), "new": t.path(e), "before": b, "after": a,
                        "kind": e["kind"], "fits": a <= target, "why": why})
    out.sort(key=lambda x: -x["before"])
    return out[:max_items]


def set_name(t, key, name):
    """A hand edit of one folder's new name ('' puts it back to automatic)."""
    k = tuple(key.split("\\"))
    if k not in t.folders:
        raise ValueError("No such folder.")
    f = t.folders[k]
    f.pop("clash", None)
    if name is None or name == "":
        f["fixed"] = False
        return
    name = str(name)
    why = SH.valid(name)
    if why:
        raise ValueError(why)
    f["new"], f["fixed"] = name, True


def keep(t, key):
    """Leave this folder's name as it is."""
    k = tuple(key.split("\\"))
    if k not in t.folders:
        raise ValueError("No such folder.")
    set_name(t, key, t.folders[k]["orig"])


# -- renaming on disk ---------------------------------------------------------

def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _journal_path():
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    p, n = os.path.join(store.runs_dir(), f"run-{stamp}.jsonl"), 1
    while os.path.exists(p):
        n += 1
        p = os.path.join(store.runs_dir(), f"run-{stamp}-{n}.jsonl")
    return p


def _write(f, **rec):
    rec.setdefault("at", now())
    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    f.flush()
    os.fsync(f.fileno())


def _rename_dir(src, dst):
    if not os.path.isdir(lp(src)):
        raise FileNotFoundError("the folder isn't where it was when scanned")
    if os.path.exists(lp(dst)) and os.path.normcase(src) != os.path.normcase(dst):
        raise FileExistsError("something with the new name appeared in the meantime")
    os.rename(lp(src), lp(dst))


def apply_folder(t, progress=None, cancel=None):
    """Rename the planned folders on disk, deepest first (so every path is still the original one when
    its turn comes). A folder that fails is left as it was; its subfolders have already been done."""
    todo = sorted((k for k, f in t.folders.items() if f["new"] != f["orig"] and not SH.valid(f["new"])), key=lambda k: (-len(k), k))
    jpath = _journal_path()
    done, failed = 0, []
    with open(jpath, "a", encoding="utf-8") as f:
        _write(f, op="start", kind="folder", root=t.root, folders=len(todo))
        try:
            for n, k in enumerate(todo, 1):
                if cancel and cancel():
                    break
                src = os.path.join(t.root + os.sep, *k)
                dst = os.path.join(t.root + os.sep, *k[:-1], t.folders[k]["new"])
                try:
                    _rename_dir(src, dst)
                    _write(f, op="rename", src=src, dst=dst)
                    done += 1
                except OSError as e:
                    why = str(e.strerror or e) if getattr(e, "strerror", None) else str(e)
                    failed.append({"folder": src, "why": why})
                    _write(f, op="fail", src=src, error=why)
                if progress:
                    progress(n, len(todo), t.folders[k]["orig"])
        finally:
            _write(f, op="end", done=done, failed=len(failed))
    return {"run": os.path.basename(jpath), "renamed": done, "failed": len(failed), "failures": failed[:50]}


def apply_zip(t, progress=None, cancel=None):
    """Write the zip again with the new folder names. The original is kept beside it as a backup."""
    from . import ziprename as ZR

    def newname(name):
        bits = name.replace("\\", "/").split("/")
        is_dir = name.endswith("/")
        parts = [b for b in bits if b]
        folder_parts = parts if is_dir else parts[:-1]
        out = [t.folders[tuple(folder_parts[:i + 1])]["new"] if tuple(folder_parts[:i + 1]) in t.folders else folder_parts[i]
               for i in range(len(folder_parts))]
        if not is_dir and parts:
            out.append(parts[-1])
        return "/".join(out) + ("/" if is_dir else "")
    jpath = _journal_path()
    with open(jpath, "a", encoding="utf-8") as f:
        _write(f, op="start", kind="zip", root=t.source, folders=sum(1 for x in t.folders.values() if x["new"] != x["orig"]))
        try:
            res = ZR.rename_in_place(t.source, newname, progress, cancel)
        except ZR.ZipProblem as e:
            _write(f, op="fail", src=t.source, error=str(e))
            _write(f, op="end", done=0, failed=1)
            raise
        _write(f, op="zip", src=res["backup"], dst=t.source, entries=res["renamed"])
        _write(f, op="end", done=1, failed=0)
    res["run"] = os.path.basename(jpath)
    return res


# -- history and undo ---------------------------------------------------------

def read_journal(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def list_runs():
    out = []
    d = store.runs_dir()
    for fn in sorted(os.listdir(d), reverse=True):
        if not fn.endswith(".jsonl"):
            continue
        recs = read_journal(os.path.join(d, fn))
        start = next((r for r in recs if r.get("op") == "start"), {})
        ren = [r for r in recs if r.get("op") in ("rename", "zip")]
        out.append({"run": fn, "at": start.get("at", ""), "kind": start.get("kind", "folder"), "root": start.get("root", ""),
                    "folders": len(ren) if start.get("kind") != "zip" else start.get("folders", 0),
                    "undone": any(r.get("op") == "undo" for r in recs),
                    "sample": [(os.path.basename(r["src"]), os.path.basename(r["dst"])) for r in ren[:3] if r.get("op") == "rename"]})
    return out


def undo(run_name, progress=None):
    path = os.path.join(store.runs_dir(), os.path.basename(run_name))
    recs = read_journal(path)
    already = {r["dst"] for r in recs if r.get("op") == "undo"}
    todo = [r for r in recs if r.get("op") in ("rename", "zip") and r["dst"] not in already]
    back, problems = 0, []
    with open(path, "a", encoding="utf-8") as f:
        for n, r in enumerate(reversed(todo), 1):          # shallowest first: the reverse of the run
            src, dst = r["src"], r["dst"]
            try:
                if r["op"] == "zip":
                    from . import ziprename as ZR
                    ZR.restore(src, dst)
                else:
                    _rename_dir(dst, src)
                _write(f, op="undo", src=src, dst=dst)
                back += 1
            except OSError as e:
                problems.append(f"{os.path.basename(dst)}: {e.strerror or e}" if getattr(e, "strerror", None) else f"{os.path.basename(dst)}: {e}")
            if progress:
                progress(n, len(todo), os.path.basename(src))
    return {"back": back, "problems": problems}
