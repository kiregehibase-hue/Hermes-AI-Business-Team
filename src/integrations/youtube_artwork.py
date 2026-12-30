"""Locally generated original thumbnail graphics. No external imagery."""
import hashlib
import struct
import textwrap
import zlib
from math import isqrt

_GLYPHS = dict(zip(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789?-",
    ("0E11111F111111 1E11111E11111E 0F10101010100F 1E11111111111E "
     "1F10101E10101F 1F10101E101010 0F10101711110F 1111111F111111 "
     "1F04040404041F 0702020212120C 11121418141211 1010101010101F "
     "111B1515111111 11191915131311 0E11111111110E 1E11111E101010 "
     "0E11111115120D 1E11111E141211 0F10100E01011E 1F040404040404 "
     "1111111111110E 11111111110A04 11111115151B11 11110A040A1111 "
     "11110A04040404 1F01020408101F 0E11131519110E 040C040404040E "
     "0E11010204081F 1E01010601011E 02060A121F0202 1F10101E01011E "
     "0E10101E11110E 1F010204080808 0E11110E11110E 0E11110F01011E "
     "0E110102040004 0000001F000000").split()
))

def render_thumbnail(title, identity):
    """Return deterministic PNG bytes and the headline actually rendered."""
    if not isinstance(title, str) or not title.strip() or not isinstance(identity, str):
        raise ValueError("A title and artwork identity are required.")
    headline = " ".join("".join(c if c in _GLYPHS else " " for c in title.upper()).split())
    if not headline:
        raise ValueError("The title has no supported headline characters.")
    lines = textwrap.wrap(headline, width=12, break_long_words=True)[:3]
    width, height = 1280, 720
    seed = hashlib.sha256(identity.encode("utf-8")).digest()
    accent = (70 + seed[0] % 100, 145 + seed[1] % 90, 125 + seed[2] % 100)
    pixels = bytearray(width * height * 3)

    def rect(x, y, w, h, color):
        left, right = max(0, x), min(width, x + w)
        if left >= right:
            return
        row = bytes(color) * (right - left)
        for yy in range(max(0, y), min(height, y + h)):
            start = (yy * width + left) * 3
            pixels[start:start + len(row)] = row

    def circle(cx, cy, radius, color):
        for dy in range(-radius, radius + 1):
            dx = isqrt(radius * radius - dy * dy)
            rect(cx - dx, cy + dy, 2 * dx + 1, 1, color)

    for y in range(height):
        rect(0, y, width, 1, (12 + y // 55, 23 + y // 35, 39 + y // 28))
    for x in range(0, width, 48):
        rect(x, 0, 1, height, (28, 47, 65))
    for y in range(0, height, 48):
        rect(0, y, width, 1, (28, 47, 65))
    cx, cy = 1000, 350 + seed[3] % 35
    for radius, color in ((235, (39, 63, 80)), (224, accent),
                          (210, (16, 32, 48)), (168, (44, 71, 88)),
                          (155, accent), (139, (20, 40, 57)),
                          (82, accent), (64, (27, 48, 65))):
        circle(cx, cy, radius, color)
    for i in range(7):
        rect(770 + i * 55, 650, 30, 5 + seed[4 + i] % 18, accent)
    rect(50, 90, 8, 500, accent)
    scale = min(7, 680 // max(1, max(map(len, lines)) * 6))
    for line_no, line in enumerate(lines):
        for char_no, char in enumerate(line):
            glyph = _GLYPHS.get(char)
            if glyph is None:
                continue
            for row in range(7):
                bits = int(glyph[row * 2:row * 2 + 2], 16)
                for col in range(5):
                    if bits & (1 << (4 - col)):
                        rect(82 + char_no * 6 * scale + col * scale,
                             175 + line_no * 9 * scale + row * scale,
                             scale, scale, (246, 248, 250))

    def chunk(kind, data):
        return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data) & 0xffffffff)

    stride = width * 3
    raw = b"".join(b"\x00" + pixels[y * stride:(y + 1) * stride] for y in range(height))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    return png, "\n".join(lines)
