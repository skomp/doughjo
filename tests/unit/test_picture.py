"""What the bytes of a picture are, with files that lie, are cut off or carry more than an image."""

import unittest

from doughjo import picture
from tests import pictures as made
from tests.pictures import SECRET, chunk, exif, jpeg, png, segment, svg, webp

KINDS = {".jpg": jpeg, ".png": png, ".webp": webp, ".svg": svg}


class ProblemTest(unittest.TestCase):
    def assertProblem(self, needle, body, suffix):
        said = picture.problem(body, suffix)
        self.assertIsNotNone(said, body[:200])
        self.assertIn(needle, said)

    def test_each_kind_is_taken(self):
        for suffix, make in KINDS.items():
            self.assertIsNone(picture.problem(make(), suffix))
        self.assertIsNone(picture.problem(webp(parts=[(b"EXIF", exif())], flags=8), ".webp"))

    def test_a_file_is_what_its_name_says(self):
        for suffix in KINDS:
            for other, make in KINDS.items():
                if other != suffix:
                    with self.subTest(suffix=suffix, other=other):
                        self.assertIsNotNone(picture.problem(make(), suffix))
            for body in (b"", b"GIF89a", b"<html><script>alert(1)</script></html>"):
                with self.subTest(suffix=suffix, body=body):
                    self.assertIsNotNone(picture.problem(body, suffix))

    def test_a_file_that_is_cut_off_anywhere(self):
        for suffix, make in (*list(KINDS.items())[:3],
                             (".webp", lambda: webp(parts=[(b"XMP ", b"abc")]))):
            body = make()
            for end in range(len(body)):
                self.assertIsNotNone(picture.problem(body[:end], suffix), (suffix, end))

    def test_damaged(self):
        body = bytearray(png())
        body[45] ^= 1  # inside the image data
        self.assertProblem("damaged", bytes(body), ".png")
        self.assertProblem("damaged", b"\x89PNG\r\n\x1a\n" + chunk(b"IEND", b""), ".png")
        self.assertProblem("damaged", png().replace(
            png()[8:33], chunk(b"IHDR", bytes(8) + b"\x08\2\0\0\0")), ".png")
        self.assertProblem("damaged", b"\xff\xd8\xff\xd9", ".jpg")
        self.assertProblem("damaged", b"\xff\xd8\xff\x01\xff\xd9", ".jpg")
        self.assertProblem("damaged", b"\xff\xd8\xff\xe1\0\1\xff\xd9", ".jpg")

    def test_huge(self):
        header = chunk(b"IHDR", (50_000).to_bytes(4) * 2 + b"\x08\2\0\0\0")
        small = png()
        self.assertProblem("50000 × 50000", small.replace(small[8:33], header), ".png")
        self.assertIsNone(picture.problem(webp(7000, 7000), ".webp"))
        self.assertProblem("pixels", webp(16384, 16384), ".webp")
        canvas = webp(parts=[(b"XMP ", b"a")]).replace(b"\x17\0\0\x0f\0\0", b"\xff" * 6)
        self.assertProblem("pixels", canvas, ".webp")
        self.assertIsNone(picture.problem(
            png(extra=chunk(b"tEXt", bytes(picture.MAX_BYTES - len(small) - 12))), ".png"))
        for suffix, body in ((".png", png(extra=chunk(b"tEXt", bytes(picture.MAX_BYTES)))),
                             (".svg", svg(" " * picture.MAX_BYTES))):
            self.assertProblem("2 MiB", body, suffix)


