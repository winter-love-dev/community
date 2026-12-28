import subprocess
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import retention


class Retention(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.repo = self.root / "src"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "file").write_text("tagged source")
        self.git("add", "file")
        self.git("commit", "-qm", "source")
        self.git("tag", "-a", "v1.0.0", "-m", "version")
        self.commit = retention.tagged(self.repo, "v1.0.0")
        self.package = self.root / "test.aopx"
        self.package.write_bytes(b"accepted package")
        self.digest = retention.digest(self.package)
        self.archive = self.root / "archive"

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=x", "-c", "user.email=x@example.org",
                        *args], check=True, capture_output=True)

    def keep(self):
        return retention.keep(self.archive, "owner/repo", "v1.0.0", self.repo,
                              self.commit, self.package, self.digest, "signature")

    def test_commit_only_and_corrupt_copy(self):
        (self.repo / "file").write_text("build result")
        (self.repo / "secret").write_text("local")
        row = self.keep()
        self.assertEqual(self.keep(), row)
        folder = self.archive / self.digest
        with tarfile.open(folder / "source.tar.gz") as src:
            self.assertEqual(src.getnames(), ["file"])
            self.assertEqual(src.extractfile("file").read(), b"tagged source")
        (folder / "package.aopx").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "retention_failed"):
            self.keep()
        self.assertEqual((folder / "package.aopx").read_bytes(), b"changed")

    def test_package_changed_during_scan(self):
        self.package.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "retention_failed"):
            self.keep()
        self.assertFalse(any(self.archive.iterdir()))

    def test_wrong_checkout_or_moved_tag(self):
        self.git("commit", "--allow-empty", "-qm", "another")
        with self.assertRaisesRegex(ValueError, "invalid_source"):
            retention.tagged(self.repo, "v1.0.0")
        self.git("tag", "-f", "v1.0.0")
        with self.assertRaisesRegex(ValueError, "retention_failed"):
            self.keep()
        self.assertFalse(self.archive.exists())
