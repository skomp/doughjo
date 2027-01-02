"""Small pictures made with nothing but the standard library, for tests and for the fixture.

``python3 -m tests.pictures`` writes those of the bundle ``with-pictures`` again. They are drawn:
nobody and nothing was photographed.
"""

import math
import struct
import zlib

from tests import ROOT


def dough(width, height, x, y):
    """The colour of a pixel: round pieces on a board."""
    across, down = (x / width * 3) % 1 - .5, (y / height * 2) % 1 - .5
    far = math.hypot(across, down * 1.1)
    if far > .4:
        return 222, 205, 178
    light = 1 - far - across * .3 - down * .4
    return tuple(min(255, int(part * light)) for part in (236, 170, 92))


def plain(width, height, x, y):
    return (200, 120, 60) if y < height / 2 else (60, 90, 160)


def _rows(width, height, paint):
    return [[paint(width, height, x, y) for x in range(width)] for y in range(height)]


# --- PNG -------------------------------------------------------------------------------

def chunk(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png(width=24, height=16, paint=plain, extra=b"") -> bytes:
    """``extra`` are chunks to put before the image."""
    rows = b"".join(b"\0" + bytes(part for pixel in row for part in pixel)
                    for row in _rows(width, height, paint))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + extra + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


# --- JPEG ------------------------------------------------------------------------------

_ZIGZAG = sorted(range(64), key=lambda i: (i // 8 + i % 8, (i // 8 if (i // 8 + i % 8) % 2
                                                          else i % 8)))
# One code of eight bits for each length of a DC value, and one of eight or nine for each pair of
# a run of zeros and a length: larger than it need be, and simple.
_DC = {size: (size, 8) for size in range(12)}
_PAIRS = [0x00, 0xF0, *(run << 4 | size for run in range(16) for size in range(1, 11))]
_AC = {pair: (number, 8) if number < 90 else (number + 90, 9)
       for number, pair in enumerate(_PAIRS)}
_COSINES = [[math.cos((2 * x + 1) * u * math.pi / 16) * (math.sqrt(.5) if u == 0 else 1) / 2
             for x in range(8)] for u in range(8)]


def segment(marker: int, data: bytes) -> bytes:
    return struct.pack(">BBH", 0xFF, marker, len(data) + 2) + data


