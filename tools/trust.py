"""EXT-CATALOG-01 C5. Only the trusted repository pins publisher keys."""
import copy
import json
from pathlib import Path
import re
import subprocess
import tempfile

import listing


def release_input(entry, release):
    values = ["aop-extension/v1", entry["repo"], entry["id"], entry["kind"]]
    values.extend(release[k] for k in ("version", "aop_min", "aop_below", "sha256", "size", "permissions"))
    return json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()


def verify(keys, entry, release):
    owner = entry["author"]
    key = keys.get(owner, "")
    sig = release.get("signature")
    if (not re.fullmatch(r"ssh-ed25519 [a-zA-Z0-9+/=]{32,256}", key)
            or not entry["repo"].startswith(owner + "/")
            or not isinstance(sig, str) or len(sig) > 4096 or not sig.startswith("-----BEGIN SSH SIGNATURE-----")):
        raise ValueError("bad_signature")
    with tempfile.TemporaryDirectory() as temp:
        allowed, signature = Path(temp)/"allowed", Path(temp)/"signature"
        allowed.write_text("publisher " + key + "\n")
        signature.write_text(sig)
        result = subprocess.run(["ssh-keygen", "-Y", "verify", "-n", "aop-extension", "-I", "publisher",
                                 "-f", allowed, "-s", signature], timeout=10, capture_output=True,
                                input=release_input(entry, release))
        if result.returncode:
            raise ValueError("bad_signature")


def migrate(current, pins):
    result = copy.deepcopy(current)
    for entry in result["entries"]:
        for group in listing.groups(entry):
            for release in group["releases"]:
                if not release.get("signature"):
                    release["signature"] = pins["legacy"].get(release["sha256"])
                verify(pins["author_keys"], group, release)
    result["author_keys"] = pins["author_keys"]
    return result
