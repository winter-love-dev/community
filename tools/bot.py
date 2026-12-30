"""The list bot (EXT-CATALOG-01 C14, C21, C23-C25, C64-C68). A maintainer runs it by hand (README, "Run a scan").

  python3 tools/bot.py scan --out out/        # read-only: find, check, re-check, hand off; writes out/list.json
                                              # and out/comments.json, never touches the network with write rights

Publishing is a separate step: validate out/, commit the list, and post out/comments.json on this repository's
takeover issues. Authors' build commands run during the scan, so scan with a read-only token."""
import argparse
import hashlib
from pathlib import Path
import trust
import release_format
import identity
import retention
import alert_declarations
import declarations
import opening_review
import awc_review
import listing
import pictures
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

import shutil
import subprocess

ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")

TOPIC = "aop-extension"
DAY = 86400
UNFIT_DAYS = 30
HANDOFF_WAIT_DAYS = 30
FIELD = re.compile(r"^\s*(entry|fork|upstream)\s*:\s*(\S+)\s*$", re.M)


class Source(dict):
    """A root chosen by the list repository. JSON fields cannot set the build directory."""

    def __init__(self, row, folder):
        super().__init__(row)
        self.folder = folder

    def directory(self, checkout):
        root = Path(checkout).resolve()
        directory = root / self.folder
        if not directory.is_relative_to(root) or directory.resolve() != directory:
            raise ValueError("invalid_source")
        if (directory / "aop-extension.json").is_symlink():
            raise ValueError("invalid_source")
        return str(directory)


