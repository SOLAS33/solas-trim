"""Renaming folders inside a .zip, including password-protected and very large (Zip64) ones, without the password.

In a standard zip, the names of the files and folders are stored in plain text even when the files
themselves are encrypted (ZipCrypto or AES). So the archive can be written again with new names while
every file's packed, encrypted bytes are copied across untouched: nothing is unpacked or decrypted,
and the password is never needed.

Large archives (Zip64: over 4 GB, files over 4 GB, or over 65,535 entries) are read and written in the
Zip64 layout. Files are copied in chunks, so an archive of any size needs very little memory; it does
need free space for the new copy beside the original, which is checked first.

Not handled (the archive is refused, unchanged):
- zips whose file list is itself encrypted (PKWARE "central directory encryption")
- archives split over several files
- other formats such as .7z or .rar

Safety: the new archive is written beside the original, then read back in full: every entry's name,
CRC and sizes are checked against the plan, and every entry's packed bytes are compared with the
original's by checksum. Only then is the original renamed to a backup and the new archive put in its
place. Undo puts the backup back.
"""
import bisect
import hashlib
import os
import shutil
import struct

EOCD = b"PK\x05\x06"
EOCD64 = b"PK\x06\x06"
LOC64 = b"PK\x06\x07"
CEN = b"PK\x01\x02"
LOC = b"PK\x03\x04"
DESC = b"PK\x07\x08"
CEN_FMT = "<4sHHHHHHIIIHHHHHII"        # 46 bytes
LOC_FMT = "<4sHHHHHIIIHH"              # 30 bytes
UTF8 = 0x800
ZIP64 = 0x0001                         # Zip64 extended information extra field
UNICODE_PATH = 0x7075                  # Info-ZIP Unicode Path extra field: it names the file too, so it goes when renamed
M32, M16 = 0xFFFFFFFF, 0xFFFF
CHUNK = 8 << 20


class ZipProblem(Exception):
    pass


class Stopped(ZipProblem):
    pass


def _eocd(f):
    """The end records: entry count, the file list's size and offset, the comment, and whether it is Zip64."""
    f.seek(0, 2)
    size = f.tell()
    back = min(size, 65535 + 22)
    f.seek(size - back)
    tail = f.read(back)
    i = tail.rfind(EOCD)
    if i < 0:
        raise ZipProblem("this isn't a zip archive (or it is damaged)")
    sig, disk, cd_disk, n_here, n_all, cd_size, cd_off, clen = struct.unpack("<4sHHHHIIH", tail[i:i + 22])
    comment = tail[i + 22:i + 22 + clen]
    pos = size - back + i
    z64 = False
    if pos >= 20:
        f.seek(pos - 20)
        loc = f.read(20)
        if loc[:4] == LOC64:
            _, z_disk, z_off, z_disks = struct.unpack("<4sIQI", loc)
            if z_disks > 1:
                raise ZipProblem("archives split over several files aren't supported")
            f.seek(z_off)
            rec = f.read(56)
            if rec[:4] != EOCD64:
                raise ZipProblem("the archive's Zip64 end record is damaged")
            (_, _, _, _, disk, cd_disk, n_here, n_all, cd_size, cd_off) = struct.unpack("<4sQHHIIQQQQ", rec)
            z64 = True
    if disk or cd_disk or n_here != n_all:
        raise ZipProblem("archives split over several files aren't supported")
    if not z64 and (n_all == M16 or cd_off == M32 or cd_size == M32):
        raise ZipProblem("the archive says it is Zip64 but its Zip64 end record is missing (it may be damaged)")
    return n_all, cd_size, cd_off, comment, z64


def _extras(extra):
    """The extra field as a list of (tag, bytes)."""
    out, p = [], 0
    while p + 4 <= len(extra):
        tag, ln = struct.unpack("<HH", extra[p:p + 4])
        out.append((tag, extra[p + 4:p + 4 + ln]))
        p += 4 + ln
    return out


def _decode(raw, flags):
    return raw.decode("utf-8" if flags & UTF8 else "cp437", errors="replace")


