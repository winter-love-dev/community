"""EXT-LIST-TRUST-01. Run at the root of a clean, published community checkout."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

import bot
import trust

REPO = "winter-love-dev/community"
REMOTE = f"https://github.com/{REPO}.git"
RAW = f"https://raw.githubusercontent.com/{REPO}/"
LIMIT = 256 * 1024


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], timeout=60)


def published():
    ref = "refs/heads/main"
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("fetch full history to check earlier heads")
    tip = git("rev-parse", "--verify", "HEAD").decode().strip()
    if (not re.fullmatch("[0-9a-f]{40}", tip)
            or git("ls-remote", "--exit-code", REMOTE, ref).decode().split() != [tip, ref]
            or git("status", "--porcelain", "--", "head.json", "list.json", "publishers.json")):
        raise ValueError("start with a clean checkout of published main")
    return tip


def address(url):
    if (not isinstance(url, str) or not re.fullmatch(r"https://[!-~]{1,504}", url)
            or not urlsplit(url).hostname or "@" in urlsplit(url).netloc or "\\" in url):
        raise ValueError("invalid HTTPS address")


def blocks(rows):
    if not isinstance(rows, list):
        raise ValueError("expected an array of blocks")
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not bot.ID.fullmatch(row["id"]) or ("sha256" in row) != ("version" in row)):
            raise ValueError("invalid block")
        if "version" in row and (not isinstance(row["version"], str) or not row["version"].isascii()
                                 or not bot.SEMVER.fullmatch(row["version"])
                                 or any(int(part) > 2**32 - 1 for part in row["version"].split("."))
                                 or not isinstance(row["sha256"], str)
                                 or not re.fullmatch("[0-9a-fA-F]{64}", row["sha256"])):
            raise ValueError("invalid release block")
    return rows


def validate(body):
    if (not isinstance(body, dict) or type(body.get("format")) is not int or body["format"] != 1
            or type(body.get("serial")) is not int or not 0 < body["serial"] < 2**64):
        raise ValueError("invalid format or serial")
    if "moved" in body:
        address(body["moved"])
    item = body.get("list")
    if (not isinstance(item, dict) or not isinstance(item.get("sha256"), str)
            or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
        raise ValueError("invalid list")
    address(item.get("url"))
    blocks(body.get("blocks", []))


def verify(envelope, public):
    text, sig = envelope["signed"], envelope["signature"]
    if (not isinstance(text, str) or len(text.encode()) > LIMIT or not isinstance(sig, str)
            or len(sig) > 4096 or not sig.startswith("-----BEGIN SSH SIGNATURE-----")):
        raise ValueError("invalid envelope")
    keys = trust.active([{"key": key} for key in public])
    with tempfile.TemporaryDirectory() as folder:
        allowed, signature = Path(folder)/"allowed", Path(folder)/"signature"
        allowed.write_bytes("".join("store " + key + "\n" for key in keys).encode())
        signature.write_bytes(sig.encode())
        result = subprocess.run(["ssh-keygen", "-Y", "verify", "-n", "aop-list", "-I", "store",
                                 "-f", allowed, "-s", signature], input=text.encode(), capture_output=True, timeout=10)
        if result.returncode:
            raise ValueError("invalid head signature")
    body = json.loads(text)
    validate(body)
    return body


def previous(tip, public):
    if git("ls-tree", "--name-only", tip, "--", "head.json"):
        return verify(json.loads(git("show", tip + ":head.json")), public)
    if git("log", "-1", "--format=%H", tip, "--", "head.json"):
        raise ValueError("restore the missing head before continuing")
    return None


def catalog(tip):
    commit = git("log", "-1", "--format=%H", tip, "--", "list.json").decode().strip()
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("missing list commit")
    raw = git("show", commit + ":list.json")
    if raw != git("show", tip + ":list.json"):
        raise ValueError("published list changed")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "list.json"
        path.write_bytes(raw)
        (Path(tmp)/"publishers.json").write_bytes(git("show", tip + ":publishers.json"))
        with contextlib.redirect_stdout(sys.stderr):
            bot.validate(path, tmp)
    return dict(url=RAW + commit + "/list.json", sha256=hashlib.sha256(raw).hexdigest())


def prepare(tip, public, additions=None, moved=None):
    old = previous(tip, public)
    body = dict(old or {"format": 1, "serial": 0, "blocks": []})
    body["serial"] += 1
    if additions is not None:
        if not old or not blocks(additions) or moved is not None:
            raise ValueError("emergency updates only append blocks to a signed head")
        rows = list(old.get("blocks", []))
        for row in additions:
            if not isinstance(row.get("reason"), str) or not row["reason"].strip() or row in rows:
                raise ValueError("supply a new block with a reason")
            rows.append(row)
        body["blocks"] = rows
    else:
        body["list"] = catalog(tip)
        if moved is not None:
            body["moved"] = moved
    validate(body)
    text = json.dumps(body, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if len(text.encode()) > LIMIT:
        raise ValueError("signed text exceeds 256 KiB")
    return text


def seal(tip, text, sig, public):
    envelope = dict(signed=text, signature=sig)
    verify(envelope, public)
    if tip != published():
        raise ValueError("main changed while signing")
    with tempfile.TemporaryDirectory(dir=".") as work:
        temp = Path(work) / "head.json"
        temp.write_bytes((json.dumps(envelope, ensure_ascii=False, indent=1) + "\n").encode())
        temp.replace("head.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "seal", "sign", "verify"])
    parser.add_argument("--add-blocks", type=Path, help="append urgent removals, keeping the current list")
    parser.add_argument("--moved", help="new HTTPS address of head.json")
    parser.add_argument("--key", type=Path, default=Path.home()/".ssh/aoper-list")
    parser.add_argument("--public", type=Path, action="append", help="trusted public key file, repeat for spare")
    parser.add_argument("--signature", type=Path, help="detached signature for seal")
    args = parser.parse_args()
    if bool(args.signature) != (args.command == "seal"):
        parser.error("use --signature with seal only")
    if args.command == "verify" and (args.add_blocks or args.moved):
        parser.error("verify takes no changes")
    try:
        if not __debug__:
            raise ValueError("run Python with checks enabled")
        tip = published()
        public = [" ".join(p.read_text().split()[:2]) for p in args.public or [Path(str(args.key) + ".pub")]
                  if p.exists() or args.public]
        if args.command == "verify":
            old = previous(tip, public)
            if not old:
                raise ValueError("no published head")
            match = re.fullmatch(re.escape(RAW) + r"([a-f0-9]{40})/list\.json", old["list"]["url"])
            if not match or hashlib.sha256(git("show", match[1]+":list.json")).hexdigest() != old["list"]["sha256"]:
                raise ValueError("cannot confirm the list pinned by this head")
            print(json.dumps(old, indent=2, ensure_ascii=False))
            return
        additions = None
        if args.add_blocks:
            additions = blocks(json.loads(args.add_blocks.read_bytes()))
        text = prepare(tip, public, additions, args.moved)
        if args.command == "prepare":
            sys.stdout.buffer.write(text.encode())
            return
        if args.command == "sign":
            trust.active([{"key": key} for key in public])
            sig = subprocess.check_output(["ssh-keygen", "-Y", "sign", "-n", "aop-list", "-f", args.key],
                                          input=text.encode(), timeout=180).decode()
        else:
            sig = args.signature.read_bytes().decode()
        seal(tip, text, sig, public)
        print("Review head.json, then commit and push it separately.")
    except (OSError, ValueError, KeyError, TypeError, AssertionError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
