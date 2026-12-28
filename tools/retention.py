"""Keep a release with its tagged source outside the publisher's repository."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            value.update(chunk)
    return value.hexdigest()


def git(checkout, *args, stdout=subprocess.PIPE):
    return subprocess.run(["git", "--no-replace-objects", "-C", checkout, *args], timeout=120,
                          check=True, stdout=stdout, stderr=subprocess.PIPE,
                          env={"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
                               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}).stdout


def tagged(checkout, tag, require_head=True):
    if not re.fullmatch(r"[a-z0-9.-]+", tag):
        raise ValueError("invalid_source")
    commit = git(checkout, "rev-parse", "--verify", "refs/tags/" + tag + "^{commit}")
    if require_head and commit != git(checkout, "rev-parse", "--verify", "HEAD"):
        raise ValueError("invalid_source")
    return commit.decode("ascii").strip()


def keep(root, repo, tag, checkout, commit, package, sha256, signature):
    """Commit one complete directory. Existing copies must still match their receipt."""
    if (not re.fullmatch("[a-f0-9]{64}", sha256) or not signature
            or commit != tagged(checkout, tag, require_head=False)):
        raise ValueError("retention_failed")
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = root / sha256
    receipt = dict(repo=repo, tag=tag, commit=commit, sha256=sha256)
    if dest.exists():
        previous = json.loads((dest / "receipt.json").read_bytes())
        if (previous != dict(receipt, source_sha256=digest(dest / "source.tar.gz"))
                or digest(dest / "package.aopx") != sha256 or digest(package) != sha256
                or not (dest / "catalog.sig").stat().st_size):
            raise ValueError("retention_failed")
        return previous
    with tempfile.TemporaryDirectory(dir=root) as work:
        stage = Path(work) / "release"
        stage.mkdir(mode=0o700)
        shutil.copyfile(package, stage / "package.aopx")
        if digest(stage / "package.aopx") != sha256:
            raise ValueError("retention_failed")
        source = stage / "source.tar.gz"
        with source.open("xb") as out:
            git(checkout, "archive", "--format=tar.gz", commit, stdout=out)
        receipt["source_sha256"] = digest(source)
        (stage / "catalog.sig").write_bytes(signature.encode())
        (stage / "receipt.json").write_text(json.dumps(receipt, sort_keys=True) + "\n")
        stage.rename(dest)
    return receipt
