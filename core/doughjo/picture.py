"""What the bytes of a picture are, and a picture without what does not belong to it.

Nothing here decodes a picture. A JPEG, PNG or WebP file is taken apart into the parts its format
has; one that does not come apart to its end is damaged. To take the metadata out, only parts that
are needed to show the picture are kept, so that what is not known here does not stay by mistake.
"""

import re
import zlib
from xml.parsers import expat

SUFFIXES = (".jpg", ".png", ".webp", ".svg")
MAX_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 50_000_000  # a small file can unpack to more than a browser can hold


def kind(body: bytes) -> str | None:
    if body.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "webp"
    if body[4:8] == b"ftyp" and body[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis",
                                               b"mif1", b"msf1"):
        return "heic"
    return None


def problem(body: bytes, suffix: str) -> str | None:
    """What is wrong with a file of a bundle that is named as a picture."""
    if len(body) > MAX_BYTES:
        return f"a picture has at most {MAX_BYTES // 1024 ** 2} MiB"
    if suffix == ".svg":
        return _problem_of_svg(body)
    if kind(body) != suffix[1:]:
        return f"its content is not that of a {suffix} picture"
    try:
        width, height = _size(kind(body), _parts(body))
    except (ValueError, IndexError):
        return "is damaged or cut off"
    if width * height > MAX_PIXELS:
        return f"a picture has at most {MAX_PIXELS:,} pixels, and this one {width} × {height}"
    return None


def is_whole(body: bytes) -> bool:
    """Whether a JPEG, PNG or WebP picture comes apart to its end and has an image."""
    try:
        return bool(_size(kind(body), _parts(body)))
    except (KeyError, ValueError, IndexError):
        return False


# --- the parts of a file ---------------------------------------------------------------

# In the data after a start of scan: a marker that is no stuffing, restart or filling.
_NEXT_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")


def _jpeg_parts(body: bytes) -> list:
    """``(marker, bytes)`` of each segment. What cameras put after the end is no part of it."""
    parts, at = [], 2
    while True:
        while body[at] == body[at + 1] == 0xFF:  # filling
            at += 1
        marker = body[at + 1]
        if body[at] != 0xFF or marker < 0xC0 or 0xD0 <= marker <= 0xD8:
            raise ValueError
        if marker == 0xD9:
            return parts
        length = int.from_bytes(body[at + 2:at + 4])
        end = at + 2 + length
        if length < 2 or end > len(body):
            raise ValueError
        if marker == 0xDA:
            following = _NEXT_MARKER.search(body, end)
            if not following:
                raise ValueError
            end = following.start()
        parts.append((marker, body[at:end]))
        at = end


def _png_parts(body: bytes) -> list:
    parts, at = [], 8
    while not parts or parts[-1][0] != b"IEND":
        end = at + 12 + int.from_bytes(body[at:at + 4])
        if end > len(body) or zlib.crc32(body[at + 4:end - 4]) != int.from_bytes(
                body[end - 4:end]):
            raise ValueError
        parts.append((body[at + 4:at + 8], body[at:end]))
        at = end
    return parts


def _webp_parts(body: bytes) -> list:
    parts, at, whole = [], 12, 8 + int.from_bytes(body[4:8], "little")
    if whole > len(body):
        raise ValueError
    while at < whole:
        length = int.from_bytes(body[at + 4:at + 8], "little")
        end = at + 8 + length
        if end > whole:
            raise ValueError
        odd = length % 2
        parts.append((body[at:at + 4], body[at:end] + bytes(odd)))
        at = end + odd
    return parts


def _parts(body: bytes) -> list:
    return {"jpg": _jpeg_parts, "png": _png_parts, "webp": _webp_parts}[kind(body)](body)


