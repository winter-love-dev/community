import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import trust


class PublisherTest(unittest.TestCase):
    def test_transition_is_atomic(self):
        catalog = json.loads((ROOT / "list.json").read_text())
        pins = json.loads((ROOT / "publishers.json").read_text())
        before = copy.deepcopy(catalog)
        signed = trust.migrate(catalog, pins)
        self.assertEqual(catalog, before)
        self.assertTrue(signed["author_keys"])
        for entry in signed["entries"]:
            for release in entry["releases"]:
                trust.verify(signed["author_keys"], entry, release)
                with self.assertRaises(ValueError):
                    trust.verify(signed["author_keys"], entry, dict(release, size=release["size"] + 1))
        broken = copy.deepcopy(catalog)
        broken["entries"][-1]["releases"][0].update(signature=None, sha256="0"*64)
        with self.assertRaises(ValueError):
            trust.migrate(broken, pins)
        self.assertEqual(catalog, before)
