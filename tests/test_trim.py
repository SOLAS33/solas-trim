import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = tempfile.mkdtemp(prefix="solas-trim-test-")
os.environ["SOLAS_TRIM_HOME"] = os.path.join(TMP, "home")

from solas_trim import core as C            # noqa: E402
from solas_trim import shorten as SH        # noqa: E402
from solas_trim import ziprename as ZR      # noqa: E402
from solas_trim.server import App, r_apply, r_edit, r_scan, r_settings   # noqa: E402
from solas_trim.store import Memory         # noqa: E402


def touch(path):
    os.makedirs(C.lp(os.path.dirname(path)), exist_ok=True)
    with open(C.lp(path), "w") as f:
        f.write("x")


def fresh(name):
    d = os.path.join(TMP, name)
    if os.path.exists(d):
        shutil.rmtree(C.lp(d))
    os.makedirs(d)
    return d


def wait(app, secs=30):
    end = time.time() + secs
    while app.job.running and time.time() < end:
        time.sleep(0.02)
    if app.job.error:
        raise AssertionError(app.job.error)
    return app.job.result


OUT = r"C:\Users\someone\Documents\Out"
LONG = ["International Engineering Department Documents and Correspondence",
        "Project Management Information for the Construction Programme 2024",
        "Technical Specifications and Drawings Received from Suppliers",
        "Meeting Minutes of the Executive Committee - September 2023"]


class Shorten(unittest.TestCase):
    def test_steps_mildest_first(self):
        self.assertEqual(SH.tidy("  Big   Folder__Name -- x "), "Big Folder_Name - x")
        self.assertEqual(SH.drop_filler("Minutes of the Board and the Staff"), "Minutes Board Staff")
        self.assertEqual(SH.abbreviate("Department Documents MANAGEMENT information"), "Dept Docs MGMT info")
        self.assertEqual(SH.ladder("The Department of Finance", 3), "The Dept Fin")

    def test_trim_keeps_a_trailing_date_and_word_boundaries(self):
        out = SH.trim("Quarterly Accounts Review 2024-03", 20)
        self.assertTrue(out.endswith("2024-03") and len(out) <= 20, out)
        self.assertEqual(SH.trim("Alpha Beta Gamma Delta", 15), "Alpha Beta")
        self.assertGreaterEqual(len(SH.trim("Something very long indeed", 2, 8)), 8)

    def test_names_windows_refuses_are_never_made(self):
        self.assertEqual(SH.safe("con"), "_con")
        self.assertEqual(SH.safe("Name. "), "Name")
        self.assertTrue(SH.valid("a:b"))
        self.assertTrue(SH.valid("Name."))
        self.assertTrue(SH.valid("LPT1"))
        self.assertEqual(SH.valid("Fine name"), "")


class Planning(unittest.TestCase):
    def tree(self, root="D:\\Shared"):
        t = C.Tree(root)
        t.add_file(LONG, "Final signed report version 3.pdf")
        t.add_file(LONG[:2], "short.txt")
        t.add_file(["Short"], "a.txt")
        return t.finish()

    def test_long_paths_are_brought_under_the_target_and_short_ones_left_alone(self):
        t = self.tree()
        s = C.plan(t, 260, 90)
        self.assertEqual(s["target"], 234)
        self.assertEqual(s["long_before"], 1)
        self.assertEqual(s["long_after"], 0)
        self.assertLessEqual(s["longest_after"], 234)
        self.assertEqual(t.folders[("Short",)]["new"], "Short")
        self.assertTrue(all(t.length(e) <= 234 for e in t.entries))

    def test_the_gentlest_change_that_fits_is_used(self):
        t = C.Tree("D:\\S")
        t.add_file(["Engineering Department Documents"] * 1 + ["x" * 150], "f.txt")
        t.finish()
        C.plan(t, 260, 70)          # target 182: the path is 4+33+151+6 = 194, so 12 must go
        self.assertEqual(t.folders[("Engineering Department Documents",)]["new"], "Eng Dept Docs")
        self.assertEqual(t.folders[("Engineering Department Documents", "x" * 150)]["new"], "x" * 150)

    def test_a_higher_target_means_fewer_changes(self):
        t = self.tree()
        lo = C.plan(t, 260, 60)
        hi = C.plan(t, 260, 95)
        self.assertGreaterEqual(lo["renames"], hi["renames"])

    def test_siblings_never_end_up_with_the_same_name_or_take_a_current_name(self):
        t = C.Tree("D:\\S")
        t.add_file(["Project Documents Alpha " + "y" * 120, "z" * 100], "f.txt")
        t.add_file(["Project Documents Alpha " + "w" * 120, "z" * 100], "f.txt")
        t.add_file(["Proj Docs"], "g.txt")        # an existing sibling with the name the others would get
        t.finish()
        C.plan(t, 260, 90)
        tops = [f["new"].lower() for k, f in t.folders.items() if len(k) == 1]
        self.assertEqual(len(tops), len(set(tops)), tops)

    def test_your_edit_is_kept_and_checked(self):
        t = self.tree()
        C.plan(t, 260, 90)
        C.set_name(t, LONG[0], "Intl Eng")
        C.plan(t, 260, 90)
        self.assertEqual(t.folders[(LONG[0],)]["new"], "Intl Eng")
        with self.assertRaises(ValueError):
            C.set_name(t, LONG[0], "bad:name")
        C.keep(t, "\\".join(LONG[:2]))
        C.plan(t, 260, 90)
        self.assertEqual(t.folders[tuple(LONG[:2])]["new"], LONG[1])

    def test_a_file_name_too_long_by_itself_is_explained(self):
        t = C.Tree("D:\\S")
        t.add_file(["A"], "n" * 240 + ".txt")
        t.finish()
        C.plan(t, 260, 90)
        rows = C.long_entries(t, 260, 90)
        self.assertFalse(rows[0]["fits"])
        self.assertIn("file's own name", rows[0]["why"])

    def test_empty_folders_at_the_bottom_count(self):
        t = C.Tree("D:\\S")
        t.add_folder(LONG)
        t.finish()
        self.assertEqual(t.entries[0]["kind"], "folder")


