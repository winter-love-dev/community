"""EXT-CATALOG-01 C5. Only the trusted repository pins publisher keys."""
import copy
import json
from pathlib import Path
import re
import subprocess
import tempfile

import listing
import release_format


def release_input(entry, release):
    fmt = release_format.version(release)
    fields = release_format.V2 if fmt == 2 else release_format.V1
    values = [f"aop-extension/v{fmt}", entry["repo"], entry["id"], entry["kind"]]
    values.extend(release[k] for k in fields)
    return json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()


def history(value):
    """L9: key rows are newest first. A revoked key cannot reappear further down."""
    rows = [{"key": value}] if isinstance(value, str) else value
    if not isinstance(rows, list) or not rows:
        raise ValueError("bad_signature")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("key"), str)
                or not re.fullmatch(r"ssh-ed25519 [a-zA-Z0-9+/=]{32,256}", row["key"])
                or type(row.get("revoked", False)) is not bool or row["key"] in seen):
            raise ValueError("bad_signature")
        seen.add(row["key"])
    return rows


def active(value):
    keys = [row["key"] for row in history(value) if not row.get("revoked")]
    if not keys:
        raise ValueError("bad_signature")
    return keys


def verify(keys, entry, release):
    owner = entry["author"]
    allowed_keys = active(keys.get(owner))
    sig = release.get("signature")
    if (not entry["repo"].startswith(owner + "/")
            or not isinstance(sig, str) or len(sig) > 4096 or not sig.startswith("-----BEGIN SSH SIGNATURE-----")):
        raise ValueError("bad_signature")
    with tempfile.TemporaryDirectory() as temp:
        allowed, signature = Path(temp)/"allowed", Path(temp)/"signature"
        allowed.write_text("".join("publisher " + key + "\n" for key in allowed_keys))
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
