"""EXT-CATALOG-01 C56. Only synthetic images and temporary files."""
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest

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
