import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import declarations


class Names(unittest.TestCase):
    def setUp(self):
        self.about = {"version": 1, "alerts": {"closed": "No alerts"},
                      "commands": {"rows": [{"name": "open", "effect": "read"}]}}
        self.package = dict(format=2, manifest=dict(kind="panel"), files={"about.json": json.dumps(self.about)})
        self.row = dict(version="1.1.0", names=["command:open", "setting:day"], about={"spoofed": True})
        self.entry = dict(releases=[dict(version="1.0.0", names=self.row["names"], about=self.about)])

    def test_exact_package_not_spoofed_fields(self):
        declarations.check(self.package, self.row, self.entry)
        self.assertEqual(self.row["about"], self.about)
        with self.assertRaisesRegex(ValueError, "bad_about"):
            declarations.check(dict(self.package, files={}), self.row, self.entry)

    def test_no_same_major_loss_or_change_of_command_effect(self):
        with self.assertRaisesRegex(ValueError, "public_name_removed"):
            declarations.check(self.package, dict(self.row, names=["command:open"]), self.entry)
        self.package["files"]["about.json"] = json.dumps(self.about).replace('"read"', '"final"')
        with self.assertRaisesRegex(ValueError, "public_effect_changed"):
            declarations.check(self.package, self.row, self.entry)
        declarations.check(self.package, dict(self.row, version="2.0.0", names=["command:open"]), self.entry)

    def test_newest_first_cannot_hide_a_disappearance(self):
        back = dict(self.row, version="1.0.0")
        with self.assertRaisesRegex(ValueError, "public_name_removed"):
            declarations.check(self.package, back, dict(releases=[dict(version="1.1.0", names=["command:open"])]))

    def test_missing_or_unverified_names(self):
        for names in (None, ["command:invented"], ["setting:day", "command:open"], ["command:open"]*2):
            with self.assertRaises(ValueError):
                declarations.check(self.package, dict(self.row, names=names), self.entry)
        with self.assertRaisesRegex(ValueError, "missing_public_names"):
            declarations.check(self.package, dict(version="1.1.0"), None)

    def test_theme_without_file_and_legacy_package(self):
        declarations.check(dict(format=2, manifest=dict(kind="theme"), files={}), dict(version="1.0.0", names=[]), None)
        declarations.check({}, self.row, None)
        self.assertNotIn("about", self.row)

    def test_stable_names_cannot_hide_new_behaviour(self):
        for part, initial, changed in (
                ("commands", dict(effect="read", state="open"), dict(state="planned")),
                ("auto", dict(first="read", acts=["sync"], waits=[]), dict(first="check")),
                ("auto", dict(first="read", acts=["sync"], waits=[]), dict(acts=[], waits=["sync"])),
                ("alerts", dict(when_key="at", reach="list", press="go", place="draft", ends="read"),
                 dict(place="other"))):
            def release(version, item):
                about = {part: {"rows": [dict(item, name="item")]},
                         "places": {"rows": [dict(name="draft"), dict(name="other")]}}
                return dict(version=version, about=about)
            older = release("1.0.0", initial)
            declarations.check_names(older, release("1.1.0", initial))
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, "public_meaning_changed"):
                declarations.check_names(older, release("1.1.0", dict(initial, **changed)))