class GitHub:
    """Read-only GitHub REST access; the token only raises the rate limit."""

    def __init__(self, token=None, sources=None):
        self.token = token
        self.sources = sources or {}
        for folders in self.sources.values():
            if not all(re.fullmatch("official/[a-z0-9_-]+", folder) for folder in folders):
                raise ValueError("invalid_source")

    def get(self, path, raw=False):
        url = path if path.startswith("https://") else "https://api.github.com/" + path
        headers = {"User-Agent": "aop-extension-list-bot", "Accept": "application/vnd.github+json"}
        if self.token and not raw:
            headers["Authorization"] = "Bearer " + self.token
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise
        return body if raw else json.loads(body)

    def topic_repos(self):
        found, page = [], 1
        while True:
            result = self.get("search/repositories?q=topic:%s+is:public&per_page=100&page=%d" % (TOPIC, page))
            found += [item["full_name"] for item in result["items"]]
            if len(result["items"]) < 100:
                return list(dict.fromkeys(found + list(self.sources)))
            page += 1

    def repo(self, full):
        return self.get("repos/" + full)

    def by_number(self, number):
        return self.get(f"repositories/{number}")

    def meta(self, full):
        rows = []
        for folder in ["", *self.sources.get(full, [])]:
            path = (folder + "/" if folder else "") + "aop-extension.json"
            raw = self.get("https://raw.githubusercontent.com/%s/HEAD/%s" % (full, path), raw=True)
            if not raw:
                continue
            try:
                value = json.loads(raw)
            except ValueError:
                continue
            for row in value if isinstance(value, list) else [value]:
                if isinstance(row, dict):
                    rows.append(Source(row, folder))
        return rows

    def releases(self, full):
        rows = self.get("repos/%s/releases?per_page=100" % full) or []
        return [{"tag": r["tag_name"], "body": r.get("body") or "", "published": iso(r["published_at"]),
                 "assets": {a["name"]: a["browser_download_url"] for a in r["assets"]},
                 "downloads": {a["browser_download_url"]: a["download_count"] for a in r["assets"]}}
                for r in rows if not r["draft"] and not r["prerelease"]]

    def reactions(self, full, number):
        issue = self.get("repos/%s/issues/%s" % (full, number)) or {}
        counts = issue.get("reactions", {})
        return counts.get("+1", 0), counts.get("-1", 0)

    def download(self, url, dest):
        request = urllib.request.Request(url, headers={"User-Agent": "aop-extension-list-bot"})
        with urllib.request.urlopen(request, timeout=120) as response, open(dest, "wb") as out:
            shutil.copyfileobj(response, out)

    def picture(self, url, limit):
        request = urllib.request.Request(url, headers={"User-Agent": "aop-extension-list-bot"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read(limit)

    def source(self, full):
        return full

    def issue(self, full, number):
        issue = self.get("repos/%s/issues/%s" % (full, number))
        if not issue:
            return None
        comments = self.get("repos/%s/issues/%s/comments?per_page=100" % (full, number)) or []
        return {"created": iso(issue["created_at"]), "author": issue["user"]["login"],
                "comments": [{"author": c["user"]["login"], "body": c["body"]} for c in comments]}

    def takeover_issues(self, full):
        rows = self.get("repos/%s/issues?labels=takeover&state=open&per_page=100&sort=created&direction=asc" % full)
        return [{"number": r["number"], "body": r["body"] or ""} for r in rows or []]


def iso(text):
    return int(time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone)


def vtuple(text):
    return tuple(int(x) for x in SEMVER.match(text).groups())


def asset_name(meta, tag):
    """HEAD may declare a concrete build output newer than the release being scanned."""
    ident = meta["id"]
    version = tag.rsplit("v", 1)[-1]
    name = os.path.basename(meta["output"])
    prefix = ident + "-"
    if (name.startswith(prefix) and name.endswith(".aopx")
            and SEMVER.fullmatch(name[len(prefix):-len(".aopx")])
            and SEMVER.fullmatch(version) and tag in ("v" + version, ident + "-v" + version)):
        return f"{ident}-{version}.aopx"
    return name.format(id=ident, version=version)


def newer_failure(entry, version):
    last = (entry.get("last_failed") or "").partition(":")[0]
    return bool(SEMVER.fullmatch(last) and SEMVER.fullmatch(version) and vtuple(last) > vtuple(version))


def require_connection_trials(*kinds):
    """EXT-TRANSPORT-ADAPTER-01 T14. The store has no trusted host trial input yet."""
    # Neither the maker's package nor a passing strict scan proves the transport
    # and room trials for this archive on each supported host and platform.
    if "transport_adapter" in kinds:
        raise ValueError("connection_trials")


def check_opening(package, report, entry):
    """C75, O8. Require the strict checker's projection before listing an extension point."""
    files = package.get("files", {})
    panel = json.loads(files.get("panel.json", "{}"))
    guide = report.get("opening")
    if guide is None and not ("opening.json" in files or panel.get("points") or panel.get("addon")):
        guide = {"en": [], "ko": []}

    def reject(detail):
        report["ok"] = report["complete"] = False
        report["stages"].append(dict(stage="kind_rules", result="bad_file", detail=detail))

    if not isinstance(guide, dict) or not all(isinstance(guide.get(lang), list) for lang in ("en", "ko")):
        return reject("opening.json: the checker did not return a guide")
    try:
        public_points(guide)
        opening_review.check(files, panel, guide)
        if entry:
            version = vtuple(report["version"])
            releases = entry["releases"]
            same = next((r for r in releases if r["version"] == report["version"]), {})
            if same.get("opening") and same.get("sha256") != report.get("sha256"):
                return reject("opening.json: publish a changed guide in a new version")
            # GitHub may return the later release first. Check both new edges.
            previous = max((r for r in releases if vtuple(r["version"]) < version),
                           key=lambda r: vtuple(r["version"]), default={})
            following = min((r for r in releases if vtuple(r["version"]) > version),
                            key=lambda r: vtuple(r["version"]), default=None)
            check_closing(previous, report)
            if following:
                check_closing(report, following)
    except ValueError as error:
        return reject(str(error))


def point_versions(point):
    """EXT-OPENING-01 O2, as in the host's positive u32 parser."""
    text = point.get("versions")
    if isinstance(text, str) and re.fullmatch(r"\+?[0-9]+(?:-\+?[0-9]+)?", text):
        first, _, last = text.partition("-")
        values = [n.lstrip("+0") for n in (first, last or first)]
        if all(1 <= len(n) <= 10 for n in values):
            low, high = map(int, values)
            if 0 < low <= high <= 0xffffffff:
                return low, high
    raise ValueError(f"opening.json: {point['name']} needs versions such as 1 or 1-2")


def public_points(guide):
    """Translations may change text, never a point's form or availability."""
    # EXT-OPENING-01 O2, O8. Check both projections before comparing releases.
    forms = ("rows", "formula", "values", "converter", "ui", "service", "api", "shared")
    result = {}
    for lang in ("en", "ko"):
        rows = guide.get(lang) if isinstance(guide, dict) else None
        if not isinstance(rows, list) or len(rows) > 16:
            raise ValueError(f"opening.json: expected up to 16 points in {lang}")
        points = {}
        for index, point in enumerate(rows):
            if (not isinstance(point, dict) or not isinstance(point.get("name"), str)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", point["name"])
                    or point.get("form") not in forms or not isinstance(point.get("gaps"), list)
                    or any(not isinstance(gap, str) or not gap.strip() for gap in point["gaps"])):
                raise ValueError(f"opening.json: invalid name, form or gaps in {lang}[{index}]")
            name, state = point["name"], point.get("state")
            if name in points or state not in ("open", "closing", "planned"):
                raise ValueError("opening.json: duplicate point or unknown state")
            if state != "planned" and point["gaps"]:
                raise ValueError(f"opening.json: {name} lacks {', '.join(point['gaps'])}")
            if state != "planned" and point["form"] != "rows":
                raise ValueError(f"opening.json: {name} can only offer rows")
            permissions = point.get("permissions")
            if not isinstance(permissions, list) or not all(isinstance(p, str) for p in permissions):
                raise ValueError(f"opening.json: {name} needs a permissions list")
            points[name] = (state, point["form"], point_versions(point), frozenset(permissions))
        if lang == "ko" and points != result:
            raise ValueError("opening.json: inconsistent translated points")
        result = points
    return {name: value for name, value in result.items() if value[0] != "planned"}


NOTICE_SECONDS = 30 * DAY


def notices(row):
    """B7. Only public, listed text and checked point states start the clock."""
    names = declarations.names_of(row)
    result = set()
    for line in row.get("notes", []):
        if line.startswith("Closing: "):
            name = line[len("Closing: "):]
            if name not in names or name in result or name.startswith("point:"):
                raise ValueError("invalid_closing_notice")
            result.add(name)
    if "opening" in row:
        for point, (state, *_) in public_points(row["opening"]).items():
            if state == "closing":
                result.add("point:" + point)
    return result


def check_retirements(releases):
    """An intervening release without the warning cancels a running notice."""
    before, since = set(), {}
    for row in sorted(releases, key=lambda r: vtuple(r["version"])):
        names = declarations.names_of(row)
        if "opening" in row:
            names.update("point:" + p for p in public_points(row["opening"]))
        listed = row.get("listed_at")
        for name in before - names:
            if name not in since:
                raise ValueError("missing_closing_notice")
            if type(listed) is not int or listed - since[name] < NOTICE_SECONDS:
                raise ValueError("closing_period")
        warned = notices(row)
        since = {name: since[name] for name in warned if name in since}
        if type(listed) is int and listed > 0:
            for name in warned:
                since.setdefault(name, listed)
        before = names


def verify_notice_history(previous, current, now):
    """A scan cannot backdate a new warning or rewrite an already listed one."""
    old = {row["version"]: row for row in previous}
    for row in current:
        prior = old.get(row["version"])
        if prior is None:
            listed = row.get("listed_at")
            if notices(row) and (type(listed) is not int or not now - DAY <= listed <= now):
                raise ValueError("invalid_closing_notice")
        elif notices(row) != notices(prior) or (
                notices(row) and row.get("listed_at") != prior.get("listed_at")):
            raise ValueError("invalid_closing_notice")


def check_candidate(releases, candidate):
    # A new scan cannot retroactively add a warning to a previously listed version.
    others = []
    for old in releases:
        if old["version"] != candidate["version"]:
            others.append(old)
        elif notices(old) != notices(candidate):
            raise ValueError("invalid_closing_notice")
        else:
            candidate = dict(candidate, listed_at=old.get("listed_at"))
    check_retirements([*others, candidate])


def check_closing(before, after):
    prior = public_points(before["opening"]) if "opening" in before else {}
    current = public_points(after["opening"]) if "opening" in after else {}
    for name, (state, form, versions, permissions) in prior.items():
        if state == "open" and name not in current:
            raise ValueError(f"opening.json: publish {name} as closing first")
        if name in current and current[name][1] != form:
            raise ValueError(f"opening.json: {name} changed form")
        if name in current and declarations.major(before) == declarations.major(after):
            _, _, (low, high), required = current[name]
            if low > versions[0] or high < versions[1]:
                raise ValueError(f"opening.json: {name} must retain versions {versions[0]}-{versions[1]}")
            if not required <= permissions:
                raise ValueError(f"opening.json: {name} needs a new major version to add permissions")


def fits(release, aop):
    end = release.get("broken_from") or release.get("aop_below")
    return vtuple(release["aop_min"]) <= vtuple(aop) and (not end or vtuple(aop) < vtuple(end))


def not_raised(releases, gives):
    """C73: the first item whose release is lower than the newest listed one, or the same with other bytes."""
    newest = max(releases, key=lambda r: vtuple(r["version"]), default={})
    before = {g["item"]: g for g in newest.get("gives", [])}
    for row in gives:
        last = before.get(row["item"])
        if last and (row["release"] < last["release"]
                     or (row["release"] == last["release"] and row["sha256"] != last["sha256"])):
            return row["item"]
    return None


class Bot:
    def __init__(self, api, root, aop_latest, now, official_owners, refused_agents, aop_bin=None, ci=True, archive=None):
        self.archive = archive
        self.api, self.root, self.now, self.ci, self.aop_bin = api, root, now, ci, aop_bin
        self.list = load(os.path.join(root, "list.json"), {"entries": [], "removed": [], "official_owners": [],
                                                            "aop_latest": "0.0.0"})
        pins = load(os.path.join(root, "publishers.json"), None)
        if pins:
            self.list = trust.migrate(self.list, pins)
        self.state = load(os.path.join(root, "state.json"), {"checked": {}, "unfit_since": {}, "handoffs": {}})
        self.list["official_owners"] = official_owners
        self.refused_agents = refused_agents
        self.aop_latest = aop_latest
        self.totals = {}
        self.comments = []
        self.new_issues = []
        self.locks = []
        self.registry = identity.Registry(api)

    def entry(self, ident):
        return next((e for e in self.list["entries"] if e["id"] == ident), None)

    def check_release(self, full, meta, release, url=None, takeover=False, recheck=False):
        """Download the release asset and run aop's own checker (EXT-CATALOG-01 C20) with strict; returns (report, url)."""
        # Only C23 reads an already listed URL without a release. Never
        # consume a sandbox recheck as a new release or a handoff.
        if (not recheck and not release) or (recheck and (release is not None or takeover or not url)):
            raise ValueError("invalid_source")
        if release is not None:
            name = asset_name(meta, release["tag"])
            url = release["assets"].get(name)
            if not url:
                return {"ok": False, "stages": [{"stage": "manifest", "result": "asset_missing", "detail": name}]}, None
        entry = self.entry(meta["id"])
        if recheck and (not entry or entry["repo"] != full
                        or not any(row["url"] == url for row in entry["releases"])):
            raise ValueError("invalid_source")
        if entry and entry["repo"] != full and not takeover:
            return {"ok": False, "stages": [{"stage": "manifest", "result": "id_taken", "detail": entry["repo"]}]}, url
        if not entry and not recheck:
            conflict = release_format.conflict(self.list, meta["id"], full)
            if conflict:
                result, detail = conflict
                return {"ok": False, "stages": [{"stage": "manifest", "result": result, "detail": detail}]}, url
        if meta.get("agent") in self.refused_agents:
            return {"ok": False, "stages": [{"stage": "manifest", "result": "agent_refused", "detail": meta["agent"]}]}, url
        with tempfile.TemporaryDirectory() as work:
            dest = os.path.join(work, os.path.basename(url))
            self.api.download(url, dest)
            digest = hashlib.sha256(Path(dest).read_bytes()).hexdigest()
            signature = None
            package = awc_review.read(Path(dest))
            if recheck:
                if not isinstance(package, dict) or not isinstance(package.get("manifest"), dict):
                    raise ValueError("bad_format")
                manifest = package["manifest"]
            else:
                manifest = release_format.signed_file(package, digest, os.stat(dest).st_size)
            if release and "author_keys" in self.list:
                owner = full.split("/")[0]
                if (manifest["repo"] != full or manifest["author"] != owner or manifest["id"] != meta["id"]
                        or manifest["kind"] != meta["kind"] or meta.get("version", manifest["version"]) != manifest["version"]
                        or release["tag"] not in ("v" + manifest["version"], meta["id"] + "-v" + manifest["version"])):
                    raise ValueError("identity_mismatch")
                signature_file = Path(work) / "publisher.sig"
                signature_url = release["assets"].get(name + ".sig")
                if not signature_url:
                    raise ValueError("signature_missing")
                self.api.download(signature_url, signature_file)
                signature = signature_file.read_text()
                trust.verify(self.list["author_keys"], manifest, dict(manifest, signature=signature))
            require_connection_trials(meta.get("kind"), manifest.get("kind"), (entry or {}).get("kind"))
            command = [self.aop_bin or "aop", "extension", "check", dest, "--json", "--sha256", digest] + ([] if recheck else ["--strict"])
            if not recheck:
                source = self.api.source(full)
                if source == full:
                    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", full) or not SEMVER.fullmatch(release["tag"].rsplit("v",1)[-1]):
                        raise ValueError("invalid_source")
                    source = os.path.join(work, "source")
                    subprocess.run(["git","clone","--depth","1","--branch",release["tag"],"--single-branch",
                                    "https://github.com/" + full + ".git",source], check=True, timeout=120,
                                   env={"PATH":os.environ["PATH"],"GIT_TERMINAL_PROMPT":"0","GIT_CONFIG_NOSYSTEM":"1"})
                    subprocess.run(["git","-C",source,"rev-parse","--verify","refs/tags/"+release["tag"]],check=True)
                if self.archive and signature:
                    checkout = source
                    commit = retention.tagged(checkout, release["tag"])
                if isinstance(meta, Source):
                    source = meta.directory(source)
                command += ["--source", source, "--tag", release["tag"]]
            proc = subprocess.run(command, capture_output=True, text=True, timeout=3600)
            unknown = self.pack_unknown(dest) if meta.get("kind") == "pack" else []
            try:
                report = awc_review.scan_report(proc.stdout, proc.returncode)
            except ValueError:
                report = {"ok": False, "stages": [{"stage": "aop", "result": "aop_error", "detail": proc.stderr[-400:]}]}
            if report.get("ok"):
                require_connection_trials(report.get("kind"))
            if (release and report.get("ok") and report.get("complete")
                    and (signature or manifest["format"] == 2 or release_format.version(report) == 2)):
                release_format.confirm(manifest, report)
            if (release and not recheck and meta["kind"] == "panel" and not proc.returncode
                    and report.get("ok") and report.get("complete")):
                check_opening(package, report, None if takeover else entry)
            if release and not proc.returncode and report.get("ok") and report.get("complete"):
                declarations.check(package, report, entry)
            if signature:
                if not awc_review.full_scan(report) or report.get("sha256") != digest:
                    report["ok"] = report["complete"] = False
                report.update(signature=signature, platforms=manifest.get("platforms", []),
                              notes=[line[:200] for line in release.get("body", "").splitlines() if line.strip()][:10])
            if release and report.get("ok") and report.get("complete"):
                history = listing.files(entry) if entry else []
                check_candidate(history, dict(report, listed_at=self.now))
            if unknown and report.get("ok"):
                report["ok"] = report["complete"] = False
                report["stages"].append({"stage": "pack", "result": "pack_unknown_item", "detail": ",".join(unknown)})
            if recheck and report.get("ok"):
                report["complete"] = all(s["result"] == "pass" for s in report["stages"]
                                         if s["stage"] not in ("rebuild", "vulnerabilities"))
            report.pop("images", None)
            if release and "images" in meta and report.get("ok") and report.get("complete"):
                try:
                    report["images"] = pictures.collect(full, release, meta["images"], self.api.picture)
                except (ValueError, OSError) as error:
                    report["ok"] = report["complete"] = False
                    result = str(error) if str(error).startswith("image") else "image_unavailable"
                    report["stages"].append({"stage": "images", "result": result, "detail": ""})
            if self.archive and signature and report.get("ok") and report.get("complete"):
                try:
                    retention.keep(self.archive, full, release["tag"], checkout, commit,
                                   Path(dest), digest, signature)
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    raise ValueError("retention_failed") from error
        return report, url

    def pack_unknown(self, path):
        """C29: every item of a pack must be a listed, not removed id, and a pinned version must be listed."""
        try:
            with open(path, encoding="utf-8") as handle:
                items = json.loads(json.load(handle)["files"]["pack.json"])["items"]
        except (OSError, ValueError, KeyError, TypeError):
            return ["unreadable"]
        unknown = []
        for item in items:
            entry = self.entry(item.get("id", ""))
            versions = {r["version"] for r in entry["releases"]} if entry else set()
            if not entry or listing.state_of(entry) in listing.CLOSED or (item.get("version") and item["version"] not in versions):
                unknown.append(item.get("id", "?"))
        return unknown

    def metadata(self, full):
        value = self.api.meta(full)
        return [m for m in (value if isinstance(value, list) else [value])
                if isinstance(m, dict) and isinstance(m.get("id"), str) and ID.fullmatch(m["id"])
                and m.get("repo", full) == full and m.get("author", full.split("/")[0]) == full.split("/")[0]
                and not {"homepage", "link"}.intersection(m)]

    def scan(self):
        self.registry.reconcile(self.list["entries"], self.tier)
        removed = listing.whole(self.list["removed"]) | {e["id"] for e in self.list["entries"]
                                                         if listing.state_of(e) == "deleted"}
        for full in self.api.topic_repos():
            try:
                ids = self.registry.register(full)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            metas = self.metadata(full)
            seen = self.state["checked"].setdefault(full, {})
            for release in self.api.releases(full):
                tag = release["tag"]
                matches = [m for m in metas if m["id"] not in removed and
                           (tag.startswith(m["id"] + "-v") or (len(metas) == 1 and tag.startswith("v")))]
                if len(matches) != 1 or seen.get(tag, {}).get("ok"):
                    continue
                meta = matches[0]
                try:
                    report, url = self.check_release(full, meta, release)
                except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError) as error:
                    reason = "check_failed"
                    if isinstance(error, ValueError) and str(error) in awc_review.RELEASE_ERRORS:
                        reason = str(error)
                    report = {"ok": False, "stages": [{"stage": "release", "result": reason}]}
                    url = None
                report.setdefault("version", tag.rsplit("v", 1)[-1])
                seen[tag] = awc_review.snapshot(report)
                self.record(full, meta, report, url, release.get("published", self.now))
                added = self.entry(meta["id"])
                if added and added["repo"] == full and not identity.numbers(added):
                    added.update(ids)

    def record(self, full, meta, report, url, published=None):
        entry = self.entry(meta["id"])
        if not report["ok"] or not report.get("complete"):
            version = report.get("version")
            if (entry and entry["repo"] == full and isinstance(version, str)
                    and SEMVER.fullmatch(version) and not newer_failure(entry, version)):
                last = awc_review.failure(report)
                entry["last_failed"] = "%s: %s %s" % (version, last["stage"], last["result"])
            return
        require_connection_trials(meta.get("kind"), report.get("kind"), (entry or {}).get("kind"))
        if entry is None:
            owner = full.split("/")[0]
            entry = {"id": meta["id"], "name": meta.get("name", meta["id"]), "description": meta.get("description", ""),
                     "author": owner, "repo": full, "kind": meta["kind"], "tier": self.tier(full), "surfaces": meta.get("surfaces", []),
                     "releases": [], "last_failed": None, "maintainers": [], "downloads": 0, "likes": 0,
                     "dislikes": 0, "feedback": None, "updated_at": 0}
            self.list["entries"].append(entry)
        if entry["repo"] != full:
            return
        gives = report.get("gives", []) if entry["kind"] == "data" else []
        item = not_raised(entry["releases"], gives)
        if item:
            if not newer_failure(entry, report["version"]):
                entry["last_failed"] = "%s: offers release_not_raised %s" % (report["version"], item)
            return
        previous = next((r for r in entry["releases"] if r["version"] == report["version"]), None)
        row = {"version": report["version"], "aop_min": report["aop_min"],
               **release_format.terms(report), "broken_from": None, "url": url,
               "sha256": report["sha256"], "size": report["size"],
               "permissions": report["permissions"], "signature": report.get("signature"),
               "platforms": report.get("platforms", []), "notes": report.get("notes", []),
               "checked_with": [self.aop_latest], "published": published or self.now, "listed_at": self.now}
        if previous and (previous["sha256"], previous["url"]) == (row["sha256"], url):
            # C61 starts at first listing, never at the maker's release date.
            if "listed_at" in previous:
                row["listed_at"] = previous["listed_at"]
            else:
                row.pop("listed_at")  # A legacy release was already visible.
            row["broken_from"] = previous["broken_from"]
            row["checked_with"] = list(dict.fromkeys(previous["checked_with"] + row["checked_with"]))
            if "images" in previous:
                row["images"] = previous["images"]
            if "languages" in previous:
                row["languages"] = previous["languages"]
        for field in ("names", "about", "sends"):
            if field in report:
                row[field] = report[field]
            elif previous and previous["sha256"] == row["sha256"] and field in previous:
                row[field] = previous[field]
        if "languages" in report:
            row["languages"] = report["languages"]
        if entry["kind"] == "panel" and (report.get("opening", {}).get("en") or report.get("opening", {}).get("addon")):
            row["opening"] = report["opening"]
        if "images" in report:
            row["images"] = report["images"]
        if gives:
            row["gives"] = gives
        check_candidate(listing.files(entry), row)
        if previous:
            entry["releases"].remove(previous)
        entry["releases"].append(row)
        entry["releases"].sort(key=lambda r: vtuple(r["version"]))
        if entry["last_failed"] and not newer_failure(entry, report["version"]):
            entry["last_failed"] = None

    def authors(self):
        """C64 to C68: what each author's own file says now. A file that is gone changes nothing."""
        stops = [r for r in self.list["removed"] if r.get("by") == "author"]
        for entry in self.list["entries"]:
            if entry["repo"] in self.registry.blocked:
                continue
            meta = next((m for m in self.metadata(entry["repo"]) if m["id"] == entry["id"]), None)
            if meta is None:
                continue
            mine, to = listing.apply(entry, meta, stops, self.now, self.api)
            stops = [r for r in stops if r["id"] != entry["id"]] + mine
            if listing.pending(self.state.setdefault("moves", {}), entry, to, self.now) and self.move(entry, to):
                del self.state["moves"][entry["id"]]
        makers = [r for r in self.list["removed"] if r.get("by") != "author"]
        self.list["removed"] = makers + sorted(stops, key=lambda r: (r["id"], vtuple(r["version"]), r["sha256"]))

    def popularity(self, list_repo):
        """C26: downloads from GitHub's own counts, 👍/👎 from the entry's feedback issue; nothing else is read."""
        for entry in self.list["entries"]:
            if entry["repo"] in self.registry.blocked:
                continue
            counts = {}
            for release in self.api.releases(entry["repo"]) if self.api.repo(entry["repo"]) else []:
                counts.update(release.get("downloads", {}))
            urls = {r["url"] for r in entry["releases"]}
            if urls and urls <= counts.keys():
                entry["downloads"] = (sum(counts[url] for url in urls)
                                      + sum(group["downloads"] for group in entry.get("earlier", [])))
                self.totals[entry["id"]] = entry["downloads"]
            entry["updated_at"] = max([r.get("published", 0) for r in entry["releases"]] or [0])
            if entry.get("feedback"):
                number = entry["feedback"].rstrip("/").rsplit("/", 1)[-1]
                entry["likes"], entry["dislikes"] = self.api.reactions(list_repo, number)
            elif listing.state_of(entry) not in listing.CLOSED and entry.get("feedback_open", True):
                self.new_issues.append({"id": entry["id"], "title": "Feedback: " + entry["id"],
                                        "body": "React with 👍 or 👎 to rate `%s` by %s (%s). The counts show in aop's "
                                                "Extensions screen; they never decide whether it is listed."
                                                % (entry["id"], entry["author"], entry["repo"])})

    def suites(self):
        """C28: keep only recommended ids that are listed and not removed, at most 20."""
        listed = {e["id"] for e in self.list["entries"] if listing.state_of(e) == "listed"}
        for entry in self.list["entries"]:
            if entry["repo"] in self.registry.blocked:
                continue
            meta = next((m for m in self.metadata(entry["repo"]) if m["id"] == entry["id"]), {})
            entry["recommends"] = [i for i in meta.get("recommends", []) if i in listed and i != entry["id"]][:20]

    def tier(self, full):
        return "official" if full.split("/")[0] in self.list["official_owners"] else "community"

    def recheck(self):
        """C23: run the sandbox stage of every release whose range holds a newer aop."""
        if vtuple(self.aop_latest) < vtuple(self.list["aop_latest"]):
            return
        for entry in self.list["entries"]:
            if entry["repo"] in self.registry.blocked:
                continue
            meta = {"id": entry["id"], "kind": entry["kind"], "build": "-", "output": "-", "license": "-"}
            for release in entry["releases"]:
                if not fits(release, self.aop_latest) or self.aop_latest in release["checked_with"]:
                    continue
                try:
                    report, _ = self.check_release(entry["repo"], meta, None, url=release["url"], recheck=True)
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    result = "connection_trials" if str(error) == "connection_trials" else "unavailable"
                    entry["last_failed"] = release["version"] + ": recheck " + result
                    continue
                if report.get("sha256") != release["sha256"]:
                    entry["last_failed"] = release["version"] + ": recheck hash mismatch"
                    continue
                if report["ok"] and report.get("complete"):
                    if "sends" in report:
                        try:
                            declarations.check_sends(dict(release, sends=report["sends"]))
                        except ValueError as error:
                            entry["last_failed"] = release["version"] + ": recheck " + str(error)
                            continue
                        release["sends"] = report["sends"]
                    release["checked_with"].append(self.aop_latest)
                else:
                    release["broken_from"] = self.aop_latest
        self.list["aop_latest"] = self.aop_latest

    def apply_removed(self):
        """C25: the makers edit removed.json on a report; the bot copies it and drops the entries."""
        removed = load(os.path.join(self.root, "removed.json"), [])
        gone = listing.whole(removed)
        self.list["entries"] = [e for e in self.list["entries"] if e["id"] not in gone]
        self.list["removed"] = removed + [r for r in self.list["removed"]
                                          if r.get("by") == "author" and r["id"] not in gone]

    def track_unfit(self):
        for entry in self.list["entries"]:
            if any(fits(r, self.aop_latest) for r in entry["releases"]):
                self.state["unfit_since"].pop(entry["id"], None)
            else:
                self.state["unfit_since"].setdefault(entry["id"], self.now)

    def eligible(self, entry):
        repo = self.api.repo(entry["repo"])
        if repo is None or repo.get("archived"):
            return True
        since = self.state["unfit_since"].get(entry["id"])
        return since is not None and self.now - since >= UNFIT_DAYS * DAY

    def handoffs(self, list_repo):
        """C24. The person who asks opens the issue in the current repository and links it; the bot only reads."""
        busy = set()
        for issue in self.api.takeover_issues(list_repo):
            fields = dict(FIELD.findall(issue["body"]))
            key = str(issue["number"])
            entry = self.entry(fields.get("entry", ""))
            say = lambda text: self.comments.append({"issue": issue["number"], "body": text})  # noqa: E731
            if not entry or not fields.get("fork") or not fields.get("upstream"):
                if key not in self.state["handoffs"]:
                    say("Needs three lines: `entry: <id>`, `fork: <owner>/<repo>`, `upstream: <issue url in the current repository>`.")
                    self.state["handoffs"][key] = {"status": "invalid"}
                continue
            if entry["id"] in busy or listing.state_of(entry) == "deleted":
                continue
            busy.add(entry["id"])
            record = self.state["handoffs"].setdefault(key, {"status": "waiting", "entry": entry["id"],
                                                             "fork": fields["fork"],
                                                             "releases_at_start": len(entry["releases"])})
            if record["status"] != "waiting":
                continue
            match = re.match(r"https://github.com/([^/]+/[^/]+)/issues/(\d+)", fields["upstream"])
            upstream = self.api.issue(match.group(1), match.group(2)) if match and match.group(1) == entry["repo"] else None
            if upstream is None:
                say("The upstream issue must be an issue in %s." % entry["repo"])
                record["status"] = "invalid"
                continue
            owner = entry["repo"].split("/")[0]
            answers = [c for c in upstream["comments"] if c["author"] == owner]
            if any(re.search(r"\b(yes|approve|agreed?)\b", c["body"], re.I) for c in answers):
                self.hand_over(entry, fields["fork"], say, record)
            elif answers or len(entry["releases"]) > record["releases_at_start"]:
                say("Stopped: the author answered or published a new release.")
                record["status"] = "stopped"
            elif not self.eligible(entry):
                if not record.get("told_not_eligible"):
                    say("Waiting: the entry can be taken over once it has had no release for aop %s for %d days, "
                        "or its repository is archived or gone." % (self.aop_latest, UNFIT_DAYS))
                    record["told_not_eligible"] = True
            elif self.now - upstream["created"] >= HANDOFF_WAIT_DAYS * DAY:
                self.hand_over(entry, fields["fork"], say, record)

    def hand_over(self, entry, fork, say, record):
        if not self.move(entry, fork):
            say("Waiting: %s has no release that passes the checker." % fork)
            return
        record["status"] = "handed_over"
        say("Handed over to %s. People who installed it agree again before the next update." % fork)

    def move(self, entry, repo):
        """C24, C66: gives the id to `repo` once it holds a passing release and its own file names the id."""
        try:
            ids = self.registry.register(repo)
            if identity.numbers(entry) and not ids:
                return False
            meta = next((m for m in self.metadata(repo) if m["id"] == entry["id"]), None)
            releases = self.api.releases(repo) if meta else []
        except (OSError, ValueError, KeyError):
            return False
        passing = []
        for release in releases:
            if not release["tag"].startswith(("v", entry["id"] + "-v")):
                continue
            try:
                report, url = self.check_release(repo, meta, release, takeover=True)
            except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
                continue
            if report["ok"] and report.get("complete"):
                passing.append((report, url, release))
        if not passing:
            return False
        listing.move(entry, repo, self.tier(repo))
        entry.update(ids)
        seen = self.state["checked"].setdefault(repo, {})
        for report, url, release in passing:
            seen[release["tag"]] = awc_review.snapshot(report)
            self.record(repo, meta, report, url, release.get("published", self.now))
        listing.apply(entry, meta, [], self.now, self.api)
        return True

    def save(self, out):
        os.makedirs(out, exist_ok=True)
        self.locks = listing.locks(self.list["entries"], self.state.setdefault("locked", {}))
        self.list["entries"].sort(key=lambda e: e["id"])
        dump(os.path.join(out, "list.json"), self.list)
        dump(os.path.join(out, "state.json"), self.state)
        previous = history_bytes(self.root)
        sample = {"at": self.now, "totals": self.totals}
        line = json.dumps(sample, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        if not previous.endswith(line):
            previous += line
        Path(out, "downloads.jsonl").write_bytes(previous)
        dump(os.path.join(out, "comments.json"), self.comments)
        dump(os.path.join(out, "new_issues.json"), self.new_issues)
        dump(os.path.join(out, "locks.json"), self.locks)


def load(path, default):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def dump(path, value):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


def history_bytes(root):
    path = Path(root, "downloads.jsonl")
    return path.read_bytes() if path.exists() else b""


def validate_history(root, out, entries):
    # The unprivileged scan may add one observation but cannot rewrite past scans.
    previous = history_bytes(root)
    current = history_bytes(out)
    if previous == current and Path(root).resolve() == Path(out).resolve():
        return
    if not current.startswith(previous) or not current.endswith(b"\n"):
        raise ValueError("changed download history")
    line = current[len(previous):]
    if not line or line.count(b"\n") != 1:
        raise ValueError("expected one download sample")
    sample = json.loads(line)
    totals = {e["id"]: e["downloads"] for e in entries}
    if (set(sample) != {"at", "totals"} or type(sample["at"]) is not int or sample["at"] <= 0
            or not isinstance(sample["totals"], dict)
            or any(type(n) is not int or n < 0 or totals.get(i) != n for i, n in sample["totals"].items())):
        raise ValueError("invalid download sample")


def validate_release(repo, release):
    assert release["url"].startswith("https://github.com/" + repo + "/releases/download/")
    assert re.match(r"^[0-9a-f]{64}$", release["sha256"])
    pictures.validate(repo, release)
    declarations.check_sends(release)
    terms = release_format.terms(release)
    if "format" in terms and "aop_below" in release:
        raise ValueError("bad_format")
    for field in ("version", "aop_min", "aop_below", "broken_from"):
        if field in ("version", "aop_min") or release.get(field) is not None:
            if not SEMVER.fullmatch(release[field]):
                raise ValueError("bad_range")


def validate(path, root="."):
    """Publish job: shape check only, no author code runs here."""
    data = load(path, None)
    assert isinstance(data, dict) and set(data) - {"author_keys"} == {"entries", "removed", "official_owners", "aop_latest"}
    pins = load(os.path.join(root, "publishers.json"), None)
    if pins:
        if data.get("author_keys") != pins["author_keys"] or trust.migrate(data, pins) != data:
            raise ValueError("incomplete signature transition")
    original = load(os.path.join(root, "list.json"), {"entries": []})
    earlier = {e["id"]: listing.files(e) for e in original["entries"]}
    for entry in data["entries"]:
        assert ID.match(entry["id"]) and entry["tier"] in ("official", "community")
        listing.validate(entry, validate_release)
        for group in listing.groups(entry):
            before = None
            for row in sorted(group["releases"], key=lambda r: vtuple(r["version"])):
                require_connection_trials(entry.get("kind"), group.get("kind"), row.get("kind"))
                if release_format.version(row) == 2 and ("names" not in row
                        or group["kind"] in declarations.REQUIRED and "about" not in row):
                    raise ValueError("missing_declarations")
                declarations.names_of(row)
                declarations.check_shortcuts(row.get("about", {}), row.get("platforms", []))
                alert_declarations.check(row, group["kind"], required=release_format.version(row) == 2)
                check_closing(before or {}, row)
                if before:
                    declarations.check_names(before, row)
                before = row
        check_retirements(listing.files(entry))
        verify_notice_history(earlier.get(entry["id"], []), listing.files(entry), int(time.time()))
        if pins and not identity.numbers(entry):
            raise ValueError("missing_github_identity")
    if any(("version" in r) != ("sha256" in r) for r in data["removed"]):
        raise ValueError("a removal names both a version and its hash, or neither")
    stops = {(r["id"], r["version"], r["sha256"]) for r in data["removed"] if r.get("by") == "author"}
    held = {(e["id"], r["version"], r["sha256"]) for e in data["entries"] for r in listing.files(e)}
    if not stops <= held:
        raise ValueError("author stop outside its own entry")
    print("list.json ok: %d entries, %d removed" % (len(data["entries"]), len(data["removed"])))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bot")
    parser.add_argument("command", choices=["scan", "validate", "maker-cases"])
    parser.add_argument("--root", default=".")
    parser.add_argument("--out", default="out")
    parser.add_argument("--aop-latest", default="0.0.0")
    parser.add_argument("--aop", help="aop binary of --aop-latest")
    parser.add_argument("--archive", type=Path, default=Path.home()/".local/share/aoper-community/archive",
                        help="private, persistent storage for passed signed files and tagged source")
    parser.add_argument("--list-repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = parser.parse_args(argv)
    if args.command == "maker-cases":
        # Read only the supplied projections. No catalog, credentials or publisher code.
        import maker_cases
        return maker_cases.main()
    if args.command == "validate":
        path = os.path.join(args.out, "list.json")
        validate(path, args.root)
        validate_history(args.root, args.out, load(path, None)["entries"])
        return 0
    config = load(os.path.join(args.root, "config.json"), {"official_owners": [], "refused_agents": []})
    sources = config.get("catalog_sources", {})
    if any(name.split("/")[0] not in config["official_owners"] for name in sources):
        raise ValueError("invalid_official_owner")
    bot = Bot(GitHub(os.environ.get("GITHUB_TOKEN"), sources), args.root, args.aop_latest, int(time.time()),
              config["official_owners"], config["refused_agents"], aop_bin=args.aop, archive=args.archive)
    bot.apply_removed()
    bot.scan()
    bot.authors()
    bot.recheck()
    bot.track_unfit()
    bot.handoffs(args.list_repo)
    bot.popularity(args.list_repo)
    bot.suites()
    bot.save(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
