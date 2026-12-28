"""EXT-FORMAT-01 F1–F8 and EXT-NAMING-01 N1–N6."""
from datetime import date
import re

TERMS = ("format", "api", "needs", "licence", "policy")
V1 = ("version", "aop_min", "aop_below", "sha256", "size", "permissions")
V2 = ("version", "format", "api", "needs", "aop_min", "sha256", "size", "permissions", "licence", "policy")
LICENCES = frozenset("""
0BSD AGPL-3.0 AGPL-3.0-only AGPL-3.0-or-later Apache-2.0 BSD-2-Clause BSD-3-Clause EPL-2.0
GPL-3.0 GPL-3.0-only GPL-3.0-or-later ISC LGPL-3.0 LGPL-3.0-only LGPL-3.0-or-later MIT MPL-2.0 OFL-1.1
""".split())


def version(row):
    value = row.get("format", 1)
    if type(value) is not int or value not in (1, 2):
        raise ValueError("bad_format")
    return value


def terms(row):
    if version(row) == 1:
        if any(k in row for k in TERMS[1:]) or not row.get("aop_below"):
            raise ValueError("bad_format")
        return {"aop_below": row["aop_below"]}
    api, needs, policy = row.get("api"), row.get("needs"), row.get("policy")
    if (row.get("aop_below", "") != "" or type(api) is not int or not 1 <= api <= 65535
            or not isinstance(needs, list) or len(needs) > 16
            or not all(isinstance(n, str) and re.fullmatch("[a-z0-9_]{1,40}", n) for n in needs)
            or len(set(needs)) != len(needs) or not isinstance(row.get("licence"), str)
            or row["licence"] not in LICENCES or not isinstance(policy, str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", policy)):
        raise ValueError("bad_format")
    try:
        date.fromisoformat(policy)
    except ValueError as error:
        raise ValueError("bad_format") from error
    return {k: row[k] for k in TERMS}


def signed_file(package, digest, size):
    manifest = package["manifest"]
    fmt = version(package)
    if not isinstance(manifest, dict) or "format" in manifest or (fmt == 2 and "aop_below" in manifest):
        raise ValueError("bad_format")
    row = dict(manifest, format=fmt, sha256=digest, size=size)
    if fmt == 2:
        row.setdefault("needs", [])
    terms(row)
    return row


def confirm(file, report):
    if terms(file) != terms(report) or any(
            report.get(k) != file[k] for k in ("id", "version", "permissions", "aop_min", "sha256", "size")):
        raise ValueError("manifest_mismatch")
    if type(report["size"]) is not int:
        raise ValueError("manifest_mismatch")


def looks_like(ident):
    return (ident.replace("-", "").replace("_", "").replace("rn", "m").replace("vv", "w")
            .translate(str.maketrans("01i5", "olls")))


def conflict(catalog, ident, repo):
    if any(e["id"] == ident and e["repo"] == repo for e in catalog["entries"]):
        return None
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", ident) or len(ident) > 40:
        return "invalid_id", ident
    held = [e["id"] for e in catalog["entries"] if e["repo"] != repo]
    held.extend(r["id"] for r in catalog["removed"] if "version" not in r)
    if ident in held:
        return "id_taken", ident
    like = next((name for name in held if looks_like(name) == looks_like(ident)), None)
    if like:
        return "id_like", like
    return None
