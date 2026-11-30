"""Renaming folders inside a .zip, including password-protected ones, without the password.

In a standard zip, the names of the files and folders are stored in plain text even when the files
themselves are encrypted (ZipCrypto or AES). So the archive can be written again with new names while
every file's packed, encrypted bytes are copied across untouched: nothing is unpacked or decrypted,
and the password is never needed.

Not handled (the archive is refused, unchanged):
- zips whose file list is itself encrypted (PKWARE "central directory encryption")
- Zip64 archives (over 4 GB, or over 65,535 entries)
- archives split over several files
- other formats such as .7z or .rar

Safety: the new archive is written beside the original, then read back and checked entry by entry
(same count, same CRC and sizes, every name as planned). Only then is the original renamed to a
backup and the new archive put in its place. Undo puts the backup back.
"""
import os
import struct

EOCD = b"PK\x05\x06"
CEN = b"PK\x01\x02"
LOC = b"PK\x03\x04"
DESC = b"PK\x07\x08"
CEN_FMT = "<4sHHHHHHIIIHHHHHII"        # 46 bytes
LOC_FMT = "<4sHHHHHIIIHH"              # 30 bytes
UTF8 = 0x800
UNICODE_PATH = 0x7075                  # Info-ZIP Unicode Path extra field: it names the file too, so it goes when renamed


class ZipProblem(Exception):
    pass


def _eocd(f):
    f.seek(0, 2)
    size = f.tell()
    back = min(size, 65535 + 22)
    f.seek(size - back)
    tail = f.read(back)
    i = tail.rfind(EOCD)
    if i < 0:
        raise ZipProblem("this isn't a zip archive (or it is damaged)")
    sig, disk, cd_disk, n_here, n_all, cd_size, cd_off, clen = struct.unpack("<4sHHHHIIH", tail[i:i + 22])
    if disk or cd_disk or n_here != n_all:
        raise ZipProblem("archives split over several files aren't supported")
    if n_all == 0xFFFF or cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:
        raise ZipProblem("Zip64 archives (over 4 GB or 65,535 entries) aren't supported yet")
    comment = tail[i + 22:i + 22 + clen]
    return n_all, cd_size, cd_off, comment


def _decode(raw, flags):
    return raw.decode("utf-8" if flags & UTF8 else "cp437", errors="replace")


def _central(f):
    n, cd_size, cd_off, comment = _eocd(f)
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
        if 0xFFFFFFFF in (fields[8], fields[9], fields[16]):
            raise ZipProblem("Zip64 archives (over 4 GB or 65,535 entries) aren't supported yet")
        out.append({"fields": fields, "raw_name": raw_name, "extra": extra, "comment": cmt,
                    "name": _decode(raw_name, flags), "encrypted": bool(flags & 1)})
        p += 46 + nl + el + cl
    return out, comment


def read(path):
    """The entries of a zip: name, and whether it is encrypted."""
    with open(path, "rb") as f:
        ents, _ = _central(f)
    return [{"name": e["name"], "encrypted": e["encrypted"]} for e in ents]


def _strip_extra(extra, drop):
    out, p = b"", 0
    while p + 4 <= len(extra):
        tag, ln = struct.unpack("<HH", extra[p:p + 4])
        if tag not in drop:
            out += extra[p:p + 4 + ln]
        p += 4 + ln
    return out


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


def write_renamed(src, dst, newname, progress=None):
    """Copy src to dst with each entry named newname(old_name). Returns the expected entries."""
    with open(src, "rb") as f, open(dst, "wb") as out:
        ents, comment = _central(f)
        central, expect, renamed = [], [], 0
        for n, e in enumerate(ents, 1):
            fields = e["fields"]
            flags, csize, off = fields[3], fields[8], fields[16]
            f.seek(off)
            loc = f.read(30)
            if loc[:4] != LOC:
                raise ZipProblem(f"the entry {e['name']} is damaged")
            lf = list(struct.unpack(LOC_FMT, loc))
            lname_len, lextra_len = lf[9], lf[10]
            f.read(lname_len)
            lextra = f.read(lextra_len)
            body = f.read(csize)
            desc = b""
            if flags & 0x08:                                      # a data descriptor follows the packed data
                head = f.read(4)
                desc = head + f.read(12 if head == DESC else 8)
            new = newname(e["name"])
            if new != e["name"]:
                renamed += 1
                raw, nflags = _encode(new, flags)
                cextra, lextra = _strip_extra(e["extra"], {UNICODE_PATH}), _strip_extra(lextra, {UNICODE_PATH})
            else:
                raw, nflags, cextra = e["raw_name"], flags, e["extra"]
            new_off = out.tell()
            lf[2] = nflags & 0xFFFF
            lf[9], lf[10] = len(raw), len(lextra)
            out.write(struct.pack(LOC_FMT, *lf) + raw + lextra + body + desc)
            cf = list(fields)
            cf[3] = nflags & 0xFFFF
            cf[10], cf[11] = len(raw), len(cextra)
            cf[16] = new_off
            central.append(struct.pack(CEN_FMT, *cf) + raw + cextra + e["comment"])
            expect.append((new, fields[7], fields[8], fields[9]))
            if progress:
                progress(n, len(ents), new)
        cd_off = out.tell()
        cd = b"".join(central)
        if cd_off > 0xFFFFFFFF or len(ents) > 0xFFFF:
            raise ZipProblem("the new archive would need Zip64, which isn't supported yet")
        out.write(cd)
        out.write(struct.pack("<4sHHHHIIH", EOCD, 0, 0, len(ents), len(ents), len(cd), cd_off, len(comment)) + comment)
    return expect, renamed


def verify(path, expect):
    """Read the new archive back: same entries, in order, with the planned names, CRCs and sizes."""
    import zipfile
    with open(path, "rb") as f:
        ents, _ = _central(f)
    got = [(e["name"], e["fields"][7], e["fields"][8], e["fields"][9]) for e in ents]
    if got != expect:
        raise ZipProblem("the new archive didn't read back exactly as planned, so the original was left alone")
    with zipfile.ZipFile(path) as z:
        if len(z.infolist()) != len(expect):
            raise ZipProblem("the new archive didn't read back exactly as planned, so the original was left alone")
        plain = [i for i in z.infolist() if not i.flag_bits & 1 and not i.is_dir()]
        for i in plain:                                          # unencrypted files can be fully tested
            with z.open(i) as fh:
                while fh.read(1 << 20):
                    pass


def _free(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem} {n}{ext}"):
        n += 1
    return f"{stem} {n}{ext}"


def rename_in_place(path, newname, progress=None):
    stem, ext = os.path.splitext(path)
    tmp = _free(f"{stem} (Solas Trim new){ext}")
    try:
        expect, renamed = write_renamed(path, tmp, newname, progress)
        verify(tmp, expect)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    backup = _free(f"{stem} (before Solas Trim){ext}")
    os.rename(path, backup)
    os.rename(tmp, path)
    return {"archive": path, "backup": backup, "renamed": renamed, "entries": len(expect)}


def restore(backup, path):
    """Undo: the trimmed archive is kept as '(trimmed)', and the backup goes back in its place."""
    if not os.path.isfile(backup):
        raise FileNotFoundError("the backup archive has been moved or deleted")
    if os.path.exists(path):
        stem, ext = os.path.splitext(path)
        os.rename(path, _free(f"{stem} (trimmed){ext}"))
    os.rename(backup, path)
