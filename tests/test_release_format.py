import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import awc_review
import bot
import release_format as fmt
import trust


def fixture():
    return dict(format=2, manifest=dict(repo="alice/weather", author="alice", kind="theme",
                id="weather", version="1.2.3", permissions=[], aop_min="0.0.2",
                api=1, needs=[], licence="MIT", policy="2026-12-29"), files={})


class Releases(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.package = fixture()
        self.entry = self.package["manifest"]
        self.file = json.dumps(self.package).encode()
        self.row = fmt.signed_file(self.package, hashlib.sha256(self.file).hexdigest(), len(self.file))

    def test_release_format_bounds_match_the_maker_cases(self):
        cases = json.loads((ROOT / "tests/data/release_terms.json").read_bytes())
        self.assertEqual({c["result"] for c in cases}, {"pass", "bad_format"})
        for case in cases:
            with self.subTest(case=case["name"]):
                package = fixture()
                package["format"] = case["format"]
                package["manifest"].update(api=case["api"], policy=case["policy"])
                raw = json.dumps(package).encode()
                try:
                    fmt.signed_file(package, hashlib.sha256(raw).hexdigest(), len(raw))
                    result = "pass"
                except ValueError as error:
                    result = str(error)
                self.assertEqual(result, case["result"])

    def test_order_is_the_app_order_and_both_formats_stay_distinct(self):
        row = dict(self.row, sha256="h", size=60)
        self.assertEqual(trust.release_input(self.entry, row),
            b'["aop-extension/v2","alice/weather","weather","theme","1.2.3",2,1,[],"0.0.2","h",60,[],"MIT","2026-12-29"]')
        v1 = {k: v for k, v in row.items() if k not in fmt.TERMS}
        v1["aop_below"] = "1.0.0"
        self.assertEqual(trust.release_input(self.entry, v1),
            b'["aop-extension/v1","alice/weather","weather","theme","1.2.3","0.0.2","1.0.0","h",60,[]]')
        self.assertFalse(bot.fits(v1, "1.0.0"))
        self.assertTrue(bot.fits(row, "100.1.2"))
        self.assertFalse(bot.fits(dict(row, broken_from="5.0.0"), "5.0.0"))

    def test_real_ssh_signature_covers_terms(self):
        key = self.root / "test-only"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-f", key, "-N", ""], check=True)
        public = " ".join(key.with_suffix(".pub").read_text().split()[:2])
        proof = subprocess.run(["ssh-keygen", "-Y", "sign", "-n", "aop-extension", "-f", key],
                               input=trust.release_input(self.entry, self.row), capture_output=True, check=True)
        row = dict(self.row, signature=proof.stdout.decode())
        trust.verify({"alice": public}, self.entry, row)
        for key, value in (("api", 2), ("needs", ["new"]), ("licence", "0BSD"), ("policy", "2027-01-01")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                trust.verify({"alice": public}, self.entry, dict(row, **{key: value}))

    def test_disagreement_and_ambiguous_numbers(self):
        for key, value in (("format", 1), ("format", 2.0), ("api", True), ("api", 2), ("licence", "Apache-2.0"),
                           ("needs", ["x"]), ("needs", ["x", "x"]), ("policy", "2026-12-30"), ("aop_below", "3.0.0")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                fmt.confirm(self.row, dict(self.row, **{key: value}))
        for key in fmt.TERMS:
            with self.subTest(key=key), self.assertRaises(ValueError):
                fmt.confirm(self.row, {k: v for k, v in self.row.items() if k != key})
        with self.assertRaises(ValueError):
            fmt.signed_file(dict(self.package, manifest=dict(self.entry, aop_below="")), "h", 60)

    def test_scan_through_record_and_validate(self):
        api = Mock()
        api.download.side_effect = lambda url, path: Path(path).write_bytes(self.file)
        api.source.return_value = self.root
        service = bot.Bot(api, self.root, "1.1.1", 1, [], [])
        report = dict(self.row, aop_below="", ok=True, complete=True, names=[],
                      stages=[dict(stage=s, result="pass") for s in awc_review.STAGES])
        meta = dict(self.entry, output="dist/weather.aopx")
        url = "https://github.com/alice/weather/releases/download/v1.2.3/weather.aopx"
        release = dict(tag="v1.2.3", assets={"weather.aopx": url})
        with patch("bot.subprocess.run", return_value=Mock(returncode=0, stdout=json.dumps(report))):
            checked, _ = service.check_release(self.entry["repo"], meta, release)
        service.record(self.entry["repo"], meta, checked, url)
        row = service.entry("weather")["releases"][0]
        self.assertNotIn("aop_below", row)
        self.assertEqual(fmt.terms(row), fmt.terms(self.row))
        bot.validate_release(self.entry["repo"], row)
        report["policy"] = "2027-01-02"
        with patch("bot.subprocess.run", return_value=Mock(returncode=0, stdout=json.dumps(report))):
            with self.assertRaisesRegex(ValueError, "manifest_mismatch"):
                service.check_release(self.entry["repo"], meta, release)

    def test_confusables_only_for_new_ids(self):
        catalog = dict(entries=[dict(id="mowl-s", repo="me/a")], removed=[dict(id="gone")])
        self.assertEqual(fmt.conflict(catalog, "rn0vv15", "you/b"), ("id_like", "mowl-s"))
        self.assertEqual(fmt.conflict(catalog, "mowl-s", "you/b")[0], "id_taken")
        self.assertIsNone(fmt.conflict(catalog, "rn0vv15", "me/a"))
        self.assertIsNone(fmt.conflict(catalog, "mowl-s", "me/a"))
        self.assertEqual(fmt.conflict(catalog, "g0ne", "me/a")[0], "id_like")
        for name in ("1st", "bad--id", "x"*41):
            self.assertEqual(fmt.conflict(catalog, name, "me/a")[0], "invalid_id")
