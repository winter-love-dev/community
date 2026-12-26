"""EXT-CATALOG-01 C20. Resolve a single verified Linux checker for the scan job."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


ARCHIVE = "aop-linux-x86_64.tar.gz"


def release(meta):
    tag = meta.get("tag_name", "")
    if not re.fullmatch(r"v?(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", tag):
        raise ValueError("Expected a stable version tag for the Aoper checker")
    assets = [a for a in meta.get("assets", []) if a.get("name") == ARCHIVE]
    if len(assets) != 1:
        raise ValueError("Expected exactly one " + ARCHIVE + " on the latest release")
    digest = assets[0].get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Missing release asset SHA-256")
    return tag, digest[7:]


def unpack(archive, expected, output):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Checker archive hash mismatch")
    with tarfile.open(archive, "r:gz") as bundle:
        files = [m for m in bundle if m.name in ("aop", "./aop")]
        if len(files) != 1 or not files[0].isfile() or not files[0].size:
            raise ValueError("Expected one regular aop executable")
        with bundle.extractfile(files[0]) as src, output.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    output.chmod(0o700)


def fetch(repo, output):
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*", repo):
        raise ValueError("Set AOP_REPO to the owner/repository providing the released checker")
    meta = subprocess.check_output(["gh", "api", "repos/" + repo + "/releases/latest"])
    tag, digest = release(json.loads(meta))
    with tempfile.TemporaryDirectory() as work:
        subprocess.run(["gh", "release", "download", tag, "-R", repo, "-p", ARCHIVE, "-D", work],
                       check=True, timeout=300, stdout=subprocess.DEVNULL)
        unpack(Path(work) / ARCHIVE, digest, output)
    return tag.removeprefix("v")


if __name__ == "__main__":
    try:
        print(fetch(os.environ.get("AOP_REPO", ""), Path(sys.argv[1])))
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as error:
        reason = str(error) if type(error) is ValueError else "Could not fetch or open the released checker"
        sys.exit("::error title=Catalog scan blocked::" + reason)
