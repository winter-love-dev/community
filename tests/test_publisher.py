import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import publisher
import trust


def run(*cmd, data=None):
    return subprocess.run(cmd, input=data, check=True, capture_output=True).stdout


class ProposalTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "proposal"
        self.proofs = self.root / "proofs"
        self.proofs.mkdir()
        for name in ("old", "next", "other"):
            run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", self.root / name)
        self.key = self.public("next")
        self.owner = "sample"
        self.pins = {"author_keys": {}, "legacy": {}}
        self.catalog = dict(entries=[], official_owners=[], removed=[], aop_latest="0.0.2", author_keys={})
        self.write()

    def public(self, name):
        return (self.root / (name + ".pub")).read_text().strip()

    def write(self):
        for name, obj in [("list", self.catalog), ("publishers", self.pins)]:
            (self.root / (name + ".json")).write_text(json.dumps(obj))

    def sign(self, name, blob, namespace="aoper-publisher"):
        return run("ssh-keygen", "-Y", "sign", "-n", namespace, "-f", self.root / name, data=blob)

    def proof(self, new="next", old=None):
        data = publisher.statement(self.root, self.owner, self.key)
        (self.proofs / "new.sig").write_bytes(self.sign(new, data))
        if old:
            (self.proofs / "old.sig").write_bytes(self.sign(old, data))

    def propose(self):
        publisher.prepare(self.root, self.owner, self.key, self.proofs, self.out)

    def refuse(self):
        with self.assertRaises(ValueError):
            self.propose()
        self.assertFalse(self.out.exists())
        self.assertEqual(json.loads((self.root / "list.json").read_bytes()), self.catalog)
        self.assertEqual(json.loads((self.root / "publishers.json").read_bytes()), self.pins)

    def test_registration_does_not_change_repository(self):
        self.proof("other")
        self.refuse()
        self.proof()
        self.propose()
        self.assertEqual(json.loads((self.out / "list.json").read_bytes())["author_keys"], {self.owner: self.key})
        self.assertEqual(json.loads((self.root / "list.json").read_bytes()), self.catalog)
        self.assertEqual(json.loads((self.root / "publishers.json").read_bytes()), self.pins)
        with self.assertRaises(FileExistsError):
            self.propose()

    def test_bad_identity_and_replay(self):
        self.proof()
        for name in ("../sample", "sample\nother", "other", "SAMPLE"):
            self.owner = name
            self.refuse()
        self.owner = "sample"
        self.pins["author_keys"]["another"] = self.key
        self.catalog["author_keys"]["another"] = self.key
        self.write()
        self.refuse()

    def test_changed_list_and_linked_proof(self):
        self.proof()
        self.catalog["aop_latest"] = "0.0.3"
        self.write()
        self.refuse()
        self.proof()
        path = self.proofs / "new.sig"
        actual = self.root / "proof"
        path.rename(actual)
        path.symlink_to(actual)
        with self.assertRaises(OSError):
            self.propose()
        self.assertFalse(self.out.exists())

    def test_renewal_needs_both_keys_and_every_release(self):
        keys = {self.owner: self.public("old")}
        self.pins["author_keys"] = self.catalog["author_keys"] = keys
        entry = dict(id="review-log", author=self.owner, repo="sample/review-log", kind="panel", releases=[])
        self.catalog["entries"].append(entry)
        replacements = []
        for i in range(2):
            digest = str(i) * 64
            version = f"1.0.{i}"
            data = ["aop-extension/v1", entry["repo"], entry["id"], entry["kind"], version,
                    "0.0.2", "0.1.0", digest, 123, []]
            payload = json.dumps(data, separators=(",", ":")).encode()
            old = self.sign("old", payload, "aop-extension").decode()
            replacements.append(self.sign("next", payload, "aop-extension"))
            self.pins["legacy"][digest] = old
            entry["releases"].append(dict(version=version, aop_min="0.0.2", aop_below="0.1.0",
                                          size=123, sha256=digest, permissions=[], signature=old))
        self.write()
        self.assertEqual(publisher.release_input(self.root, self.owner, self.key, digest), payload)
        with self.assertRaises(ValueError):
            publisher.release_input(self.root, "other", self.key, digest)
        self.proof(old="other")
        self.refuse()
        self.proof(old="old")
        self.refuse()
        for release, replacement in zip(entry["releases"], replacements):
            dest = self.proofs / (release["sha256"] + ".sig")
            dest.write_bytes(replacements[1] if replacement == replacements[0] else replacements[0])
            self.refuse()
            dest.write_bytes(replacement)
        self.propose()
        updated = json.loads((self.out / "list.json").read_bytes())
        pins = json.loads((self.out / "publishers.json").read_bytes())
        self.assertEqual(trust.migrate(updated, pins), updated)
        self.assertEqual(pins["author_keys"][self.owner],
                         [{"key": self.key}, {"key": self.public("old"), "revoked": True}])
        self.assertEqual(updated["entries"][0]["releases"][0]["sha256"], "0" * 64)
        self.assertEqual(pins["legacy"]["1" * 64], replacements[1].decode())
        self.assertEqual(json.loads((self.root / "list.json").read_bytes()), self.catalog)

    def test_verify_every_active_key_and_reject_revoked(self):
        entry = dict(id="test", repo="sample/test", author="sample", kind="panel")
        release = dict(version="1.0.0", aop_min="0.0.1", aop_below="0.1.0",
                       sha256="a"*64, size=10, permissions=[])
        release["signature"] = self.sign("old", trust.release_input(entry, release), "aop-extension").decode()
        old, new = {"key": self.public("old")}, {"key": self.key}
        trust.verify({self.owner: [new, old]}, entry, release)
        revoked = dict(old, revoked=True)
        for rows in [[new, revoked], [revoked, old], [dict(old, revoked=1)], [revoked], [], [None]]:
            with self.assertRaisesRegex(ValueError, "bad_signature"):
                trust.verify({self.owner: rows}, entry, release)

    def test_rotate_twice_and_preserve_history(self):
        older = {"key": self.public("other"), "revoked": True}
        keys = {self.owner: [{"key": self.public("old")}, older]}
        self.pins["author_keys"] = self.catalog["author_keys"] = keys
        self.write()
        with self.assertRaisesRegex(ValueError, "already registered"):
            publisher.statement(self.root, self.owner, older["key"])
        self.proof(old="old")
        self.propose()
        pins = json.loads((self.out / "publishers.json").read_bytes())
        self.assertEqual(pins["author_keys"][self.owner],
                         [{"key": self.key}, {"key": self.public("old"), "revoked": True}, older])
