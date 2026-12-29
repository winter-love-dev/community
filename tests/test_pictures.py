"""EXT-CATALOG-01 C56. Use the published theme's actual metadata and images offline."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bot
import pictures


class Pictures(unittest.TestCase):
    def test_author_and_published_image_descriptions(self):
        # Shared with AWC's EXT-CATALOG-01 C56 acceptance cases.
        cases = json.loads((ROOT / "tests/data/image_alt.json").read_text(encoding="utf-8"))
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(case=case["case"]):
                row = dict(self.meta["images"][0], alt=case["alt"])
                published = dict(self.row, images=[dict(self.row["images"][0], alt=case["alt"])])
                if case["result"] == "pass":
                    pictures.check_alt(case["alt"])
                    pictures.validate(self.repo, published)
                else:
                    read = Mock()
                    with self.assertRaisesRegex(ValueError, "^image_alt$"):
                        pictures.collect(self.repo, self.release, [row], read)
                    read.assert_not_called()
                    with self.assertRaisesRegex(ValueError, "^image_alt$"):
                        pictures.validate(self.repo, published)

    def setUp(self):
        theme = ROOT / "official/themes"
        self.directory = theme / "themes/santa/images"
        self.meta = json.loads((theme / "aop-extension.json").read_text())[0]
        self.catalog = bot.Bot(Mock(), str(ROOT), "1.0.0", 1, ["winter-love-dev"], [])
        self.entry = self.catalog.entry("santa")
        self.repo = self.entry["repo"]
        self.row = next(r for r in self.entry["releases"] if r["version"] == "1.0.0")
        self.release = dict(tag="santa-v1.0.0", assets={s["url"].split("/")[-1]: s["url"] for s in self.row["images"]})

    def read(self, url, limit):
        self.assertEqual(limit, pictures.MAX_BYTES + 1)
        return (self.directory / url.split("/")[-1]).read_bytes()[:limit]

    def record(self, version, **values):
        report = dict(self.row, version=version, ok=True, complete=True)
        report.pop("images")
        report.update(values)
        self.catalog.record(self.repo, self.meta, report, self.row["url"].replace("1.0.0", version))
        return next(r for r in self.entry["releases"] if r["version"] == version)

    def test_recollection_recheck_replace_remove(self):
        original = pictures.collect(self.repo, self.release, self.meta["images"], self.read)
        self.assertEqual(original, self.row["images"])
        self.assertEqual(len(original), 2)
        self.assertEqual(self.record("1.0.0", images=original)["images"], original)
        same = self.record("1.0.0")
        self.assertEqual(same["images"], original)
        self.assertEqual(len(same["checked_with"]), len(set(same["checked_with"])))
        newer = self.record("1.1.0", images=[dict(original[1], url=original[1]["url"].replace("1.0.0", "1.1.0"))])
        self.assertEqual([p["alt"] for p in newer["images"]], [original[1]["alt"]])
        self.assertEqual(self.record("1.2.0", images=[])["images"], [])
        self.assertNotIn("images", self.record("1.3.0"))
        self.assertEqual(self.entry["releases"][0]["images"], original)

    def test_no_foreign_download_or_malformed_caption(self):
        read = Mock()
        row = self.meta["images"][0]
        for rows in ([row] * 7, [dict(row, file="../x.jpg")], [dict(row, alt="a\nb")],
                     [dict(row, alt="x" * 201)], [dict(row, url="other")], [None], None):
            with self.assertRaises(ValueError):
                pictures.collect(self.repo, self.release, rows, read)
        self.release["assets"][row["file"]] = "https://example.org/shot.jpg"
        with self.assertRaises(ValueError):
            pictures.collect(self.repo, self.release, [row], read)
        read.assert_not_called()

    def test_real_decode_and_limits(self):
        jpeg = (self.directory / self.meta["images"][0]["file"]).read_bytes()
        for data, name in ((jpeg, "image.png"), (b"corrupt", "a.jpg"), (jpeg[:-1000], "a.jpg"),
                           (b"x" * (pictures.MAX_BYTES + 1), "a.jpg")):
            with self.assertRaises(ValueError):
                pictures.dimensions(data, name)

    def test_publish_checks_same_release_and_shape_without_decoding(self):
        shot = self.row["images"][0]
        pictures.validate(self.repo, self.row)
        for change in (dict(size=True), dict(width=4097), dict(sha256="x" * 64),
                       dict(url=shot["url"].replace("1.0.0", "1.9.0")), dict(alt="bad\r")):
            with self.assertRaises(ValueError):
                pictures.validate(self.repo, dict(self.row, images=[dict(shot, **change)]))