class OnDisk(unittest.TestCase):
    def test_scan_rename_and_undo_with_paths_over_260(self):
        root = fresh("disk")
        deep = os.path.join(root, *LONG, "More " + "q" * 40)
        touch(os.path.join(deep, "Final signed report version 3.pdf"))
        touch(os.path.join(root, LONG[0], "keep.txt"))
        before = {os.path.relpath(os.path.join(dp, f), C.lp(root)) for dp, _, fs in os.walk(C.lp(root)) for f in fs}
        t = C.scan_folder(root)
        self.assertGreater(max(t.length(e, original=True) for e in t.entries), 260)
        s = C.plan(t, 260, 90)
        self.assertEqual(s["long_after"], 0)
        out = C.apply_folder(t)
        self.assertEqual(out["failed"], 0)
        t2 = C.scan_folder(root)
        self.assertLessEqual(max(t2.length(e) for e in t2.entries), 234)
        self.assertEqual(len(t2.entries), 2)
        u = C.undo(out["run"])
        self.assertEqual(u["problems"], [])
        after = {os.path.relpath(os.path.join(dp, f), C.lp(root)) for dp, _, fs in os.walk(C.lp(root)) for f in fs}
        self.assertEqual(before, after)

    def test_nothing_is_overwritten(self):
        root = fresh("clash")
        touch(os.path.join(root, LONG[0], "y" * 200, "f.txt"))
        t = C.scan_folder(root)
        C.plan(t, 260, 90)
        new = t.folders[(LONG[0],)]["new"]
        os.makedirs(os.path.join(root, new))                    # appears after the scan
        out = C.apply_folder(t)
        self.assertEqual(out["failed"], 1)
        self.assertTrue(os.path.isdir(os.path.join(root, LONG[0])))


def make_zip(path, extra=()):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("/".join(LONG) + "/", "")
        z.writestr("/".join(LONG) + "/report.txt", "hello " * 50)
        z.writestr("/".join(LONG[:2]) + "/Café notes.txt", "x")
        z.writestr("Short/a.txt", "a")
        for n, data in extra:
            z.writestr(n, data)


