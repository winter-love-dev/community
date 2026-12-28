import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bot
import declarations


class Sends(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.service = bot.Bot(Mock(), work.name, "1.1.1", 1, [], [])
        self.repo = "alice/weather"
        self.url = "https://github.com/alice/weather/releases/download/v1.2.3/weather.aopx"
        self.meta = dict(id="weather", kind="source_connector")
        self.host = "*.weather.example"
        self.about = {"version": 1, "sends": {"rows": [
            dict(name=self.host, what_key="city", why_key="forecast")]}}
        self.package = dict(format=2, manifest=self.meta, files={"about.json": json.dumps(self.about)})
        self.sends = [dict(host=self.host, what={"en": "City", "ko": "도시"},
                           why={"en": "Show the forecast", "ko": "날씨를 보여 줍니다"})]
        self.report = dict(version="1.2.3", format=2, api=1, needs=[], licence="MIT", policy="2026-12-29",
                           aop_min="1.0.0", permissions=[], ok=True, complete=True, names=[], sends=self.sends,
                           sha256="1"*64, size=101)

    def record(self, report):
        self.service.record(self.repo, self.meta, report, self.url)
        return self.service.entry("weather")["releases"][0]

    def test_c84_preserves_translations_in_the_release_and_same_hash_rescan(self):
        declarations.check(self.package, self.report, None)
        row = self.record(self.report)
        self.assertEqual(row["sends"], self.sends)
        bot.validate_release(self.repo, row)
        prior = self.report.copy()
        del prior["sends"]
        self.assertEqual(self.record(prior)["sends"], self.sends)
        self.assertNotIn("sends", self.record(dict(prior, sha256="2"*64)))

    def test_c84_no_host_may_be_hidden_or_added(self):
        for sends in ([], [dict(self.sends[0], host="elsewhere.example")]):
            with self.subTest(sends=sends), self.assertRaisesRegex(ValueError, "sends"):
                declarations.check(self.package, dict(self.report, sends=sends), None)
        report = self.report.copy()
        del report["sends"]
        with self.assertRaisesRegex(ValueError, "sends"):
            declarations.check(self.package, report, None)

    def test_c84_invalid_rows_never_make_it_to_install(self):
        declarations.check(self.package, self.report, None)
        row = self.record(self.report)
        first = self.sends[0]
        for sends in (None, {}, [first]*2, [dict(first, host="https://api.example/path")],
                      [dict(first, host="bad..example")], [dict(first, host="-api.example")],
                      [dict(first, why={"en": "x\ny"})], [dict(first, what={"en": "개"*86})],
                      [dict(first, what={"en": " "})], [dict(first, why={"en": "why"})],
                      [dict(first, host=f"{n}.example") for n in range(33)]):
            with self.subTest(sends=sends), self.assertRaisesRegex(ValueError, "sends"):
                bot.validate_release(self.repo, dict(row, sends=sends))

    def test_c84_a_legacy_release_can_have_sends_or_neither_field(self):
        legacy = {k: v for k, v in self.report.items() if k not in ("api", "needs", "licence", "policy", "format")}
        legacy["aop_below"] = "2.0.0"
        row = self.record(legacy)
        self.assertEqual(row["sends"], self.sends)
        bot.validate_release(self.repo, row)
        del legacy["sends"]
        self.record(dict(legacy, version="1.3.0", sha256="2"*64))
        self.assertNotIn("sends", self.service.entry("weather")["releases"][-1])

    def test_recheck_backfills_only_the_same_package_with_matching_hosts(self):
        declarations.check(self.package, self.report, None)
        row = self.record(self.report)
        del row["sends"]
        self.service.aop_latest = "1.1.2"
        check = Mock(return_value=(dict(self.report, sha256="2"*64), self.url))
        self.service.check_release = check
        self.service.recheck()
        self.assertNotIn("sends", row)
        check.return_value = dict(self.report, sends=[]), self.url
        self.service.recheck()
        self.assertNotIn("sends", row)
        self.assertNotIn("1.1.2", row["checked_with"])
        check.return_value = self.report, self.url
        self.service.recheck()
        self.assertEqual(row["sends"], self.sends)
        self.assertIn("1.1.2", row["checked_with"])
