import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bot


def point(state="open", gaps=()):
    return dict(name="checks", form="rows", state=state, gaps=list(gaps))


def guide(*points):
    return {"en": list(points), "ko": list(points), "addon": None}


class OpeningTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.package = Path(self.temp.name) / "panel.aopx"
        self.package.write_text(json.dumps({"files": {"opening.json": "{}"}}))

    def test_older_checker_cannot_certify_an_open_point(self):
        report = {"ok": True, "complete": True, "stages": []}
        bot.check_opening(self.package, report, None)
        self.assertFalse(report["ok"])
        self.assertFalse(report["complete"])
        self.assertEqual(report["stages"][-1]["result"], "bad_file")

    def test_no_change_for_a_closed_panel(self):
        self.package.write_text(json.dumps({"files": {"panel.json": "{}"}}))
        report = {"ok": True, "complete": True, "stages": []}
        bot.check_opening(self.package, report, None)
        self.assertTrue(report["ok"])
        self.assertNotIn("opening", report)

    def test_same_version_cannot_remove_a_previously_open_point(self):
        entry = {"releases": [dict(version="1.0.0", sha256="a"*64, opening=guide(point()))]}
        report = dict(ok=True, complete=True, stages=[], version="1.0.0", sha256="b"*64, opening=guide())
        bot.check_opening(self.package, report, entry)
        self.assertFalse(report["ok"])

    def test_only_planned_points_may_have_gaps(self):
        for state in ("open", "closing", "planned"):
            report = dict(ok=True, complete=True, stages=[], opening=guide(point(state, ["example"])))
            bot.check_opening(self.package, report, None)
            self.assertEqual(report["ok"], state == "planned")
            if not report["ok"]:
                self.assertIn("example", report["stages"][-1]["detail"])

    def test_closing_requires_a_distinct_preceding_release(self):
        entry = {"releases": [dict(version="1.0.0", opening=guide(point()))]}
        def checked(version, data):
            report = dict(ok=True, complete=True, stages=[], version=version, opening=data)
            bot.check_opening(self.package, report, entry)
            return report["ok"]
        self.assertFalse(checked("1.1.0", guide()))
        self.assertTrue(checked("1.1.0", guide(point("closing"))))
        entry["releases"].append(dict(version="1.1.0", opening=guide(point("closing"))))
        self.assertFalse(checked("1.1.0", guide()))
        self.assertTrue(checked("1.2.0", guide()))

    def test_a_translated_guide_fallback_does_not_add_a_package_language(self):
        b = bot.Bot(None, self.temp.name, "0.0.2", 1, [], [])
        meta = {"id": "board", "kind": "panel"}
        report = dict(version="1.0.0", ok=True, complete=True, aop_min="0.0.1", aop_below="1.0.0",
                      sha256="a"*64, size=1200, permissions=[], opening=guide(point()), languages=["en", "ja"])
        url = "https://example.org/board"
        b.record("alice/board", meta, report, url)
        def first():
            return next(r for r in b.entry("board")["releases"] if r["version"] == report["version"])
        self.assertEqual(first()["languages"], ["en", "ja"])
        del report["languages"]
        b.record("alice/board", meta, report, url)
        self.assertEqual(first()["languages"], ["en", "ja"])
        report.update(version="1.0.1", sha256="b"*64, languages=["en"])
        b.record("alice/board", meta, report, url)
        self.assertEqual(first()["languages"], ["en"])
        self.assertNotIn("languages", b.entry("board"))

    def test_guide_only_on_the_release_it_was_checked_against(self):
        b = bot.Bot(None, self.temp.name, "0.0.2", 1, [], [])
        meta = {"id": "board", "kind": "panel"}
        report = dict(version="1.0.0", ok=True, complete=True, aop_min="0.0.1", aop_below="1.0.0",
                      sha256="a"*64, size=1200, permissions=[], opening=guide(point()))
        b.record("alice/board", meta, report, "https://example.org/board")
        self.assertEqual(b.entry("board")["releases"][0]["opening"], report["opening"])
        self.assertNotIn("opening", b.entry("board"))

    def test_newest_first_cannot_skip_the_closing_release(self):
        entry = {"releases": [dict(version="2.0.0", opening=guide())]}
        report = dict(ok=True, complete=True, stages=[], version="1.0.0", opening=guide(point()))
        bot.check_opening(self.package, report, entry)
        self.assertFalse(report["ok"])
        self.assertIn("closing", report["stages"][-1]["detail"])
        entry["releases"].append(dict(version="1.1.0", opening=guide(point("closing"))))
        report.update(ok=True, complete=True, stages=[])
        bot.check_opening(self.package, report, entry)
        self.assertTrue(report["ok"])

    def test_malformed_projection_is_a_review_failure(self):
        for invalid in (None, {}, dict(point(), name=[]), dict(point(), name=""),
                        dict(point(), name="n" * 129), dict(point(), name="bad/id"),
                        dict(point(), form=""), dict(point(), form="other"), dict(point(), gaps=False),
                        dict(point(), gaps=[1]), dict(point("planned"), gaps=None)):
            with self.subTest(invalid=invalid):
                report = dict(ok=True, complete=True, stages=[], opening=guide(invalid))
                bot.check_opening(self.package, report, None)
                self.assertFalse(report["ok"] or report["complete"])
                self.assertEqual(report["stages"][-1]["result"], "bad_file")

    def test_guide_limits_are_the_hosts(self):
        forms = ("rows", "formula", "values", "converter", "ui", "service", "api", "shared")
        rows = [dict(point(), name=str(i) + "." + "x" * (127 - len(str(i))), form=forms[i % 8])
                for i in range(17)]
        self.assertEqual(len(bot.public_points(guide(*rows[:16]))), 16)
        for data in (None, {"en": []}, {"en": [], "ko": {}}, guide(*rows)):
            with self.subTest(data=data), self.assertRaises(ValueError):
                bot.public_points(data)

    def test_guide_translations_share_one_public_interface(self):
        for data in (guide(point(), point()), guide(point("unknown")),
                     dict(guide(point()), ko=[point("planned")]), dict(guide(point()), ko=[]),
                     dict(guide(point()), ko=[dict(point(), form="service")])):
            report = dict(ok=True, complete=True, stages=[], opening=data)
            bot.check_opening(self.package, report, None)
            self.assertFalse(report["ok"], data)