def _central(f):
    n, cd_size, cd_off, comment, z64 = _eocd(f)
    f.seek(cd_off)
    data = f.read(cd_size)
    out, p = [], 0
    for _ in range(n):
        if data[p:p + 4] != CEN:
            raise ZipProblem("the archive's file list is damaged")
        fields = list(struct.unpack(CEN_FMT, data[p:p + 46]))
        nl, el, cl = fields[10], fields[11], fields[12]
        raw_name = data[p + 46:p + 46 + nl]
        extra = data[p + 46 + nl:p + 46 + nl + el]
        cmt = data[p + 46 + nl + el:p + 46 + nl + el + cl]
        flags = fields[3]
        if flags & 0x2000:
            raise ZipProblem("this archive encrypts its list of names too, so it can't be changed without unpacking it")
        usize, csize, off = fields[9], fields[8], fields[16]
        if M32 in (usize, csize, off) or fields[13] == M16:
            z = next((v for t, v in _extras(extra) if t == ZIP64), b"")
            q = 0
            try:
                if usize == M32:
                    usize = struct.unpack_from("<Q", z, q)[0]; q += 8
                if csize == M32:
                    csize = struct.unpack_from("<Q", z, q)[0]; q += 8
                if off == M32:
                    off = struct.unpack_from("<Q", z, q)[0]; q += 8
            except struct.error:
                raise ZipProblem("an entry's Zip64 sizes are missing (the archive may be damaged)")
        out.append({"fields": fields, "raw_name": raw_name, "extra": extra, "comment": cmt, "crc": fields[7],
                    "usize": usize, "csize": csize, "off": off,
                    "name": _decode(raw_name, flags), "encrypted": bool(flags & 1)})
        p += 46 + nl + el + cl
    starts = sorted(e["off"] for e in out) + [cd_off]
    for e in out:                                 # where the next record starts: the end of this entry's bytes
        e["next"] = starts[bisect.bisect_right(starts, e["off"])]
    return out, comment, z64


def read(path):
    """The entries of a zip: name, whether it is encrypted, and sizes."""
    with open(path, "rb") as f:
        ents, _, _ = _central(f)
    return [{"name": e["name"], "encrypted": e["encrypted"], "size": e["usize"], "packed": e["csize"]} for e in ents]


def _join_extras(items):
    return b"".join(struct.pack("<HH", t, len(v)) + v for t, v in items)


def _encode(name, flags):
    try:
        if not flags & UTF8:
            return name.encode("cp437"), flags
    except UnicodeEncodeError:
        pass
    try:
        name.encode("ascii")
        return name.encode("ascii"), flags
    except UnicodeEncodeError:
        return name.encode("utf-8"), flags | UTF8


def _copy(f, out, n, h, tick, cancel):
    """Copy n bytes from f to out, hashing them; tick(bytes) reports progress."""
    left = n
    while left:
        if cancel and cancel():
            raise Stopped("stopped: the original archive was left as it was")
        buf = f.read(min(CHUNK, left))
        if not buf:
            raise ZipProblem("the archive ended early (it may be damaged)")
        out.write(buf)
        h.update(buf)
        left -= len(buf)
        tick(len(buf))


def _hash(f, n, tick, cancel):
    h, left = hashlib.blake2b(digest_size=16), n
    while left:
        if cancel and cancel():
            raise Stopped("stopped: the original archive was left as it was")
        buf = f.read(min(CHUNK, left))
        if not buf:
            raise ZipProblem("the new archive ended early")
        h.update(buf)
        left -= len(buf)
        tick(len(buf))
    return h.digest()


def _local(f, off, name):
    f.seek(off)
    loc = f.read(30)
    if loc[:4] != LOC:
        raise ZipProblem(f"the entry {name} is damaged")
    lf = list(struct.unpack(LOC_FMT, loc))
    raw = f.read(lf[9])
    lextra = f.read(lf[10])
    return lf, raw, lextra


