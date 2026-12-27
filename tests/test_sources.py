"""EXT-CATALOG-01 C14 C20. Discover only trusted source roots."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bot


class Sources(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((ROOT / "config.json").read_text())
        self.official, = self.config["catalog_sources"]
        self.api = bot.GitHub(sources=self.config["catalog_sources"])
        self.api.get = Mock(side_effect=self.get)
        self.bot = bot.Bot(self.api, str(ROOT), "1.0.0", 0, self.config["official_owners"], [])

    def get(self, url, raw=False):
        if not raw:
            return {"items": [{"full_name": "author/sample"}, {"full_name": self.official}]}
        if "/author/sample/" in url:
            return b'{"id":"sample","folder":"official/automation","_source":"../bad"}'
        path = ROOT / url.split("/HEAD/")[1]
        return path.read_bytes() if path.is_file() else None

    def test_root_metadata_does_not_name_a_build_directory(self):
        row, = self.bot.metadata("author/sample")
        self.assertEqual(row["id"], "sample")
        self.assertEqual(row.directory(ROOT), str(ROOT))
        self.api.get.assert_called_once_with(
            "https://raw.githubusercontent.com/author/sample/HEAD/aop-extension.json", raw=True)

    def test_official_repo_needs_no_topic_and_is_not_scanned_twice(self):
        self.assertEqual(self.api.topic_repos(), ["author/sample", self.official])
        self.api.get = Mock(return_value={"items": []})
        self.assertEqual(self.api.topic_repos(), [self.official])

    def test_official_sources_match_the_build_root(self):
        rows = self.bot.metadata(self.official)
        expected = dict(operator="official/automation", santa="official/themes",
                        **{"preset-awc": "official/extensions"})
        self.assertEqual(len(rows), len({row["id"] for row in rows}))
        for ident, folder in expected.items():
            row, = [row for row in rows if row["id"] == ident]
            self.assertEqual(Path(row.directory(ROOT)), ROOT / folder)
            self.assertTrue((ROOT / folder / "aop-extension.json").is_file())

    def test_each_official_runner_has_build_instructions_before_tagging(self):
        root = ROOT / "official/extensions"
        sources = self.bot.metadata(self.official)
        adapters = [item for item in sources if item["kind"] == "runner_adapter"]
        built = set()
        for path in (root / "extensions/runners").glob("*/release.json"):
            row = json.loads(path.read_text())
            key = row["id"]
            with self.subTest(adapter=key):
                self.assertNotIn(key, built)
                built.add(key)
                matching = [item for item in adapters if item["id"] == key]
                self.assertEqual(len(matching), 1, f"missing or repeated build entry for {key}")
                meta = matching[0]
                self.assertEqual(Path(meta.directory(ROOT)), root)
                self.assertEqual(row["repo"], self.official)
                self.assertEqual(row["kind"], meta["kind"])
                self.assertEqual(meta["build"], "python3 tools/pack.py")
                self.assertEqual(meta["output"], f"dist/{key}-{row['version']}.aopx")
                if key in {"runner-claude", "runner-codex"}:
                    self.assertEqual(meta["license"], "Apache-2.0")
                    self.assertIn("Apache License", (path.parent / "LICENSE").read_text())
        self.assertTrue({"runner-claude", "runner-codex"} <= built)
        self.assertEqual(built, {item["id"] for item in adapters})

    def test_no_path_or_symlink_alias(self):
        with self.assertRaises(ValueError):
            bot.GitHub(sources={self.official: ["official/../other"]})
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "official"
            folder.mkdir()
            (folder / "themes").symlink_to(ROOT, target_is_directory=True)
            with self.assertRaises(ValueError):
                bot.Source({}, "official/themes").directory(scratch)
