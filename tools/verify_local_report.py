"""Verify a Linux or macOS W179 receipt against local files. Never grant store approval."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

import release_format

MAX_RELEASE = 2 << 20
MAX_TRIALS = 256 << 10
MAX_REPORT = 64 << 10
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
PEAK = dict(memory_bytes=32 << 20, fuel=50_000_000, answer_bytes=1 << 20)
SYSTEMS = {"linux": ("linux", "Linux"), "darwin": ("macos", "Darwin")}
ARCHES = {
    "Linux": {"x86_64", "aarch64", "armv7l", "armv6l", "i386", "i686", "ppc64", "ppc64le",
              "riscv64", "s390x", "loongarch64", "other"},
    "Darwin": {"arm64", "x86_64"},
}


def require(condition):
    if not condition:
        raise ValueError("inconsistent local evidence")


def integer(n, low=0, high=2**63 - 1):
    return type(n) is int and low <= n <= high


def unique(pairs):
    fields = dict(pairs)
    require(len(pairs) == len(fields))
    return fields


def invalid_number(_):
    raise ValueError("expected integer")


def obj(raw):
    doc = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_number)
    require(isinstance(doc, dict))
    return doc


def read(path, maximum):
    require(stat.S_ISREG(path.lstat().st_mode))
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    require(0 < len(raw) <= maximum)
    return raw


def executable(path):
    require(stat.S_ISREG(path.lstat().st_mode) and os.access(path, os.X_OK))
    return path.resolve(strict=True)


def host_digest(host):
    digest = sha256()
    with host.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expected_frame(frame, copy=False):
    require(frame.keys() - {"title", "copy"} == {"rows"} and isinstance(frame["rows"], list)
            and len(frame["rows"]) <= 128 and all(isinstance(s, str) and s.isprintable() for s in frame["rows"]))
    if "title" in frame:
        require(frame["title"].strip() and frame["title"].isprintable())
    if "copy" in frame:
        require(copy and len(frame["copy"].encode()) <= 4096
                and frame["copy"].replace("\t", "").replace("\n", "").isprintable())


def typed(kind, value):
    if kind == "count":
        if isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,9}", value):
            value = int(value)
        return integer(value, 0, 2**32 - 1)
    if kind == "flag":
        return type(value) is bool or value in ("true", "false")
    limit = {"text": 256, "line": 4096, "lines": 65536}[kind]
    return (isinstance(value, str) and len(value.encode()) <= limit
            and (value.replace("\t", "").replace("\n", "") if kind == "lines" else value).isprintable())


def scenario(plan, digest, panel, declared, permissions):
    require(plan.keys() - {"reasons", "restart"} == {"version", "reviewed", "sha256", "screens", "open", "steps"}
            and integer(plan["version"], 1, 1) and plan["reviewed"] is True and plan["sha256"] == digest
            and plan["screens"] == ["panel"] and not panel.keys() & {"page", "explorer", "records"})
    expected_frame(plan["open"])
    if "restart" in plan:
        expected_frame(plan["restart"])
    reasons = plan.get("reasons", {})
    require(reasons.keys() <= declared.keys())
    for pair in reasons.values():
        require(isinstance(pair, list) and len(pair) == 2 and pair[0] in permissions and pair[1].strip()
                and pair[1].isprintable() and len(pair[1].encode()) <= 256)
    require({p[0] for p in reasons.values()} == set(permissions))
    steps = plan["steps"]
    require(isinstance(steps, list) and len(steps) <= 64)
    covered, storage = set(), 0
    for step in steps:
        require(step.keys() == {"intent", "args", "expect"})
        name, args = step["intent"], step["args"]
        schema = declared[name]
        require(args.keys() == schema.keys() and len(json.dumps(args).encode()) <= 8192
                and all(typed(kind, args[key]) for key, kind in schema.items()))
        grant = reasons[name][0] if name in reasons else None
        expected_frame(step["expect"], grant == "clipboard_write")
        storage += grant == "storage"
        covered.add(name)
    require(covered == declared.keys())
    return len(steps), storage


def expected(package, host, trials):
    release = obj(package.decode())
    digest = sha256(package).hexdigest()
    info = release_format.signed_file(release, digest, len(package))
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,95}", info["id"]) and info["kind"].strip()
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", info["version"]))
    target, system = SYSTEMS[sys.platform]
    targets = info.get("platforms")
    if targets is None or targets == []:
        targets = [target]
    require(isinstance(targets, list) and target in targets and set(targets) <= {"linux", "macos", "windows"}
            and len(set(targets)) == len(targets))
    grants = info["permissions"]
    require(isinstance(grants, list) and all(isinstance(s, str) and s.strip() for s in grants)
            and len(set(grants)) == len(grants))
    scope = "install" if info["kind"] != "panel" else "panel" if trials is None else "scenario"
    row = dict(system=system, mode="external", scope=scope, release_sha256=digest, host_sha256=host_digest(host),
               steps=["install"], denials=len(grants), intents=0, bad_arguments=0,
               not_run=["screen_render", "store_approval"], display="headless", screen_scale=None)
    storage = 0
    if scope == "install":
        require(trials is None)
        row["not_run"].append("external_commands")
    else:
        files = release["files"]
        panel = obj(files["panel.json"])
        require(panel["type"] == "list" and set(grants) <= {"storage", "clipboard_write"})
        declared = {}
        if "logic" in panel:
            logic = panel["logic"]
            require(logic["module"] == "logic.wasm.hex" and isinstance(logic["intents"], list)
                    and 1 <= len(logic["intents"]) <= 16)
            for intent in logic["intents"]:
                name, args = intent["name"], intent.get("args", {})
                require(NAME.fullmatch(name) and name != "refresh" and name not in declared and len(args) <= 8
                        and all(NAME.fullmatch(k) and kind in ("count", "flag", "text", "line", "lines")
                                for k, kind in args.items()))
                declared[name] = args
            digits = files["logic.wasm.hex"].strip()
            require(re.fullmatch("[0-9a-fA-F]+", digits))
            module = bytes.fromhex(digits)
            require(module.startswith(b"\0asm\x01\0\0\0") and 8 < len(module) <= 1 << 20)
        else:
            require(not grants and "logic.wasm.hex" not in files)
        row["bad_arguments"] = len(declared)
        row["steps"].append("open")
        if trials is None:
            row["not_run"].append("functional_scenarios")
        else:
            row["trials_sha256"] = sha256(trials).hexdigest()
            row["intents"], storage = scenario(obj(trials.decode()), digest, panel, declared, grants)
            row["steps"].append("scenario")
            if declared:
                row["replay"] = dict(module_sha256=sha256(module).hexdigest(), calls=row["intents"] + 1)
        row["steps"].append("close")
    row["steps"] += ["restart", "remove"]
    return row, storage


def checked(raw, row, storage, *, wrapper=False):
    require(len(raw) <= MAX_REPORT)
    doc = obj(raw.decode())
    if wrapper or "verification" in doc:
        require(doc.keys() == {"command", "exit", "outcome", "payload", "output", "verification"}
                and doc["command"] == "aopw extension verify" and integer(doc["exit"], 0, 0)
                and doc["outcome"] == "ok" and doc["payload"] == {"findings": []} and doc["output"] == [])
        doc = doc["verification"]
    require(doc.pop("ok") is True and doc.pop("approval") is False)
    require(all(integer(doc[k], 0, 64) for k in ("intents", "bad_arguments", "denials"))
            and integer(doc["writes"], 1 if storage else 0, storage) and doc["arch"] in ARCHES[row["system"]]
            and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}", doc["os_release"])
            and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8}){2}", doc["aop_version"]))
    # The two wall-clock intervals must be measured on each run, but can vary.
    if row["scope"] != "install":
        require(integer(doc.pop("open_ns"), 1) and integer(doc.pop("quiet_ms"), 1000))
    if "replay" in row:
        replay = doc["replay"]
        peak = replay["peak"]
        require(integer(replay["calls"], 1, 65) and peak.keys() == PEAK.keys()
                and all(integer(peak[k], 1, maximum) for k, maximum in PEAK.items())
                and replay == dict(row["replay"], peak=peak))
    require(doc.keys() == row.keys() | {"arch", "os_release", "aop_version", "writes"}
            and all(doc[k] == v for k, v in row.items() if k != "replay"))
    return doc


def rerun(aopw, host, package, trials, scope):
    # Only explicitly selected executables. Pass copies of the exact reviewed bytes.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        file = folder / "release.aopx"
        file.write_bytes(package)
        tool = executable(aopw)
        command = [tool, "extension", "verify", "package" if scope == "install" else "panel",
                   "--file", file, "--aop", host]
        if sys.platform == "darwin":
            # Apple's /usr/bin/python3 may lack the verifier's standard-library
            # APIs. Reuse our trusted interpreter without extending PATH.
            with tool.open("rb") as source:
                if source.readline(64).rstrip() == b"#!/usr/bin/env python3":
                    command[:0] = [sys.executable, "-I", "-B"]
        if trials is not None:
            plan = folder / "trials.json"
            plan.write_bytes(trials)
            command.extend(["--trials", plan])
        command.append("--json")
        language = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                cwd=tmp, timeout=270, check=True,
                                env=dict(PATH="/usr/bin:/bin", HOME=tmp, LANG=language, PYTHONNOUSERSITE="1"))
        require(result.returncode == 0)
        return result.stdout


def verify(package, report, host, *, trials=None, aopw=None, inspect_only=False):
    require(sys.platform in SYSTEMS and (aopw is None) == inspect_only)
    host = executable(host)
    raw = read(package, MAX_RELEASE)
    plan = None if trials is None else read(trials, MAX_TRIALS)
    row, storage = expected(raw, host, plan)
    prior = checked(read(report, MAX_REPORT), row, storage)
    if not inspect_only:
        current = rerun(aopw, host, raw, plan, row["scope"])
        require(checked(current, row, storage, wrapper=True) == prior)
    return dict(ok=not inspect_only, approval=False, files_match=True, rerun=not inspect_only,
                scope=row["scope"], release_sha256=row["release_sha256"], not_run=row["not_run"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("package", "report", "host", "trials"):
        parser.add_argument("--" + name, type=Path, required=name != "trials")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--aopw", type=Path, help="trusted local Aoper checkout's aopw executable")
    modes.add_argument("--inspect-only", action="store_true", help="compare files only and exit incomplete")
    args = parser.parse_args(argv)
    try:
        result = verify(**vars(args))
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError,
            subprocess.SubprocessError):
        result = dict(ok=False, approval=False, reason="local_verification_failed")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 4


if __name__ == "__main__":
    sys.exit(main())