def write_renamed(src, dst, newname, progress=None, cancel=None):
    """Copy src to dst with each entry named newname(old_name). Returns what the new archive must contain."""
    with open(src, "rb") as f, open(dst, "wb") as out:
        ents, comment, was64 = _central(f)
        total = sum(e["csize"] for e in ents)
        done = [0]

        def tick(k):
            done[0] += k
            if progress:
                progress(done[0], total)
        central, expect, renamed = [], [], 0
        for e in ents:
            fields = e["fields"]
            flags = fields[3]
            lf, _, lextra = _local(f, e["off"], e["name"])
            new = newname(e["name"])
            if new != e["name"]:
                renamed += 1
                raw, nflags = _encode(new, flags)
                lextra = _join_extras([(t, v) for t, v in _extras(lextra) if t != UNICODE_PATH])
                cx = [(t, v) for t, v in _extras(e["extra"]) if t not in (UNICODE_PATH, ZIP64)]
            else:
                raw, nflags = e["raw_name"], flags
                cx = [(t, v) for t, v in _extras(e["extra"]) if t != ZIP64]
            local64 = any(t == ZIP64 for t, _ in _extras(lextra))
            new_off = out.tell()
            lf[2] = nflags & 0xFFFF
            lf[9], lf[10] = len(raw), len(lextra)
            out.write(struct.pack(LOC_FMT, *lf) + raw + lextra)
            h = hashlib.blake2b(digest_size=16)
            _copy(f, out, e["csize"], h, tick, cancel)
            if flags & 0x08:                                      # a data descriptor follows the packed data
                gap = e["next"] - f.tell()
                if gap not in (12, 16, 20, 24):                   # not followed straight by the next record: read the descriptor's own form
                    head = f.read(4)
                    f.seek(-4, 1)
                    gap = (4 if head == DESC else 0) + 4 + (16 if local64 else 8)     # signature?, CRC, two sizes
                out.write(f.read(gap))
            # the central record: Zip64 fields for whatever no longer fits in 32 bits
            cf = list(fields)
            z = b""
            cf[9] = e["usize"] if e["usize"] < M32 else M32
            cf[8] = e["csize"] if e["csize"] < M32 else M32
            cf[16] = new_off if new_off < M32 else M32
            if cf[9] == M32:
                z += struct.pack("<Q", e["usize"])
            if cf[8] == M32:
                z += struct.pack("<Q", e["csize"])
            if cf[16] == M32:
                z += struct.pack("<Q", new_off)
            if z:
                cx = [(ZIP64, z)] + cx
                cf[2] = max(cf[2], 45)
            cextra = _join_extras(cx)
            cf[3] = nflags & 0xFFFF
            cf[10], cf[11] = len(raw), len(cextra)
            cf[13] = 0
            central.append(struct.pack(CEN_FMT, *cf) + raw + cextra + e["comment"])
            expect.append({"name": new, "crc": e["crc"], "csize": e["csize"], "usize": e["usize"], "hash": h.digest(), "raw": raw})
        cd_off = out.tell()
        cd = b"".join(central)
        out.write(cd)
        n = len(ents)
        if was64 or n >= M16 or len(cd) >= M32 or cd_off >= M32:
            z_off = out.tell()
            out.write(struct.pack("<4sQHHIIQQQQ", EOCD64, 44, 45, 45, 0, 0, n, n, len(cd), cd_off))
            out.write(struct.pack("<4sIQI", LOC64, 0, z_off, 1))
        out.write(struct.pack("<4sHHHHIIH", EOCD, 0, 0, min(n, M16), min(n, M16), min(len(cd), M32), min(cd_off, M32), len(comment)) + comment)
    return expect, renamed


def verify(path, expect, progress=None, cancel=None):
    """Read the new archive back in full: the planned names, CRCs and sizes, and every entry's packed bytes
    identical to the original's."""
    import zipfile
    bad = ZipProblem("the new archive didn't read back exactly as planned, so the original was left alone")
    with open(path, "rb") as f:
        ents, _, _ = _central(f)
        if len(ents) != len(expect):
            raise bad
        total = sum(e["csize"] for e in ents)
        done = [0]

        def tick(k):
            done[0] += k
            if progress:
                progress(done[0], total)
        for e, x in zip(ents, expect):
            if (e["name"], e["crc"], e["csize"], e["usize"]) != (x["name"], x["crc"], x["csize"], x["usize"]):
                raise bad
            lf, raw, _ = _local(f, e["off"], e["name"])
            if raw != x["raw"] or _hash(f, e["csize"], tick, cancel) != x["hash"]:
                raise bad
    with zipfile.ZipFile(path) as z:                     # and a standard zip reader accepts it
        if len(z.infolist()) != len(expect):
            raise bad


def _free(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem} {n}{ext}"):
        n += 1
    return f"{stem} {n}{ext}"


def _gb(n):
    return f"{n / 1e9:.1f} GB"


def rename_in_place(path, newname, progress=None, cancel=None):
    """progress(stage, done_bytes, total_bytes); stage is "Writing" or "Checking"."""
    stem, ext = os.path.splitext(path)
    size = os.path.getsize(path)
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
    if free < size + (64 << 20):
        raise ZipProblem(f"there isn't room for the new copy beside the original: it needs about {_gb(size)} free and the drive has {_gb(free)}")
    tmp = _free(f"{stem} (Solas Trim new){ext}")
    try:
        expect, renamed = write_renamed(path, tmp, newname, (lambda d, t: progress("Writing", d, t)) if progress else None, cancel)
        verify(tmp, expect, (lambda d, t: progress("Checking", d, t)) if progress else None, cancel)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    backup = _free(f"{stem} (before Solas Trim){ext}")
    os.rename(path, backup)
    os.rename(tmp, path)
    return {"archive": path, "backup": backup, "renamed": renamed, "entries": len(expect), "bytes": size}


def restore(backup, path):
    """Undo: the trimmed archive is kept as '(trimmed)', and the backup goes back in its place."""
    if not os.path.isfile(backup):
        raise FileNotFoundError("the backup archive has been moved or deleted")
    if os.path.exists(path):
        stem, ext = os.path.splitext(path)
        os.rename(path, _free(f"{stem} (trimmed){ext}"))
    os.rename(backup, path)