def jpeg(width=24, height=16, paint=plain, extra=b"", step=6, trailer=b"") -> bytes:
    """``extra`` are segments to put before the image, and ``trailer`` is what follows its end."""
    rows, bits, before = _rows(width, height, paint), [], [0, 0, 0]

    def put(code, size):
        if size:
            bits.append(f"{code:0{size}b}")

    def value(number):
        size = abs(number).bit_length()
        return size, number if number > 0 else number + (1 << size) - 1

    for top in range(0, height, 8):
        for left in range(0, width, 8):
            block = [[rows[min(top + y, height - 1)][min(left + x, width - 1)]
                      for x in range(8)] for y in range(8)]
            for part, (red, green, blue, zero) in enumerate((
                    (.299, .587, .114, 128), (-.1687, -.3313, .5, 0), (.5, -.4187, -.0813, 0))):
                level = [[r * red + g * green + b * blue - zero for r, g, b in row]
                         for row in block]
                half = [[sum(map(float.__mul__, row, wave)) for wave in _COSINES] for row in level]
                flat = [round(sum(half[y][u] * _COSINES[v][y] for y in range(8)) / step)
                        for v in range(8) for u in range(8)]
                flat = [flat[i] for i in _ZIGZAG]
                size, rest = value(flat[0] - before[part])
                before[part] = flat[0]
                put(*_DC[size]), put(rest, size)
                zeros, last = 0, max((i for i in range(1, 64) if flat[i]), default=0)
                for number in flat[1:last + 1]:
                    if number == 0:
                        zeros += 1
                        continue
                    while zeros > 15:
                        put(*_AC[0xF0])
                        zeros -= 16
                    size, rest = value(number)
                    put(*_AC[zeros << 4 | size]), put(rest, size)
                    zeros = 0
                if last < 63:
                    put(*_AC[0x00])
    stream = "".join(bits)
    stream += "1" * (-len(stream) % 8)
    data = int(stream, 2).to_bytes(len(stream) // 8).replace(b"\xff", b"\xff\0")

    def table(kind, codes):
        counts = [sum(size == length for _, size in codes.values()) for length in range(1, 17)]
        return segment(0xC4, bytes((kind, *counts, *codes)))

    return (b"\xff\xd8" + segment(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0") + extra
            + segment(0xDB, bytes((0, *[step] * 64)))
            + segment(0xC0, struct.pack(">BHHB", 8, height, width, 3) + b"\1\x11\0\2\x11\0\3\x11\0")
            + table(0, _DC) + table(0x10, _AC)
            + segment(0xDA, b"\3\1\0\2\0\3\0\0\x3f\0") + data + b"\xff\xd9" + trailer)


# --- WebP ------------------------------------------------------------------------------

def webp(width=24, height=16, colour=(200, 120, 60), parts=(), flags=0) -> bytes:
    """One colour. With ``parts``, more chunks as ``(name, data)``, it has the extended form."""
    bits, at = 0, 0

    def put(value, size):
        nonlocal bits, at
        bits |= value << at
        at += size

    red, green, blue = colour
    put(0x2F, 8), put(width - 1, 14), put(height - 1, 14), put(0, 4)  # no alpha, version 0
    put(0, 3)  # no transform, no colour cache, one group of codes
    for symbol in (green, red, blue, 255, 0):  # each code has one symbol, and so no bits
        put(1, 1), put(0, 1), put(1, 1), put(symbol, 8)
    image = (b"VP8L", bits.to_bytes((at + 7) // 8, "little"))
    chunks = [image]
    if parts:
        canvas = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
        chunks = [(b"VP8X", bytes((flags, 0, 0, 0)) + canvas), image, *parts]
    body = b"WEBP" + b"".join(name + len(data).to_bytes(4, "little") + data + bytes(len(data) % 2)
                              for name, data in chunks)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


# --- SVG and metadata ------------------------------------------------------------------

def svg(inside="<circle cx='5' cy='5' r='4'/>", top="", attributes="") -> bytes:
    return (f"{top}<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' {attributes}>"
            f"{inside}</svg>").encode("utf-8")


SECRET = b"GPS 48.1 N SECRET-PLACE"


def exif(way=6, order="II") -> bytes:
    """EXIF with a place, a camera, and which way is up."""
    sign = "<" if order == "II" else ">"
    return (order.encode() + struct.pack(f"{sign}HIH", 42, 8, 2)
            + struct.pack(f"{sign}HHII", 0x010F, 2, len(SECRET), 38)
            + struct.pack(f"{sign}HHIHH", 0x0112, 3, 1, way, 0) + bytes(4) + SECRET)


_FOLD = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 160">
  <rect width="320" height="160" fill="#f3e6cf"/>
  <path d="M40 110 Q100 50 160 110 T280 110" fill="none" stroke="#a05a1c" stroke-width="14"
    stroke-linecap="round"/>
  <path d="M160 30 v40 m-12 -14 l12 14 l12 -14" fill="none" stroke="#33261a" stroke-width="5"/>
</svg>
"""


def write() -> None:
    target = ROOT / "tests/fixtures/bundles/with-pictures/images"
    target.mkdir(exist_ok=True)
    for name, body in (("baked.jpg", jpeg(360, 200, dough)), ("crumb.png", png(120, 60, dough)),
                       ("fold.svg", _FOLD), ("hot.webp", webp(96, 48))):
        (target / name).write_bytes(body)


if __name__ == "__main__":
    write()