class Zips(unittest.TestCase):
    def test_folders_inside_a_zip_are_shortened_and_the_contents_kept(self):
        d = fresh("zip")
        zp = os.path.join(d, "Archive.zip")
        make_zip(zp)
        t = C.scan_zip(zp, "C:\\Users\\someone\\Documents\\Extracted here")
        s = C.plan(t, 260, 70)
        self.assertGreater(s["long_before"], 0)
        self.assertEqual(s["long_after"], 0)
        res = C.apply_zip(t)
        self.assertTrue(os.path.isfile(res["backup"]))
        with zipfile.ZipFile(zp) as z:
            names = z.namelist()
            self.assertEqual(len(names), 4)
            self.assertIn("Short/a.txt", names)
            rep = [n for n in names if n.endswith("/report.txt")][0]
            self.assertEqual(z.read(rep), b"hello " * 50)
            self.assertTrue(any(n.endswith("/Café notes.txt") for n in names))
            self.assertIsNone(z.testzip())
        u = C.undo(res["run"])
        self.assertEqual(u["problems"], [])
        with zipfile.ZipFile(zp) as z:
            self.assertIn("/".join(LONG) + "/report.txt", z.namelist())

    def test_encrypted_entries_are_copied_byte_for_byte(self):
        d = fresh("zipenc")
        zp = os.path.join(d, "Locked.zip")
        make_zip(zp)
        # mark every entry encrypted, as a password-protected zip's are: the bytes must come across unchanged
        with open(zp, "r+b") as f:
            ents, _, _ = ZR._central(f)
            for e in ents:
                f.seek(e["fields"][16] + 6)
                f.write((e["fields"][3] | 1).to_bytes(2, "little"))
        with open(zp, "rb") as f:
            raw = bytearray(f.read())
        i = 0
        while True:
            i = raw.find(ZR.CEN, i)
            if i < 0:
                break
            raw[i + 8:i + 10] = (int.from_bytes(raw[i + 8:i + 10], "little") | 1).to_bytes(2, "little")
            i += 4
        with open(zp, "wb") as f:
            f.write(raw)
        with open(zp, "rb") as f:
            bodies = {e["name"]: e["fields"][7:10] for e in ZR._central(f)[0]}
        t = C.scan_zip(zp, "C:\\x" * 1)
        self.assertEqual(t.encrypted, 4)
        C.plan(t, 260, 60)
        C.apply_zip(t)
        with open(zp, "rb") as f:
            after = ZR._central(f)[0]
        self.assertTrue(all(e["encrypted"] for e in after))
        self.assertEqual(sorted(tuple(e["fields"][7:10]) for e in after), sorted(tuple(v) for v in bodies.values()))

    def test_a_real_aes_password_zip_still_opens_with_its_password(self):
        try:
            import pyzipper
        except ImportError:
            self.skipTest("pyzipper isn't installed")
        d = fresh("zipaes")
        zp = os.path.join(d, "Secret.zip")
        with pyzipper.AESZipFile(zp, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
            z.setpassword(b"s3cret")
            z.writestr("/".join(LONG) + "/report.txt", "classified " * 20)
        t = C.scan_zip(zp, "C:\\Users\\someone\\Documents\\Out")
        C.plan(t, 260, 60)
        C.apply_zip(t)
        with pyzipper.AESZipFile(zp) as z:
            z.setpassword(b"s3cret")
            name = z.namelist()[0]
            self.assertNotEqual(name, "/".join(LONG) + "/report.txt")
            self.assertEqual(z.read(name), b"classified " * 20)

    def test_zip64_with_over_65535_entries(self):
        d = fresh("zip64many")
        zp = os.path.join(d, "Many.zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:
            for i in range(66000):
                z.writestr("/".join(LONG) + f"/f{i}.txt", "x")
        with open(zp, "rb") as f:
            self.assertTrue(ZR._eocd(f)[4])                       # it really is a Zip64 archive
        t = C.scan_zip(zp, OUT)
        self.assertEqual(len(t.entries), 66000)
        C.plan(t, 260, 60)
        res = C.apply_zip(t)
        self.assertEqual(res["renamed"], 66000)
        with zipfile.ZipFile(zp) as z:
            names = z.namelist()
            self.assertEqual(len(names), 66000)
            self.assertNotIn("/".join(LONG) + "/f0.txt", names)
            self.assertEqual(z.read(names[-1]), b"x")
            self.assertIsNone(z.testzip())

    def test_zip64_streamed_with_data_descriptors(self):
        """Written to a stream that can't seek, as zip tools that stream do: each entry is followed by a
        Zip64 data descriptor (8-byte sizes), which must come across exactly."""
        class Stream:
            def __init__(self, f):
                self.f = f
            def write(self, b):
                return self.f.write(b)
            def flush(self):
                self.f.flush()
        d = fresh("zip64stream")
        zp = os.path.join(d, "Streamed.zip")
        with open(zp, "wb") as raw:
            with zipfile.ZipFile(Stream(raw), "w", zipfile.ZIP_DEFLATED) as z:
                for i, body in enumerate([b"alpha " * 500, b"beta " * 700, b""]):
                    with z.open(zipfile.ZipInfo("/".join(LONG) + f"/doc{i}.txt"), "w", force_zip64=True) as w:
                        w.write(body)
        with open(zp, "rb") as f:
            ents, _, _ = ZR._central(f)
        self.assertTrue(all(e["fields"][3] & 0x08 for e in ents))   # descriptors really are there
        t = C.scan_zip(zp, OUT)
        C.plan(t, 260, 60)
        C.apply_zip(t)
        with zipfile.ZipFile(zp) as z:
            self.assertIsNone(z.testzip())
            got = sorted(z.read(n) for n in z.namelist())
        self.assertEqual(got, sorted([b"alpha " * 500, b"beta " * 700, b""]))

    def test_aes_zip64_still_opens_with_its_password(self):
        try:
            import pyzipper
        except ImportError:
            self.skipTest("pyzipper isn't installed")
        d = fresh("zipaes64")
        zp = os.path.join(d, "Secret64.zip")
        with pyzipper.AESZipFile(zp, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
            z.setpassword(b"s3cret")
            for i in range(66000):
                z.writestr("/".join(LONG) + f"/r{i}.txt", f"secret {i}")
        t = C.scan_zip(zp, OUT)
        self.assertEqual(t.encrypted, 66000)
        C.plan(t, 260, 60)
        C.apply_zip(t)
        with pyzipper.AESZipFile(zp) as z:
            z.setpassword(b"s3cret")
            names = z.namelist()
            self.assertEqual(len(names), 66000)
            self.assertEqual(z.read(names[12345]), b"secret 12345")

    @unittest.skipUnless(os.environ.get("SOLAS_TRIM_BIG"), "set SOLAS_TRIM_BIG to a folder to run the 4.5 GB test")
    def test_a_real_archive_over_4_gb(self):
        d = os.path.join(os.environ["SOLAS_TRIM_BIG"], "solas-trim-big")
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        zp = os.path.join(d, "Big.zip")
        block = os.urandom(1 << 20)
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            with z.open(zipfile.ZipInfo("/".join(LONG) + "/huge.bin"), "w", force_zip64=True) as w:
                for _ in range(4400):                              # 4.4 GB: a file over 4 GB...
                    w.write(block)
            z.writestr("/".join(LONG) + "/after.txt", "after the 4 GB mark")   # ...and one starting past 4 GB
        self.assertGreater(os.path.getsize(zp), 1 << 32)
        t = C.scan_zip(zp, OUT)
        C.plan(t, 260, 60)
        seen = []
        res = C.apply_zip(t, lambda stage, done, total: seen.append(stage))
        self.assertIn("Writing", seen)
        self.assertIn("Checking", seen)
        with zipfile.ZipFile(zp) as z:
            info = {i.filename.split("/")[-1]: i for i in z.infolist()}
            self.assertEqual(info["huge.bin"].file_size, 4400 << 20)
            self.assertGreater(info["after.txt"].header_offset, 1 << 32)
            self.assertEqual(z.read(info["after.txt"]), b"after the 4 GB mark")
            self.assertNotIn(LONG[0], info["after.txt"].filename)
        shutil.rmtree(d, ignore_errors=True)

    def test_too_little_free_space_is_refused_before_writing(self):
        d = fresh("zipspace")
        zp = os.path.join(d, "Archive.zip")
        make_zip(zp)
        t = C.scan_zip(zp, OUT)
        C.plan(t, 260, 60)
        real = shutil.disk_usage
        try:
            ZR.shutil.disk_usage = lambda p: real(p)._replace(free=10)
            with self.assertRaises(ZR.ZipProblem) as cm:
                C.apply_zip(t)
            self.assertIn("room", str(cm.exception))
        finally:
            ZR.shutil.disk_usage = real
        self.assertEqual(sorted(os.listdir(d)), ["Archive.zip"])      # nothing left behind

    def test_not_a_zip_is_refused_cleanly(self):
        d = fresh("notzip")
        p = os.path.join(d, "fake.zip")
        with open(p, "wb") as f:
            f.write(b"not a zip at all")
        with self.assertRaises(ZR.ZipProblem):
            C.scan_zip(p)


class Window(unittest.TestCase):
    def test_scan_edit_and_rename_through_the_api(self):
        root = fresh("api")
        touch(os.path.join(root, *LONG, "f.txt"))
        app = App(Memory(os.path.join(TMP, "mem.json")))
        r_scan(app, {"source": root, "limit": 260, "pct": 60})
        wait(app)
        res = r_settings(app, {"pct": 60})
        self.assertTrue(res["renames"])
        key = res["renames"][0]["key"]
        res = r_edit(app, {"key": key, "name": "Mine"})
        self.assertTrue(any(r["new"] == "Mine" and r["edited"] for r in res["renames"]))
        with self.assertRaises(ValueError):
            r_apply(app, {})
        r_apply(app, {"confirm": True})
        out = wait(app)
        self.assertEqual(out["failed"], 0)
        self.assertTrue(os.path.isdir(os.path.join(root, "Mine")))


if __name__ == "__main__":
    unittest.main(verbosity=1)
