"""Linux and macOS W179 receipts. All executables and measurements in these tests are synthetic."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import verify_local_report as local


def wrapper(row):
    return dict(command="aopw extension verify", exit=0, outcome="ok", output=[], payload={"findings": []},
                verification=row)


def encode(obj):
    return json.dumps(obj).encode()


class LocalReport(unittest.TestCase):
    def setUp(self):
        platform = patch.object(local.sys, "platform", "linux")
        platform.start()
        self.addCleanup(platform.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.package = root / "private file.aopx"
        self.report = root / "receipt.json"
        self.plan = root / "private trials.json"
        self.host, self.aopw = root / "host", root / "aopw"
        for file in (self.host, self.aopw):
            file.write_bytes(file.name.encode())
            file.chmod(0o700)
        self.manifest = dict(id="steps", version="1.0.0", kind="panel", aop_min="0.0.1", api=1, needs=[],
                             licence="MIT", policy="2026-12-29", platforms=["linux"], permissions=["storage"])
        self.module = b"\0asm\x01\0\0\0\0\x01\0"
        self.panel = dict(type="list", rows=[], logic=dict(module="logic.wasm.hex",
                          intents=[dict(name="tick", args={"line": "count"}), dict(name="reset")]))
        self.scenario = dict(version=1, reviewed=True, screens=["panel"], open=dict(rows=[]),
                             reasons=dict(tick=["storage", "Keep the selected line"]), restart=dict(rows=[]),
                             steps=[dict(intent="tick", args=dict(line="2"), expect=dict(rows=["private title"])),
                                    dict(intent="tick", args=dict(line=3), expect=dict(rows=[])),
                                    dict(intent="reset", args={}, expect=dict(rows=[]))])
        self.row = dict(system="Linux", mode="external", scope="scenario", aop_version="1.0.0",
                        arch="x86_64", os_release="6.1.0", ok=True, approval=False, display="headless", screen_scale=None,
                        host_sha256=sha256(self.host.read_bytes()).hexdigest(), open_ns=100, quiet_ms=1010,
                        steps=["install", "open", "scenario", "close", "restart", "remove"], intents=3, writes=2,
                        bad_arguments=2, denials=1, not_run=["screen_render", "store_approval"],
                        replay=dict(module_sha256=sha256(self.module).hexdigest(), calls=4,
                                    peak=dict(answer_bytes=301, memory_bytes=65536, fuel=500)))
        self.save()
        self.args = ["--package", str(self.package), "--report", str(self.report), "--host", str(self.host)]
        self.trials = ["--trials", str(self.plan)]
        self.run_args = ["--aopw", str(self.aopw)]
        mock = patch.object(local.subprocess, "run")
        self.run_command = mock.start()
        self.addCleanup(mock.stop)
        self.run_command.side_effect = self.fake_run

    def save(self):
        files = {"panel.json": json.dumps(self.panel), "logic.wasm.hex": self.module.hex()}
        self.package.write_bytes(encode(dict(format=2, manifest=self.manifest, files=files)))
        self.scenario["sha256"] = self.row["release_sha256"] = sha256(self.package.read_bytes()).hexdigest()
        self.plan.write_bytes(encode(self.scenario))
        self.row["trials_sha256"] = sha256(self.plan.read_bytes()).hexdigest()
        self.report.write_bytes(encode(wrapper(self.row)))

    def fake_run(self, command, **kwargs):
        self.assertEqual(kwargs["env"]["PATH"], "/usr/bin:/bin")
        self.assertNotIn("PYTHONPATH", kwargs["env"])
        if sys.platform == "darwin":
            self.assertEqual(command[:3], [sys.executable, "-I", "-B"])
            command = command[3:]
        self.assertEqual(command[:3], [self.aopw.resolve(), "extension", "verify"])
        self.assertEqual(command[3], "package" if self.row["scope"] == "install" else "panel")
        self.assertEqual(command[4], "--file")
        self.assertNotEqual(command[5], self.package)
        self.assertEqual(command[5].read_bytes(), self.package.read_bytes())
        self.assertEqual(command[6:8], ["--aop", self.host.resolve()])
        if self.row["scope"] == "scenario":
            self.assertEqual(command[8], "--trials")
            self.assertEqual(command[9].read_bytes(), self.plan.read_bytes())
        self.assertEqual(command[-1], "--json")
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        measured = deepcopy(self.row)
        if "open_ns" in measured:
            measured.update(open_ns=130, quiet_ms=1020)
        return subprocess.CompletedProcess(command, 0, encode(wrapper(measured)))

    def check(self, expected=4, trials=True, inspect=False):
        out = StringIO()
        with redirect_stdout(out):
            code = local.main(self.args + (self.trials if trials else [])
                              + (["--inspect-only"] if inspect else self.run_args))
        self.assertEqual(code, expected)
        self.assertNotIn("private", out.getvalue())
        self.assertNotIn(str(self.package.parent), out.getvalue())
        report = json.loads(out.getvalue())
        self.assertIs(report["approval"], False)
        self.assertIs(report["ok"], expected == 0)
        return report

    def test_only_explicit_rerun_can_complete_a_local_check(self):
        result = self.check(inspect=True)
        self.assertTrue(result["files_match"])
        self.assertFalse(result["rerun"])
        self.run_command.assert_not_called()
        self.assertTrue(self.check(0)["rerun"])
        self.assertFalse(self.run_command.call_args.args[0][5].exists())
        self.report.write_bytes(encode(self.row))
        self.assertIn("store_approval", self.check(0)["not_run"])

    @patch.object(sys, "platform", "darwin")
    def test_mac_receipt_matches_the_target_and_the_fresh_kernel_and_cpu(self):
        self.aopw.write_bytes(b"#!/usr/bin/env python3\n")
        self.manifest["platforms"] = ["macos"]
        self.row.update(system="Darwin", os_release="25.2.0")
        for arch in ("arm64", "x86_64"):
            self.row["arch"] = arch
            self.save()
            self.check(0)
        for portable in (None, []):
            self.manifest["platforms"] = portable
            self.save()
            self.check(0)
        del self.manifest["platforms"]
        self.save()
        self.check(0)
        for edit in (dict(arch="arm64"), dict(os_release="25.3.0")):
            self.report.write_bytes(encode(dict(self.row, **edit)))
            self.check()
        self.assertEqual(self.run_command.call_count, 7)

    @patch.object(sys, "platform", "darwin")
    def test_mac_cannot_use_a_linux_only_package_or_wrong_observation(self):
        self.row.update(system="Darwin", arch="arm64", os_release="24.0.0")
        self.save()
        self.check()
        self.manifest["platforms"] = ["macos", "linux"]
        self.save()
        for edit in (dict(arch="aarch64"), dict(arch="other"), dict(system="Linux", arch="x86_64"),
                     dict(os_release="24.0.0-private"), dict(os_release=None)):
            self.report.write_bytes(encode(dict(self.row, **edit)))
            self.check()
        self.save()
        with patch.object(sys, "platform", "linux"):
            self.check()
        self.run_command.assert_not_called()

    def test_requires_same_bytes_and_no_following_symlinks(self):
        for path in (self.package, self.host, self.plan):
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            self.check()
            path.write_bytes(raw)
        for path in (self.package, self.report, self.host, self.plan):
            moved = path.rename(path.with_suffix(".moved"))
            path.symlink_to(moved)
            self.check()
            path.unlink()
            moved.rename(path)
        self.run_command.assert_not_called()

    def test_receipt_cannot_skip_checks_or_overstate_platform_or_approval(self):
        for edit in (dict(system="macOS"), dict(approval=True), dict(ok=1), dict(denials=True),
                     dict(denials=0), dict(writes=3), dict(writes=0), dict(intents=2), dict(bad_arguments=1),
                     dict(quiet_ms=999), dict(open_ns=0), dict(arch="/private"), dict(extra="/private"),
                     dict(steps=self.row["steps"][:-1]), dict(not_run=[]), dict(trials_sha256=None),
                     dict(replay=None), dict(scope="panel"), dict(replay=dict(self.row["replay"], calls=3)),
                     dict(replay=dict(self.row["replay"], module_sha256="a"*64))):
            with self.subTest(edit=edit):
                self.report.write_bytes(encode(dict(self.row, **edit)))
                self.check()
        for field, maximum in local.PEAK.items():
            for bad in (True, 0, maximum + 1):
                row = deepcopy(self.row)
                row["replay"]["peak"][field] = bad
                self.report.write_bytes(encode(row))
                self.check()
        self.run_command.assert_not_called()

    def test_even_a_matching_hash_cannot_replace_coverage(self):
        for where, edit in ((self.manifest, dict(platforms=["windows"])),
                            (self.manifest, dict(permissions=["storage", "storage"])),
                            (self.manifest, dict(permissions=["network"])),
                            (self.scenario, dict(reasons={})), (self.scenario, dict(screens=[])),
                            (self.scenario, dict(reviewed=1)), (self.scenario, dict(steps=self.scenario["steps"][:2])),
                            (self.scenario, dict(restart=dict(rows=[], copy="private"))),
                            (self.scenario["steps"][0], dict(args=dict(line=True))),
                            (self.scenario["steps"][0], dict(expect=dict(rows=[], copy="private"))),
                            (self.scenario["steps"][0], dict(run="private")),
                            (self.panel["logic"]["intents"][1], dict(name="tick"))):
            with self.subTest(edit=edit), patch.dict(where, edit):
                self.save()
                self.check()
        self.run_command.assert_not_called()

    def test_wrapper_and_subprocess_fail_closed(self):
        for edit in (dict(exit=False), dict(outcome="denied"), dict(output=["private"]),
                     dict(payload={"findings": ["private"]}), dict(command="private")):
            self.report.write_bytes(encode(dict(wrapper(self.row), **edit)))
            self.check()
        self.report.write_bytes(encode(self.row)[:-1] + b',"approval":false}')
        self.check()
        self.check(trials=False)
        self.run_command.assert_not_called()
        self.save()
        for value in (dict(aop_version="1.0.1"), dict(approval=True), dict(writes=1),
                      dict(replay=dict(self.row["replay"], peak=dict(self.row["replay"]["peak"], fuel=501)))):
            payload = encode(wrapper(dict(self.row, **value)))
            self.run_command.side_effect = [subprocess.CompletedProcess([], 0, payload)]
            self.check()
        for failure in (subprocess.TimeoutExpired("private", 5), subprocess.CalledProcessError(2, "private"),
                        subprocess.CompletedProcess([], 0, b"private"), subprocess.CompletedProcess([], 1, b"{}")):
            self.run_command.side_effect = [failure]
            self.check()

    def test_panel_only_and_non_panel_install_have_distinct_coverage(self):
        for key in ("trials_sha256", "replay"):
            del self.row[key]
        self.row.update(scope="panel", intents=0, writes=0)
        self.row["steps"].remove("scenario")
        self.row["not_run"].append("functional_scenarios")
        self.report.write_bytes(encode(self.row))
        self.check(trials=True)
        self.check(0, trials=False)
        self.manifest.update(kind="source_connector", permissions=["network"])
        self.package.write_bytes(encode(dict(format=2, manifest=self.manifest, files={})))
        self.row.update(scope="install", steps=["install", "restart", "remove"], bad_arguments=0, denials=0,
                        release_sha256=sha256(self.package.read_bytes()).hexdigest())
        del self.row["open_ns"], self.row["quiet_ms"]
        self.row["not_run"][-1] = "external_commands"
        self.report.write_bytes(encode(self.row))
        self.check(trials=False)
        self.row["denials"] = 1
        self.report.write_bytes(encode(self.row))
        self.check(0, trials=False)


if __name__ == "__main__":
    unittest.main()
