"""EXT-CATALOG-01 C56. Only synthetic images and temporary files."""
from contextlib import redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zlib import crc32

from PIL import Image, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pictures
import screenshot


class Screenshot(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "private.png"
        self.public = self.source.with_name("detail.png")
        private = PngImagePlugin.PngInfo()
        private.add_itxt("Comment", "sample private text")
        im = Image.new("RGBA", (23, 14), (23, 47, 16, 255))
        im.putpixel((20, 0), (12, 34, 56, 0))
        im.save(self.source, pnginfo=private)
        self.original = self.source.read_bytes()

    def prepare(self, **kwargs):
        return screenshot.prepare(self.source, self.public, "Dark", **kwargs)

    def test_jpeg_requires_framed_headers_across_progressive_scans(self):
        frame = Image.linear_gradient("L").resize((80, 48))
        for mode, options in (("RGB", {}), ("L", {"progressive": True}),
                              ("RGB", {"progressive": True, "restart_marker_blocks": 1}), ("CMYK", {})):
            out = BytesIO()
            frame.convert(mode).save(out, format="JPEG", **options)
            data = out.getvalue()
            with self.subTest(mode=mode, options=options):
                self.assertEqual(pictures.dimensions(data, "preview.jpg"), frame.size)
        out = BytesIO()
        frame.convert("RGB").save(out, format="JPEG", progressive=True)
        data = out.getvalue()
        after_jfif = 4 + int.from_bytes(data[4:6], "big")
        last_scan = data.rindex(b"\xff\xda")
        self.assertGreater(last_scan, data.index(b"\xff\xda"))
        private = b"/home/fixture-person/source"
        for insert, extra in ((after_jfif, private), (last_scan, b"\xff\x01" + private)):
            with self.subTest(insert=insert), self.assertRaises(ValueError):
                pictures.dimensions(data[:insert] + extra + data[insert:], "preview.jpg")
        for marker in (0, 1, 2, 0xc8, 0xd0, 0xd8, 0xf0, 0xfd):
            extra = bytes((0xff, marker)) + (len(private) + 2).to_bytes(2, "big") + private
            with self.subTest(marker=marker):
                self.assertFalse(pictures.clean_jpeg(data[:after_jfif] + extra + data[after_jfif:]))
        # A legal fill byte between segments is not a private payload.
        self.assertTrue(pictures.clean_jpeg(data[:after_jfif] + b"\xff" + data[after_jfif:]))

    def test_png_numeric_fields_have_exact_lengths(self):
        def insert(data, offset, kind, body):
            chunk = len(body).to_bytes(4, "big") + kind + body + crc32(kind + body).to_bytes(4, "big")
            return data[:offset] + chunk + data[offset:]

        out = BytesIO()
        Image.new("RGB", (16, 12), "green").save(out, "PNG")
        rgb = out.getvalue()
        private = b"/home/fixture-person/source"
        for kind, body in ((b"gAMA", b"\x00\x00\xb1\x8f"), (b"cHRM", bytes(32)), (b"pHYs", bytes(9)),
                           (b"sRGB", bytes(1)), (b"sBIT", b"\x08" * 3), (b"bKGD", bytes(6)), (b"tRNS", bytes(6))):
            with self.subTest(kind=kind):
                self.assertEqual(pictures.dimensions(insert(rgb, 33, kind, body), "view.png"), (16, 12))
                with self.assertRaises(ValueError):
                    pictures.dimensions(insert(rgb, 33, kind, body + private), "view.png")
                self.assertFalse(pictures.clean_png(insert(rgb, 33, kind, body[:-1])))
        self.assertFalse(pictures.clean_png(insert(rgb, 33, b"hIST", private)))
        self.assertFalse(pictures.clean_png(insert(rgb, 33, b"PLTE", b"1234")))
        self.assertFalse(pictures.clean_png(insert(rgb, 33, b"sRGB", b"\x05")))
        self.assertFalse(pictures.clean_png(insert(rgb, 33, b"pHYs", bytes(8) + b"\x02")))
        tagged = insert(rgb, 33, b"sRGB", bytes(1))
        self.assertFalse(pictures.clean_png(insert(tagged, 33, b"sRGB", bytes(1))))
        palette = Image.new("P", (16, 12))
        palette.putpalette([0, 0, 0, 255, 255, 255])
        stream = BytesIO()
        palette.save(stream, "PNG", bits=1)
        indexed = stream.getvalue()
        after_palette = indexed.index(b"IDAT") - 4
        for kind, body in ((b"hIST", bytes(4)), (b"tRNS", b"\x00\xff"), (b"bKGD", b"\x01")):
            with self.subTest(kind=kind):
                valid = insert(indexed, after_palette, kind, body)
                self.assertEqual(pictures.dimensions(valid, "view.png"), (16, 12))
                self.assertFalse(pictures.clean_png(insert(indexed, after_palette, kind, body + private)))

    def test_original_asset_cannot_retain_private_profiles_chunks_or_a_second_payload(self):
        secret = b"/home/fixture-person/draft.png?token=fixture"
        pixels = Image.new("RGB", (19, 15), "navy")

        def encoded(fmt, **kwargs):
            out = BytesIO()
            pixels.save(out, format=fmt, **kwargs)
            return out.getvalue()

        extra = PngImagePlugin.PngInfo()
        extra.add(b"prIV", secret)
        for fmt, name in (("PNG", "sample.png"), ("JPEG", "sample.jpg")):
            safe = encoded(fmt)
            self.assertEqual(pictures.dimensions(safe, name), pixels.size)
            unsafe = [encoded(fmt, icc_profile=secret), safe + secret, safe + secret + safe]
            if fmt == "PNG":
                unsafe.append(encoded(fmt, pnginfo=extra))
            else:
                self.assertEqual(pictures.dimensions(encoded(fmt, progressive=True), name), pixels.size)
                unsafe.append(safe[:2] + b"\xff\xec" + (len(secret) + 2).to_bytes(2, "big") + secret + safe[2:])
            tag = "demo-v1.0.0"
            url = f"https://github.com/sample/panel/releases/download/{tag}/{name}"
            release = dict(tag=tag, assets={name: url})
            for index, payload in enumerate(unsafe):
                with self.subTest(fmt=fmt, index=index), self.assertRaisesRegex(ValueError, "^image_metadata$"):
                    pictures.collect("sample/panel", release, [dict(file=name, alt="Example")],
                                     lambda location, limit: payload)

    def test_private_file_errors_do_not_reveal_paths(self):
        absent = self.source.parent / "fixture-person" / "auth-token.png"
        with redirect_stderr(StringIO()) as output, patch.object(
                sys, "argv", ["screenshot.py", str(absent), str(self.public), "--alt", "Example", "--confirm-rights"]):
            with self.assertRaises(SystemExit) as stopped:
                screenshot.main()
            self.assertEqual(stopped.exception.code, 2)
        self.assertNotIn("fixture-person", output.getvalue())
        self.assertNotIn("auth-token", output.getvalue())
        self.assertFalse(self.public.exists())

    def test_metadata_removed_hidden_pixels_dropped_and_solid_cover(self):
        listing = self.prepare(rights=True, hide=[(0, 1, 8, 9)], excluded="wallpaper")
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(listing, {"file": "detail.png",
                                  "alt": "Dark · Personal media example · Excluded (wallpaper)"})
        data = self.public.read_bytes()
        self.assertNotIn(b"private", data)
        with Image.open(BytesIO(data)) as image:
            self.assertEqual(image.info, {})
            self.assertEqual(image.mode, "RGB")
            self.assertEqual(image.getpixel((0, 1)), (0, 0, 0))
            self.assertEqual(image.getpixel((7, 8)), (0, 0, 0))
            self.assertEqual(image.getpixel((8, 9)), (23, 47, 16))
            self.assertEqual(image.getpixel((20, 0)), (255, 255, 255))
        self.assertEqual(pictures.dimensions(data, self.public.name), (23, 14))
        with self.assertRaises(FileExistsError):
            self.prepare(rights=True)
        self.assertEqual(self.public.read_bytes(), data)

    def test_scanner_rejects_attached_text_or_location(self):
        with self.assertRaisesRegex(ValueError, "image_metadata"):
            pictures.dimensions(self.original, self.source.name)
        exif = Image.Exif()
        exif[270] = "sample private text"
        exif[34853] = {1: "N", 2: (1.0, 2.0, 3.0)}
        with Image.new("RGB", (24, 14)) as image:
            image.save(self.source, format="JPEG", exif=exif)
        with self.assertRaisesRegex(ValueError, "image_metadata"):
            pictures.dimensions(self.source.read_bytes(), "test.jpg")
        self.prepare(rights=True, lang="ko", excluded="배경 사진")
        self.assertEqual(pictures.dimensions(self.public.read_bytes(), self.public.name), (24, 14))

    def test_confirmation_caption_and_mask_bounds(self):
        for case in [dict(rights=False), dict(rights=True, hide=[(0, 0, 24, 2)]),
                     dict(rights=True, hide=[(-1, 3, 6, 8)]), dict(rights=True, hide=[(1, 5, 1, 7)]),
                     dict(rights=True, excluded="x" * 190), dict(rights=True, excluded="a\nb")]:
            with self.subTest(options=case), self.assertRaises(ValueError):
                self.prepare(**case)
            self.assertFalse(self.public.exists())
        caption = self.prepare(rights=True, lang="ko", excluded="배경 사진")["alt"]
        self.assertIn("개인 미디어", caption)
        self.assertIn("배경 사진", caption)
        self.assertIn("미포함", caption)