def _size(name: str, parts: list) -> tuple:
    """``(width, height)`` of the largest image that the parts declare."""
    def number(part, at, count, order="big"):
        return int.from_bytes(part[at:at + count], order)

    sizes, data = [], False
    for part, body in parts:
        if name == "jpg":
            data = data or part == 0xDA
            if 0xC0 <= part <= 0xCF and part not in (0xC4, 0xC8, 0xCC):
                sizes.append((number(body, 7, 2), number(body, 5, 2)))
        elif name == "png":
            data = data or part == b"IDAT"
            if part == b"IHDR":
                sizes.append((number(body, 8, 4), number(body, 12, 4)))
        else:
            data = data or part in (b"VP8 ", b"VP8L", b"ANMF")
            if part == b"VP8X":
                sizes.append((number(body, 12, 3, "little") + 1,
                              number(body, 15, 3, "little") + 1))
            elif part == b"VP8 ":
                sizes.append((number(body, 14, 2, "little") & 0x3FFF,
                              number(body, 16, 2, "little") & 0x3FFF))
            elif part == b"VP8L":
                bits = number(body, 9, 4, "little")
                sizes.append(((bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1))
    if not data or not sizes or not all(width and height for width, height in sizes):
        raise ValueError
    return max(sizes, key=lambda size: size[0] * size[1])


# --- without metadata ------------------------------------------------------------------

_OF_PNG = (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"bKGD", b"pHYs", b"acTL", b"fcTL",
           b"fdAT", b"cHRM", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"cICP")
_OF_WEBP = (b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ICCP")
_EXIF = b"Exif\0\0"


def without_metadata(body: bytes) -> bytes | None:
    """The picture with nothing but what shows it: its image, its colours and which way is up.

    ``None`` if that cannot be done, as with HEIC, an animated WebP or a damaged file.
    """
    name = kind(body)
    if name not in _CLEANED:
        return None
    try:
        parts = _parts(body)
        _size(name, parts)
        return _CLEANED[name](parts)
    except (ValueError, IndexError):
        return None


def _orientation(exif: bytes) -> int:
    """How the picture has to be turned, 1 to 8, where 1 is as it is."""
    tiff = exif.removeprefix(_EXIF)
    order = {b"II": "little", b"MM": "big"}.get(tiff[:2])
    if order is None:
        return 1

    def number(at, count):
        return int.from_bytes(tiff[at:at + count], order)

    first = number(4, 4)
    for at in range(first + 2, first + 2 + 12 * number(first, 2), 12):
        if number(at, 2) == 0x0112:
            return number(at + 8, 2) if 1 <= number(at + 8, 2) <= 8 else 1
    return 1


def _turned(exif: bytes) -> bytes:
    """EXIF that says which way is up as ``exif`` does, and nothing else; empty if it need not."""
    way = _orientation(exif)
    return b"" if way == 1 else (b"MM\0*\0\0\0\x08" b"\0\x01" b"\x01\x12\0\x03\0\0\0\x01"
                                 + bytes((0, way, 0, 0)) + bytes(4))


def _clean_jpeg(parts: list) -> bytes:
    kept = [b"\xff\xd8"]
    for marker, body in parts:
        if marker == 0xE0 and body[4:9] == b"JFIF\0" and len(body) >= 18:
            kept.append(b"\xff\xe0\0\x10" + body[4:16] + b"\0\0")  # without its thumbnail
        elif marker == 0xE1 and body[4:10] == _EXIF:
            exif = _turned(body[4:])
            if exif:
                kept.append(b"\xff\xe1" + (8 + len(exif)).to_bytes(2) + _EXIF + exif)
        elif marker < 0xE0 or (marker == 0xE2 and body[4:16] == b"ICC_PROFILE\0") or (
                marker == 0xEE and body[4:9] == b"Adobe" and len(body) == 16):
            kept.append(body)
    return b"".join(kept) + b"\xff\xd9"


def _clean_png(parts: list) -> bytes:
    kept = [b"\x89PNG\r\n\x1a\n"]
    for name, body in parts:
        exif = _turned(body[8:-4]) if name == b"eXIf" else b""
        if exif:
            kept.append(len(exif).to_bytes(4) + name + exif + zlib.crc32(name + exif).to_bytes(4))
        elif name in _OF_PNG:
            kept.append(body)
    return b"".join(kept)


def _clean_webp(parts: list) -> bytes:
    if any(name == b"ANMF" for name, _ in parts):  # each frame has parts of its own
        raise ValueError
    exif = next((_turned(body[8:]) for name, body in parts if name == b"EXIF"), b"")
    kept = []
    for name, body in parts:
        if name == b"VP8X":  # its flags say that there is EXIF, or XMP
            body = body[:8] + bytes(((body[8] & ~0x0C) | (0x08 if exif else 0),)) + body[9:]
        if name in _OF_WEBP:
            kept.append(body)
    if exif:
        kept.append(b"EXIF" + len(exif).to_bytes(4, "little") + exif)
    whole = b"WEBP" + b"".join(kept)
    return b"RIFF" + len(whole).to_bytes(4, "little") + whole


_CLEANED = {"jpg": _clean_jpeg, "png": _clean_png, "webp": _clean_webp}


# --- SVG -------------------------------------------------------------------------------

_SVG, _XHTML = "http://www.w3.org/2000/svg", "http://www.w3.org/1999/xhtml"
_ACTIVE = ("script", "foreignobject", "handler", "listener")
_LINKS = ("href", "src", "base")
# What loads something in CSS, unless it is a part of the same file. A backslash could hide it.
_LOADS = re.compile(r"""url\((?!\s*["']?\s*#)|@import|\b(image|image-set|src)\(|\\""", re.I)


class _Refused(Exception):
    pass


def _problem_of_svg(body: bytes) -> str | None:
    """Why an SVG file is none, or not one that only draws."""
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    inside, style = [], []  # the elements that are open; the text of a style element

    def refuse(what):
        raise _Refused(f"an SVG picture may not have {what}")

    def css(text):
        if _LOADS.search(text):
            refuse("a style that loads something, or a backslash in one")

    def declaration(version, encoding, standalone):
        if encoding and encoding.lower() != "utf-8":
            raise _Refused("must be UTF-8")

    def instruction(target, data):
        if target.lower() == "xml-stylesheet":
            refuse("a style sheet of its own")

    def start(name, attributes):
        space, _, local = name.rpartition(" ")
        if inside and inside[-1] == "style":  # it would part the text that is looked at
            refuse("an element inside a style")
        if not inside and (space, local) != (_SVG, "svg"):
            raise _Refused("its content is not that of a .svg picture")
        inside.append(local)
        if local.lower() in _ACTIVE or space == _XHTML:
            refuse(f"the element {local!r:.80}")
        for key, value in attributes.items():
            space, _, key = key.rpartition(" ")
            if key.lower().startswith("on"):
                refuse(f"the attribute {key!r:.80}")
            if key.lower() in _LINKS and not value.strip().startswith("#"):
                refuse(f"a reference to anything but a part of itself: {key} {value!r:.80}")
            animated = value.strip().lower().rpartition(":")[2] if key == "attributeName" else ""
            if animated in _LINKS or animated.startswith("on"):
                refuse(f"an animation of {value!r:.80}")
            if not space:
                css(value)

    def end(name):
        if inside.pop() == "style":
            css("".join(style))
            style.clear()

    def text(data):
        if inside[-1] == "style":
            style.append(data)

    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = lambda *_: refuse("a DOCTYPE or an entity")
    parser.ProcessingInstructionHandler = instruction
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = text
    try:
        body.decode("utf-8")
        parser.Parse(body, True)
    except _Refused as refused:
        return str(refused)
    except UnicodeDecodeError:
        return "must be UTF-8"
    except expat.ExpatError as error:
        return f"is not well-formed XML: {error}"
    return None