class SvgTest(unittest.TestCase):
    def assertRefused(self, *bodies):
        for body in bodies:
            with self.subTest(body=body):
                self.assertIsNotNone(picture.problem(body, ".svg"))

    def test_what_only_draws(self):
        for body in (
                svg("<defs><linearGradient id='a'/></defs><rect fill='url(#a)'/>"
                    "<rect style='fill: url( \"#a\" )'/><use href='#a'/>"),
                svg("<style>@media (prefers-color-scheme: dark) { a { fill: red } }</style>"),
                svg("<style><![CDATA[ .a > .b { fill: red } ]]></style>"),
                svg("<use xlink:href='#a'/>", attributes="xmlns:xlink='http://www.w3.org/1999/xlink'"),
                svg("<filter><feTurbulence><animate attributeName='baseFrequency' to='1'/>"
                    "</feTurbulence></filter>"),
                svg("<text>url(https://a.b) onload script</text>"),
                svg(top="<?xml version='1.0' encoding='UTF-8'?>\n<!-- made by hand -->\n")):
            with self.subTest(body=body):
                self.assertIsNone(picture.problem(body, ".svg"))

    def test_scripts(self):
        self.assertRefused(
            svg("<script>alert(1)</script>"), svg("<g><script href='#a'/></g>"),
            svg("<s:script xmlns:s='http://www.w3.org/2000/svg'>1</s:script>"),
            svg("<h:script xmlns:h='http://www.w3.org/1999/xhtml'>1</h:script>"),
            svg(attributes="onload='alert(1)'"), svg("<rect onClick='x'/>"),
            svg("<a href='javascript:alert(1)'><text>x</text></a>"),
            svg("<a href=' &#x6A;avascript:alert(1)'><text>x</text></a>"),
            svg("<set attributeName='onload' to='alert(1)'/>"),
            svg("<foreignObject><p>x</p></foreignObject>"), svg("<handler/>"))

    def test_references_to_anything_outside(self):
        link = "xmlns:xlink='http://www.w3.org/1999/xlink'"
        self.assertRefused(
            svg("<image href='https://a.b/c.png'/>"), svg("<image href='//a.b/c.png'/>"),
            svg("<image xlink:href='c.png'/>", attributes=link), svg("<image href=''/>"),
            svg("<use href='other.svg#a'/>"), svg("<image href='data:image/png;base64,AA'/>"),
            svg("<image href='file:///etc/passwd'/>"),
            svg("<h:img src='https://a.b/c.png' xmlns:h='http://www.w3.org/1999/xhtml'/>"),
            svg("<h:img srcset='https://a.b/c.png' xmlns:h='http://www.w3.org/1999/xhtml'/>"),
            svg("<rect fill='url(https://a.b/c#d)'/>"), svg("<rect style='fill:URL( \"c.svg#d\")'/>"),
            svg("<style>@import 'https://a.b/c.css';</style>"),
            svg("<style>a { fill: url(&#x68;ttps://a.b) }</style>"),
            svg("<style>a { mask: image-set('https://a.b' 1x) }</style>"),
            svg(r"<style>a { fill: \75rl(https://a.b) }</style>"),
            svg("<style>@im<style/>port 'https://a.b/c.css';</style>"),
            svg("<style>@im<g>x</g>port 'https://a.b/c.css';</style>"),
            svg("<style>@im<!-- -->port 'https://a.b/c.css';</style>"),
            svg("<image><set attributeName='href' to='https://a.b/c.png'/></image>"),
            svg("<image><set attributeName='xlink:href' to='https://a.b'/></image>", attributes=link),
            svg(attributes="xml:base='https://a.b/'"),
            svg(top="<?xml-stylesheet href='https://a.b/c.css'?>"))

    def test_a_doctype_an_entity_and_what_is_no_svg(self):
        self.assertRefused(
            svg(top="<!DOCTYPE svg>"),
            svg("&a;", top="<!DOCTYPE svg [<!ENTITY a 'b'>]>"),
            svg("&a;", top="<!DOCTYPE svg [<!ENTITY a SYSTEM 'file:///etc/passwd'>]>"),
            b"<svg viewBox='0 0 1 1'/>", b"<html xmlns='http://www.w3.org/1999/xhtml'/>",
            svg()[:-3], svg("<g>"), svg() + b"<script/>", b"\xff\xfe<\0", svg("\x00"),
            svg(top="<?xml version='1.0' encoding='iso-8859-1'?>"), svg().replace(b"circle", b"\xe4"))


