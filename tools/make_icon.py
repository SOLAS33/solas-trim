"""Draw the app icon (two long bars and a trimmed one) as a multi-size .ico, standard library only."""
import struct
import sys
import zlib


def png(size):
    bg, amber, teal = (16, 44, 48, 255), (240, 178, 74, 255), (205, 232, 226, 255)
    r = size * 0.22
    bars = [(0.19, 0.25, 0.81, teal), (0.19, 0.44, 0.81, teal), (0.19, 0.63, 0.55, amber)]
    rows = []
    for y in range(size):
        row = bytearray(b"\x00")
        for x in range(size):
            cx, cy = min(x, size - 1 - x), min(y, size - 1 - y)
            inside = not (cx < r and cy < r and (r - cx) ** 2 + (r - cy) ** 2 > r * r)
            c = bg if inside else (0, 0, 0, 0)
            for x0, y0, x1, col in bars:
                if inside and x0 * size <= x < x1 * size and y0 * size <= y < (y0 + 0.12) * size:
                    c = col
            row += bytes(c)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def ico(path, sizes=(16, 24, 32, 48, 64, 128, 256)):
    imgs = [png(s) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(imgs))
    off = 6 + 16 * len(imgs)
    dirs = b""
    for s, d in zip(sizes, imgs):
        dirs += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(d), off)
        off += len(d)
    with open(path, "wb") as f:
        f.write(head + dirs + b"".join(imgs))


if __name__ == "__main__":
    ico(sys.argv[1] if len(sys.argv) > 1 else "icon.ico")
