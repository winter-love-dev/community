import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import restore_signature
import trust


class RestoreSignature(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.key = self.work / "local"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", self.key], check=True)
        self.keys = {"alice": self.key.with_suffix(".pub").read_text().strip()}
        self.tag = "bright-v1.0.0"
        self.package = self.work / "bright-1.0.0.aopx"
        self.output = self.work / "out"
        self.output.mkdir()
        self.manifest = dict(author="alice", repo="alice/themes", id="bright", kind="theme",
                             version="1.0.0", aop_min="0.0.2", aop_below="1.0.0", permissions=[])
        self.package.write_bytes(json.dumps({"manifest": self.manifest, "files": {}}).encode())
        self.entry = {k: self.manifest[k] for k in ("author", "repo", "id", "kind")}
        self.row = {k: self.manifest[k] for k in ("version", "aop_min", "aop_below", "permissions")}
        self.row.update(sha256=hashlib.sha256(self.package.read_bytes()).hexdigest(),
                        size=self.package.stat().st_size,
                        url=f"https://github.com/alice/themes/releases/download/{self.tag}/{self.package.name}")
        self.entry["releases"] = [self.row]
        self.sign()

    def sign(self):
        data = trust.release_input(self.entry, self.row)
        self.row["signature"] = subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-f", self.key, "-n", "aop-extension"],
            input=data, check=True, capture_output=True).stdout.decode()

    def restore(self):
        return restore_signature.restore(self.keys, [self.entry], self.tag, self.package, self.output)

    def test_restore_verifies_and_never_overwrites(self):
        candidate = self.restore()
        self.assertEqual(candidate, self.output / (self.package.name + ".sig"))
        self.assertEqual(candidate.read_bytes(), self.row["signature"].encode())
        candidate.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.restore()
        self.assertEqual(candidate.read_bytes(), b"keep")

    def test_wrong_tag_changed_bytes_and_wrong_key_are_refused(self):
        self.tag = "bright-v1.0.1"
        with self.assertRaises(ValueError):
            self.restore()
        self.tag = "bright-v1.0.0"
        original = self.package.read_bytes()
        self.package.write_bytes(original.replace(b"bright", b"br1ght"))
        with self.assertRaises(ValueError):
            self.restore()
        self.package.write_bytes(original)
        self.keys.clear()
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_signed_permissions_must_match_the_downloaded_manifest(self):
        self.row["permissions"] = ["network.example"]
        self.sign()
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual(list(self.output.iterdir()), [])