class WithoutMetadataTest(unittest.TestCase):
    def test_nothing_is_left_of_a_place_and_the_picture_stays_the_way_up(self):
        for order in ("II", "MM"):
            secret, turned = exif(6, order), picture._turned(exif(6))
            app1 = segment(0xE1, b"Exif\0\0" + secret)
            for name, body, clean in (
                    ("jpg", jpeg(extra=app1 + segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + SECRET)
                                 + segment(0xFE, SECRET) + segment(0xED, SECRET)
                                 + segment(0xE2, b"MPF\0" + SECRET), trailer=jpeg(extra=app1)),
                     jpeg(extra=segment(0xE1, b"Exif\0\0" + turned))),
                    ("png", png(extra=chunk(b"eXIf", secret) + chunk(b"tEXt", b"a\0" + SECRET)
                                + chunk(b"iTXt", SECRET) + chunk(b"tIME", bytes(7))
                                + chunk(b"prVt", SECRET)) + SECRET,
                     png(extra=chunk(b"eXIf", turned))),
                    ("webp", webp(parts=[(b"EXIF", secret), (b"XMP ", SECRET), (b"ABCD", SECRET)],
                                  flags=0x0C) + SECRET,
                     webp(parts=[(b"EXIF", turned)], flags=0x08))):
                with self.subTest(order=order, name=name):
                    self.assertIn(SECRET, body)
                    self.assertEqual(picture.without_metadata(body), clean)
                    self.assertNotIn(SECRET, clean)
                    self.assertEqual(picture._orientation(turned), 6)

    def test_what_has_no_metadata_stays_as_it_is(self):
        colours = segment(0xE2, b"ICC_PROFILE\0\1\1abc") + segment(0xEE, b"Adobe" + bytes(7))
        for body in (jpeg(), jpeg(extra=colours), png(), png(extra=chunk(b"sRGB", b"\0")), webp()):
            self.assertEqual(picture.without_metadata(body), body)

    def test_a_thumbnail_may_show_more_than_the_picture(self):
        small = segment(0xE0, b"JFIF\0\1\1\0\0\1\0\1\1\1abc")
        body = jpeg().replace(segment(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0"), small)
        self.assertIn(b"abc", body)
        self.assertEqual(picture.without_metadata(body), jpeg())
        self.assertEqual(picture.without_metadata(
            jpeg(extra=segment(0xE0, b"JFXX\0\x10" + SECRET))), jpeg())

    def test_an_orientation_that_is_damaged(self):
        for way in (0, 1, 9, 65535):
            self.assertEqual(picture.without_metadata(
                jpeg(extra=segment(0xE1, b"Exif\0\0" + exif(way)))), jpeg())
        for body in (b"", b"II", b"II*\0\xff\xff\xff\xff", b"MM\0*\0\0\0\x08\xff\xff", b"XX" * 9):
            self.assertEqual(picture.without_metadata(
                jpeg(extra=segment(0xE1, b"Exif\0\0" + body))), jpeg())

    def test_what_cannot_be_cleaned(self):
        for body in (b"\0\0\0\x18ftypheic" + bytes(20), b"GIF89a", b"", svg(), jpeg()[:-2],
                     png()[:-1], webp()[:-1], webp(parts=[(b"ANMF", bytes(16) + SECRET)], flags=2)):
            self.assertIsNone(picture.without_metadata(body))


class FixtureTest(unittest.TestCase):
    def test_the_pictures_of_the_fixture_are_the_drawn_ones(self):
        images = made.ROOT / "tests/fixtures/bundles/with-pictures/images"
        self.assertEqual((images / "crumb.png").read_bytes()[:33], png(120, 60)[:33])
        self.assertEqual((images / "hot.webp").read_bytes(), webp(96, 48))
        for path in images.iterdir():
            self.assertIsNone(picture.problem(path.read_bytes(), path.suffix), path)
