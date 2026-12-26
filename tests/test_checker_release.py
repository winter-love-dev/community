"""EXT-CATALOG-01 C20. The publishing job never runs with an unknown checker."""
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import checker_release as checker


class Supply(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "aop"
        self.archive = self.root / checker.ARCHIVE

    def bundle(self, names):
        with tarfile.open(self.archive, "w:gz") as tar:
            for name in names:
                entry = tarfile.TarInfo(name)
                if name == "link":
                    entry.name = "aop"
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = "other"
                else:
                    entry.size = 4
                tar.addfile(entry, io.BytesIO(b"test"))
        return hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def test_missing_source_blocks_before_any_download(self):
        with patch.object(checker.subprocess, "check_output") as get:
            for source in ["", "repo", "user/private/path", "user/.."]:
                with self.assertRaisesRegex(ValueError, "AOP_REPO"):
                    checker.fetch(source, self.output)
            get.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_publish_requires_stable_identifiable_release(self):
        asset = {"name": checker.ARCHIVE, "digest": "sha256:" + "c"*64}
        for tag, assets in [("latest", [asset]), ("v1.0.0", []), ("v1.0.0", [asset, asset]),
                            ("1.2.3", [dict(asset, digest=None)])]:
            with self.assertRaises(ValueError):
                checker.release(dict(tag_name=tag, assets=assets))
        self.assertEqual(checker.release(dict(tag_name="v0.0.2", assets=[asset])), ("v0.0.2", "c"*64))

    def test_no_execution_or_extraction_on_mismatch_or_alias(self):
        self.bundle(["aop"])
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            checker.unpack(self.archive, "0"*64, self.output)
        for files in [["other"], ["aop", "./aop"], ["link"]]:
            with self.assertRaises(ValueError):
                checker.unpack(self.archive, self.bundle(files), self.output)
        self.assertFalse(self.output.exists())

    def test_only_regular_checker_is_extracted(self):
        digest = self.bundle(["./aop", "other"])
        checker.unpack(self.archive, digest, self.output)
        self.assertEqual(self.output.read_bytes(), b"test")
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.root / "other").exists())
