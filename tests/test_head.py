import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import head


class Head(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(root)
        self.keys = []
        for name in ("primary", "spare", "outsider"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", name], check=True)
            self.keys.append(Path(name+".pub").read_text().strip())
        self.public = self.keys[:2]
        remote = mock.patch.object(head, "REMOTE", str(root))
        remote.start()
        self.addCleanup(remote.stop)
        head.git("init", "-qb", "main")
        self.raw = (json.dumps(dict(entries=[], removed=[], official_owners=[], author_keys={},
                                    aop_latest="0.0.1")) + "\n").encode()
        Path("list.json").write_bytes(self.raw)
        Path("publishers.json").write_text('{"author_keys":{},"legacy":{}}')
        self.tip = self.publish("list.json", "publishers.json")

    def publish(self, *paths):
        head.git("add", *paths)
        head.git("-c", "user.name=x", "-c", "user.email=x@example.org", "commit", "-qm", "publish")
        return head.published()

    def sign(self, text, name="primary", namespace="aop-list"):
        return subprocess.check_output(["ssh-keygen", "-q", "-Y", "sign", "-n", namespace, "-f", name],
                                       input=text.encode()).decode()

    def test_publish_then_add_blocks_without_rebuilding(self):
        text = head.prepare(self.tip, self.public, moved="https://store.example/head.json")
        old = json.loads(text)
        self.assertEqual(old["list"], {"url": head.RAW+self.tip+"/list.json",
                                       "sha256": hashlib.sha256(self.raw).hexdigest()})
        head.seal(self.tip, text, self.sign(text), self.public)
        nxt = self.publish("head.json")
        self.assertEqual(head.previous(nxt, self.public), old)
        rows = [dict(id="whole", reason="취약점"), dict(id="one", reason="security", version="1.0.0", sha256="3"*64)]
        with mock.patch.object(head, "catalog", side_effect=AssertionError):
            update = head.prepare(nxt, self.public, rows)
        self.assertEqual(json.loads(update), dict(old, serial=2, blocks=rows))
        head.seal(nxt, update, self.sign(update, "spare"), self.public)
        final = self.publish("head.json")
        self.assertEqual(json.loads(head.prepare(final, self.public)), dict(old, serial=3, blocks=rows))
        with self.assertRaises(ValueError):
            head.seal(final, head.prepare(final, self.public), self.sign(text), self.public)
        self.assertEqual(head.previous(final, self.public)["serial"], 2)

    def test_refuse_wrong_namespace_unknown_key_and_tampering(self):
        text = head.prepare(self.tip, self.public)
        for sig in [self.sign(text, "outsider"), self.sign(text+" "), self.sign(text, namespace="aop-extension")]:
            with self.assertRaisesRegex(ValueError, "invalid head signature"):
                head.seal(self.tip, text, sig, self.public)
            self.assertFalse(Path("head.json").exists())
        with self.assertRaises(ValueError):
            head.seal("a"*40, text, self.sign(text), self.public)
        self.assertFalse(Path("head.json").exists())

    def test_dirty_checkout_and_deleted_history(self):
        Path("list.json").write_bytes(self.raw+b" ")
        with self.assertRaises(ValueError):
            head.published()
        Path("list.json").write_bytes(self.raw)
        text = head.prepare(self.tip, self.public)
        head.seal(self.tip, text, self.sign(text), self.public)
        self.publish("head.json")
        Path("head.json").unlink()
        tip = self.publish("head.json")
        with self.assertRaisesRegex(ValueError, "restore"):
            head.prepare(tip, self.public)

    def test_reject_incomplete_or_oversized_updates(self):
        with self.assertRaises(ValueError):
            head.prepare(self.tip, self.public, [dict(id="one", reason="security")])
        text = head.prepare(self.tip, self.public)
        head.seal(self.tip, text, self.sign(text), self.public)
        tip = self.publish("head.json")
        for row in [None, {}, dict(id="abc"), dict(id="abc", version="1.0.1", reason="bug"),
                    dict(id="a", reason="bug", sha256="a"*64), dict(id="a", reason="한"*90000),
                    dict(id="a", reason="bug", version="1", sha256="0"*64)]:
            with self.assertRaises(ValueError):
                head.prepare(tip, self.public, [row])
        for moved in ["file:///tmp", "http://test", "https://", "https://a/\nx", "https://user@host"]:
            with self.assertRaises(ValueError):
                head.prepare(tip, self.public, moved=moved)
        with self.assertRaises(ValueError):
            head.validate(dict(json.loads(text), serial=2**64))
