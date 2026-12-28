"""Prepare an offline key proposal for review. Never modifies the input catalog."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

import listing
import trust


def read(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise ValueError("regular file required")
        data = src.read(limit + 1)
        if len(data) > limit:
            raise ValueError("file exceeds size limit")
        return data


def request(root, owner, public):
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?", owner):
        raise ValueError("use the lowercase publisher account")
    if not re.fullmatch(r"ssh-ed25519 [a-zA-Z0-9+/=]{32,256}", public):
        raise ValueError("supply one public key without a comment")
    pins = json.loads(read(root / "publishers.json", 8 << 20))
    raw = read(root / "list.json", 32 << 20)
    catalog = json.loads(raw)
    if trust.migrate(catalog, pins) != catalog:
        raise ValueError("finish the existing catalog transition first")
    keys = pins["author_keys"]
    registered = {r["key"] for value in keys.values() for r in trust.history(value)}
    if public in registered or any(k.lower() == owner and k != owner for k in keys):
        raise ValueError("key or account already registered")
    current = trust.active(keys[owner])[0] if owner in keys else None
    body = ["aoper-publisher/v1", owner, current, public, hashlib.sha256(raw).hexdigest()]
    return json.dumps(body, separators=(",", ":")).encode(), catalog, pins


def statement(root, owner, public):
    return request(root, owner, public)[0]


def owned(catalog, owner):
    return [group for entry in catalog["entries"] for group in listing.groups(entry) if group["author"] == owner]


def release_input(root, owner, public, digest):
    _, catalog, _ = request(root, owner, public)
    items = [trust.release_input(group, release) for group in owned(catalog, owner)
             for release in group["releases"] if release["sha256"] == digest]
    if len(items) != 1:
        raise ValueError("select one existing release of this publisher")
    return items[0]


def proof(public, message, path):
    if not path.is_file():
        raise ValueError("missing " + path.name)
    signature = read(path, 4096)
    with tempfile.TemporaryDirectory() as tmp:
        allowed, saved = Path(tmp) / "allowed", Path(tmp) / "proof"
        allowed.write_text("publisher " + public + "\n")
        saved.write_bytes(signature)
        check = subprocess.run(["ssh-keygen", "-Y", "verify", "-n", "aoper-publisher", "-I", "publisher",
                                "-f", allowed, "-s", saved], input=message, timeout=10, capture_output=True)
        if check.returncode:
            raise ValueError("invalid " + path.name)


def prepare(root, owner, public, proofs, out):
    message, catalog, pins = request(root, owner, public)
    proof(public, message, proofs / "new.sig")
    previous = pins["author_keys"].get(owner)
    if previous:
        current = trust.active(previous)[0]
        proof(current, message, proofs / "old.sig")
        rows = [dict(row, revoked=True) if row["key"] == current else row for row in trust.history(previous)]
        pins["author_keys"][owner] = [{"key": public}, *rows]
    else:
        pins["author_keys"][owner] = public
    for entry in owned(catalog, owner):
        for release in entry["releases"]:
            digest = release["sha256"]
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("invalid package digest")
            replacement = proofs / (digest + ".sig")
            if not replacement.is_file():
                raise ValueError("missing " + replacement.name)
            release["signature"] = read(replacement, 4096).decode()
            trust.verify({owner: public}, entry, release)
            if digest in pins["legacy"]:
                pins["legacy"][digest] = release["signature"]
    updated = trust.migrate(catalog, pins)
    if out.exists() or out.is_symlink():
        raise FileExistsError(str(out))
    with tempfile.TemporaryDirectory(dir=out.parent) as work:
        candidate = Path(work) / "candidate"
        candidate.mkdir()
        for name, value in [("list", updated), ("publishers", pins)]:
            (candidate / (name + ".json")).write_text(
                json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        candidate.rename(out)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("owner")
    cli.add_argument("public_key", type=Path)
    cli.add_argument("--root", type=Path, default=Path("."))
    cli.add_argument("--proofs", type=Path)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--release", metavar="SHA256")
    a = cli.parse_args()
    if a.release is not None and a.proofs:
        cli.error("generate inputs before preparing a proposal")
    if bool(a.proofs) != bool(a.out):
        cli.error("use --proofs and --out together")
    try:
        key = read(a.public_key, 512).decode().strip()
        if a.proofs:
            prepare(a.root, a.owner, key, a.proofs, a.out)
        elif a.release is not None:
            sys.stdout.buffer.write(release_input(a.root, a.owner, key, a.release))
        else:
            sys.stdout.buffer.write(statement(a.root, a.owner, key))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
