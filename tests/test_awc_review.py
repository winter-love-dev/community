"""A signed scan, an independently generated trial plan and a local host run."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import awc_review
import bot
import trust


class StageTest(unittest.TestCase):
    def test_checker_report_is_unambiguous_and_matches_process_status(self):
        success = '{"ok":true,"complete":true}'
        self.assertTrue(awc_review.scan_report(success, 0)["ok"])
        failure = '{"ok":false,"stages":[{"stage":"sandbox","result":"crash"}]}'
        self.assertEqual(awc_review.failure(awc_review.scan_report(failure, 1))["result"], "crash")
        for data, code in ((success, 1), ('{"ok":0}', 0), ('{"ok":1,"complete":true}', 0),
                           ('{"ok":true,"complete":"false"}', 0), ('[]', 0),
                           ('{"ok":true,"complete":true,"stages":[{"result":"skip","result":"pass"}]}', 0)):
            with self.subTest(data=data, code=code), self.assertRaises(ValueError):
                awc_review.scan_report(data, code)

    def test_only_public_reason_codes_can_enter_release_history(self):
        for stage, result in (("fixture_user", "skipped"), ("sandbox", "fixture_token_123"),
                              ("private_stage", "private_result"), ("images", "image_private_key"),
                              ([], "skip"), ("release", {})):
            report = dict(ok=False, stages=[dict(stage=stage, result=result, detail="/home/private")])
            with self.subTest(stage=stage, result=result):
                self.assertEqual(awc_review.snapshot(report), dict(
                    ok=False, stages=[dict(stage="release", result="incomplete")]))
        for stage, result in (("rebuild", "no_sh"), ("release", "bad_signature"), ("images", "image_metadata")):
            pair = dict(stage=stage, result=result)
            self.assertEqual(awc_review.failure(dict(stages=[pair])), pair)

    def test_snapshot_does_not_publish_free_form_success_fields(self):
        private = "/home/fixture_user/token"
        good = dict(stage="sandbox", result="pass")
        unsigned = dict(ok=True, complete=True, stages=[dict(good, detail=private)])
        self.assertEqual(awc_review.snapshot(unsigned), dict(ok=True, stages=[good]))
        for rows in ([], None, [None], [dict(good, stage=private)], [dict(good, result=private)]):
            saved = awc_review.snapshot(dict(unsigned, stages=rows))
            self.assertFalse(saved["ok"])
            self.assertNotIn(private, json.dumps(saved))
        signed = dict(ok=True, complete=True, signature=private,
                      stages=[dict(stage=stage, result="pass") for stage in awc_review.STAGES])
        for bad in (None, private, True, "a" * 63):
            saved = awc_review.snapshot(dict(signed, sha256=bad))
            self.assertFalse(saved["ok"])
            self.assertNotIn("sha256", saved)
            self.assertNotIn(private, json.dumps(saved))

    def test_status_text_does_not_echo_unverified_versions(self):
        scanner = bot.Bot.__new__(bot.Bot)
        entry = dict(id="item", repo="demo/show", last_failed="1.2.3: rebuild build_failed")
        scanner.list = dict(entries=[entry])
        for version in (None, "/home/fixture_user/tmp", "1.2.4 token=private", {}):
            scanner.record(entry["repo"], {"id": "item"},
                           dict(ok=False, version=version, stages=[dict(stage="sandbox", result="crash")]), None)
            self.assertEqual(entry["last_failed"], "1.2.3: rebuild build_failed")
        scanner.record(entry["repo"], {"id": "item"},
                       dict(ok=False, version="1.2.4", stages=[dict(stage="fixture_user", result="crash")]), None)
        self.assertEqual(entry["last_failed"], "1.2.4: release incomplete")

    def test_signed_snapshot_requires_every_stage_once_and_in_order(self):
        rows = [dict(stage=k, result="pass") for k in awc_review.STAGES]
        report = dict(ok=True, complete=True, signature="private", stages=rows, sha256="a" * 64)
        self.assertTrue(awc_review.snapshot(report)["ok"])
        for delta in (dict(ok="false"), dict(complete=1), dict(stages=rows[::-1]),
                      dict(stages=rows[:-1]), dict(stages=rows + rows), dict(stages=[{}]),
                      dict(stages=rows[:-1] + [dict(stage="sandbox", result="skipped")])):
            with self.subTest(delta=delta):
                result = awc_review.snapshot(dict(report, **delta))
                self.assertFalse(result["ok"])
                self.assertNotIn("sha256", result)

    def test_skipped_scan_is_not_a_passing_sandbox(self):
        rows = [dict(stage=k, result="pass", detail="private-path") for k in awc_review.STAGES]
        rows[4]["result"] = "skipped"
        report = dict(ok=False, complete=False, signature="private", stages=rows)
        self.assertEqual(awc_review.snapshot(report), dict(ok=False, stages=[dict(stage="malware", result="skipped")]))
        rows[5]["result"] = "scanner_error"
        self.assertEqual(awc_review.failure(report), dict(stage="vulnerabilities", result="scanner_error"))
        rows[5]["result"] = "/home/private"
        self.assertNotIn("private", json.dumps(awc_review.snapshot(report)))

    def test_incomplete_or_missing_stage_has_a_safe_reason(self):
        for rows in ([], None, [{}], [dict(stage="sandbox", result="pass")]):
            observed = awc_review.snapshot(dict(ok=False, stages=rows))
            self.assertEqual(observed, dict(ok=False, stages=[dict(stage="release", result="incomplete")]))


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        key = self.root / "owner"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", key], check=True)
        self.keys = {"sample": key.with_suffix(".pub").read_text().strip()}
        identity = dict(author="sample", repo="sample/panel", kind="panel", id="panel")
        release = dict(version="1.2.0", aop_min="0.1.0", aop_below="1.0.0", permissions=[],
                       sha256="a" * 64, size=901)
        self.host = "b" * 64
        self.tag = "panel-v1.2.0"
        steps = dict(strict_catalog="ok", install="ok", open="ok", refresh="ok",
                     reject_invalid_args="bad_args", deny_unapproved="denied", close="ok",
                     reject_stale="unknown_instance", disable="not_enabled", remove="not_enabled")
        self.plan = dict(command="aopw extension describe", exit=0, stage="author_description",
                         template="26.12.27", version=1, listing={**identity, **release},
                         trials=[dict(name=k, status="unrun", expected=v) for k, v in steps.items()])
        stages = ["manifest", "kind_rules", "hash", "rebuild", "malware", "vulnerabilities", "sandbox"]
        self.proof = dict(template="26.12.27", version=1, package="panel", release="1.2.0", sha256="a" * 64,
                          host=dict(sha256=self.host, system="Linux", arch="x86_64"),
                          passed=steps, unrun=[], catalog=dict(author="sample", repo="sample/panel",
                          size=901, stages=dict.fromkeys(stages, "pass")))
        sig = subprocess.run(["ssh-keygen", "-Y", "sign", "-n", "aop-extension", "-f", key],
                             input=trust.release_input(identity, release), capture_output=True, check=True)
        self.report = {**release, "id": "panel", "signature": sig.stdout.decode(), "ok": True, "complete": True,
                       "stages": [dict(stage=k, result="pass", detail="private-path") for k in stages]}
        (self.root / "publishers.json").write_text(json.dumps(dict(author_keys=self.keys, legacy={})))
        api = unittest.mock.Mock()
        api.topic_repos.return_value = ["sample/panel"]
        api.repo.return_value = dict(full_name="sample/panel", private=False, id=1, owner=dict(login="sample", id=2))
        api.meta.return_value = identity
        api.releases.return_value = [dict(tag=self.tag)]
        self.scanner = bot.Bot(api, self.root, "0.2.0", 1, [], [])
        with patch.object(self.scanner, "check_release", return_value=(self.report, "local")):
            self.scanner.scan()
        self.check = self.scanner.state["checked"]["sample/panel"][self.tag]

    def verify(self):
        return awc_review.compare(self.keys, self.scanner.list, self.scanner.state, self.plan,
                                  self.proof, self.host, self.tag)

    def test_signed_scan_keeps_the_verdicts_and_no_diagnostics(self):
        self.assertEqual(len(self.check["stages"]), 7)
        self.assertNotIn("private-path", json.dumps(self.check))
        result = self.verify()
        self.assertEqual(result["sha256"], self.report["sha256"])
        self.assertEqual(result["trials"], 10)
        self.assertNotIn("signature", result)
        self.assertNotIn("approved", result)

    def test_mismatched_or_legacy_records_cannot_stand_in_for_new_evidence(self):
        for record, key, bad in [
            (self.check, "sha256", "c" * 64), (self.check, "stages", self.check["stages"][-1:]),
            (self.check, "stages", self.check["stages"][::-1]), (self.check, "ok", False),
            (self.proof["catalog"], "size", 902), (self.proof["catalog"], "repo", "other/panel"),
            (self.proof["catalog"]["stages"], "malware", "skip"), (self.proof, "template", "older"),
            (self.proof, "host", dict(sha256="d" * 64)), (self.proof, "release", "1.0.0"),
            (self.proof, "unrun", ["remove"]), (self.proof["passed"], "deny_unapproved", "ok"),
            (self.plan, "exit", False), (self.plan, "exit", 0.0),
            (self.plan, "trials", []), (self.plan, "trials", self.plan["trials"] * 2),
            (self.plan["trials"][0], "status", "passed"), (self.plan["listing"], "id", "other"),
            (self.scanner.entry("panel")["releases"][0], "signature", "invalid"),
        ]:
            with self.subTest(field=key, value=bad):
                saved = record[key]
                record[key] = bad
                with self.assertRaises(ValueError):
                    self.verify()
                record[key] = saved

    def test_host_format_cases(self):
        fixture = json.loads((ROOT / "tests/data/host_format.json").read_text())
        terms = awc_review.plan_terms(fixture["release"])
        for row in fixture["cases"]:
            with self.subTest(case=row["name"]):
                if row["ok"]:
                    awc_review.host_supports(terms, row["host"])
                else:
                    with self.assertRaisesRegex(ValueError, "host_format"):
                        awc_review.host_supports(terms, row["host"])

    def format_two(self):
        item = self.plan["listing"]
        release = self.scanner.entry("panel")["releases"][0]
        for row in (item, release):
            del row["aop_below"]
            row.update(api=1, needs=[], licence="Apache-2.0", policy="2026-12-29")
        release["format"] = 2
        signature = subprocess.run(["ssh-keygen", "-Y", "sign", "-n", "aop-extension",
                                    "-f", self.root / "owner"], input=trust.release_input(item, release),
                                   capture_output=True, check=True)
        release["signature"] = signature.stdout.decode()
        return item, release

    def test_format_two_describe_has_manifest_fields_without_package_wrapper(self):
        item, release = self.format_two()
        with self.assertRaisesRegex(ValueError, "host_format"):
            self.verify()
        self.proof["understood"] = dict(format=2, api=1, api_oldest=1, needs=[],
                                        licences=["Apache-2.0"], policy="2026-12-29")
        self.assertEqual(self.verify()["trials"], 10)
        self.assertNotIn("format", item)
        for delta in (dict(format=1), dict(aop_below="2.0.0"), dict(api=2), dict(needs=["future"]),
                      dict(licence="MIT"), dict(policy="2027-01-01")):
            self.plan["listing"] = dict(item, **delta)
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.verify()
        self.plan["listing"] = item
        del release["format"]
        with self.assertRaises(ValueError):
            self.verify()

    def test_strict_review_checks_store_copy_host_and_exact_unrun_plan(self):
        def verify(reference, version="0.2.0"):
            return awc_review.compare(self.keys, self.scanner.list, self.scanner.state, self.plan,
                                      self.proof, self.host, self.tag, reference=reference, host_version=version)

        docs = dict(en="### open()", ko="### 열기()")
        self.plan["reference"] = docs.copy()
        with self.assertRaisesRegex(ValueError, "strict_format_required"):
            verify(docs)
        self.assertEqual(self.verify()["trials"], 10)  # Legacy comparison stays available.
        self.format_two()
        self.proof["understood"] = dict(format=2, api=1, api_oldest=1, needs=[],
                                        licences=["Apache-2.0"], policy="2026-12-29")
        self.proof["host"]["version"] = "0.2.0"
        with self.assertRaisesRegex(ValueError, "plan_mismatch"):
            verify(docs)
        pin = sha256(json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.proof["plan_sha256"] = pin
        self.assertEqual(verify(docs)["plan_sha256"], pin)
        for changed in (None, {}, dict(en=docs["en"]), dict(docs, ko="changed"), dict(docs, en="")):
            with self.subTest(docs=changed), self.assertRaisesRegex(ValueError, "reference_mismatch"):
                verify(changed)
        with self.assertRaisesRegex(ValueError, "host_version_mismatch"):
            verify(docs, "0.2.1")
        release = self.scanner.entry("panel")["releases"][0]
        for upper in ("0.2.0", "0.3.0", ""):
            release["aop_below"] = upper
            with self.assertRaisesRegex(ValueError, "strict_format_required"):
                verify(docs)
        del release["aop_below"]
        release["broken_from"] = "0.2.0"
        with self.assertRaisesRegex(ValueError, "host_version_out_of_range"):
            verify(docs)
        release["broken_from"] = "0.2.1"
        self.assertEqual(verify(docs)["host_version"], "0.2.0")
        self.proof["host"]["version"] = "0.0.9"
        with self.assertRaisesRegex(ValueError, "host_version_too_old"):
            verify(docs, "0.0.9")
        self.proof["host"]["version"] = "0.2.0"
        self.plan["trials"][0]["input"] = {"strict": False}
        with self.assertRaisesRegex(ValueError, "plan_mismatch"):
            verify(docs)

    def test_legacy_rollback_range_excludes_both_upper_bounds(self):
        release = dict(aop_min="0.1.0", aop_below="0.3.0")
        awc_review.host_range(release, "0.1.0")
        for delta in ({}, {"broken_from": "0.2.0"}, {"broken_from": "0.4.0"}):
            with self.subTest(delta=delta), self.assertRaisesRegex(ValueError, "host_version_out_of_range"):
                awc_review.host_range(dict(release, **delta), min(delta.get("broken_from", "0.3.0"), "0.3.0"))

    def test_observation_platform_cannot_be_inferred_from_the_digest(self):
        self.proof["host"]["system"] = "Windows"
        with self.assertRaisesRegex(ValueError, "observation platform"):
            self.verify()
        self.proof["host"].update(system="Linux", arch=" ")
        with self.assertRaisesRegex(ValueError, "architecture"):
            self.verify()

    def test_every_declared_target_has_its_own_trusted_observation(self):
        from copy import deepcopy
        release = self.scanner.list["entries"][0]["releases"][0]
        release["platforms"] = ["linux", "macos", "windows"]
        with self.assertRaisesRegex(ValueError, "platform list"):
            self.verify()
        self.plan["listing"]["platforms"] = release["platforms"]
        with self.assertRaisesRegex(ValueError, "one observation"):
            self.verify()

        def observation(name, system, digest):
            proof = deepcopy(self.proof)
            proof["host"].update(system=system, sha256=digest)
            return (name, digest, proof)

        def checked(*others):
            return awc_review.compare(self.keys, self.scanner.list, self.scanner.state, self.plan,
                                      self.proof, self.host, self.tag, additional=others)

        mac = observation("macos", "Darwin", "c" * 64)
        win = observation("windows", "Windows", "d" * 64)
        self.assertEqual(set(checked(mac, win)["hosts"]), set(release["platforms"]))
        for others in ((mac, mac), (win,), (mac, win, mac), (mac, observation("windows", "Windows", self.host)),
                       (mac, observation("windows", "Linux", "e" * 64))):
            with self.assertRaises(ValueError):
                checked(*others)
        win[2]["unrun"] = ["install"]
        with self.assertRaisesRegex(ValueError, "trial results"):
            checked(mac, win)

    def test_first_release_does_not_attest_to_an_update(self):
        self.assertEqual(self.verify()["transitions_by_platform"], {"linux": 0})
        self.proof["lifecycle"] = []
        with self.assertRaisesRegex(ValueError, "earlier release"):
            self.verify()

    def test_update_requires_the_installed_previous_and_current_files_in_order(self):
        entry = self.scanner.entry("panel")
        candidate = entry["releases"][0]
        before = dict(candidate, version="1.1.0", sha256="d" * 64)
        before["signature"] = subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-n", "aop-extension", "-f", self.root / "owner"],
            input=trust.release_input(entry, before), capture_output=True, check=True).stdout.decode()
        entry["releases"].append(before)
        with self.assertRaisesRegex(ValueError, "lifecycle plan"):
            self.verify()
        steps = [("install_previous", "previous"), ("update", "candidate"), ("rollback", "previous"),
                 ("restart", "previous"), ("update_again", "candidate")]
        plan = [dict(name=k, release=v, status="unrun") for k, v in steps]
        self.plan["profile"] = dict(lifecycle=plan)
        with self.assertRaisesRegex(ValueError, "installed releases"):
            self.verify()
        observed = []
        for name, target in steps:
            row = before if target == "previous" else candidate
            observed.append(dict(name=name, id="panel", kind="panel", version=row["version"], sha256=row["sha256"]))
        self.proof["lifecycle"] = observed
        self.assertEqual(self.verify()["transitions"], 5)
        for bad in [plan[:-1], list(reversed(plan)), [dict(row, status="passed") for row in plan]]:
            self.plan["profile"]["lifecycle"] = bad
            with self.assertRaisesRegex(ValueError, "lifecycle plan"):
                self.verify()
        self.plan["profile"]["lifecycle"] = plan
        for bad in [observed[:-1], list(reversed(observed)), observed + observed,
                    observed[:3] + [dict(observed[3], sha256=candidate["sha256"])] + observed[4:],
                    [dict(observed[0], id="other")] + observed[1:],
                    observed[:-1] + [dict(observed[-1], version=before["version"])]]:
            self.proof["lifecycle"] = bad
            with self.assertRaisesRegex(ValueError, "installed releases"):
                self.verify()
        self.proof["lifecycle"] = observed
        before["signature"] = "bad"
        with self.assertRaisesRegex(ValueError, "bad_signature"):
            self.verify()

    def test_no_duplicate_json_keys(self):
        path = self.root / "report.json"
        path.write_text('{"stages":{"hash":"skip","hash":"pass"}}')
        with self.assertRaises(ValueError):
            awc_review.read(path)
