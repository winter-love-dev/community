"""Test EXT-ABOUT-01 B15 against the maker fixtures and the checked package bytes."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import declarations


class Shortcuts(unittest.TestCase):
    def test_shortcut_requests_against_shared_cases(self):
        sample = Path(__file__).parent / "data/shortcuts.json"
        for case in json.loads(sample.read_text(encoding="utf-8")):
            with self.subTest(case=case):
                commands = [dict(name=name, effect="change") for name in ("check", "uncheck")]
                about = dict(version=1, commands=dict(rows=commands), shortcuts=case["part"],
                             alerts=dict(closed="No alerts"))
                manifest = dict(kind="panel", platforms=case.get("platforms", []))
                package = dict(format=2, files={"about.json": json.dumps(about)}, manifest=manifest)
                report = dict(version="1.0.0", names=["command:check", "command:uncheck"],
                              about=dict(shortcuts=dict(closed="Spoofed")))
                if case["result"] == "fail":
                    with self.assertRaisesRegex(ValueError, "bad_shortcuts"):
                        declarations.check(package, report, None)
                    with self.assertRaisesRegex(ValueError, "bad_shortcuts"):
                        declarations.check_shortcuts(about, manifest["platforms"])
                else:
                    declarations.check(package, report, None)
                    self.assertEqual(report["about"], about)
                    declarations.check_shortcuts(report["about"], manifest["platforms"])

    def test_legacy_package_cannot_hide_an_activation_flag(self):
        row = dict(name="check", platform="macos", keys="App+K", enabled=True)
        about = dict(version=1, shortcuts=dict(rows=[row]), commands=dict(rows=[dict(name="check")]))
        package = dict(files={"about.json": json.dumps(about)}, manifest=dict(kind="panel"))
        with self.assertRaisesRegex(ValueError, "bad_shortcuts"):
            declarations.check(package, dict(version="1.0.0"), None)
