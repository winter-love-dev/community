"""EXT-CATALOG-01 C64 to C68. What an author says about a listed entry in aop-extension.json, read at every scan."""
import os
import re
import unicodedata

import pictures

STATES = ("listed", "hidden", "ended", "withdrawn", "deleted")
CLOSED = ("ended", "withdrawn", "deleted")
REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
HANDOVER_DAYS = 14
DAY = 86400
NAME, TEXT, WORD, WORDS = 80, 300, 30, 10


def line(value, limit):
    """Plain text on one line, or ValueError."""
    if (not isinstance(value, str) or len(value) > limit
            or any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value)):
        raise ValueError("text")
    return value.strip()


def state_of(entry):
    return entry.get("listing", "listed")


def groups(entry):
    """The entry as its present holder publishes it, then as each earlier holder did (C67)."""
    yield entry
    for group in entry.get("earlier", []):
        yield dict(entry, **group)


def files(entry):
    return [release for group in groups(entry) for release in group["releases"]]


def blocks(row, release):
    """C25: a row of `removed` names a whole id, or one version and its hash."""
    return "version" not in row or (row["version"], row["sha256"]) == (release["version"], release["sha256"])


def whole(removed):
    return {row["id"] for row in removed if "version" not in row}


class Reader:
    """One entry's author file. A field that cannot be read keeps its last value and is named in `listing_problem`."""

    def __init__(self, entry, meta):
        self.entry, self.meta, self.problems = entry, meta, []

    def field(self, name, read, default):
        if name not in self.meta:
            return default
        try:
            return read(self.meta[name])
        except (ValueError, TypeError, KeyError):
            self.problems.append(name)
            return self.entry.get(name, default)

    def words(self, value):
        if not isinstance(value, list) or len(value) > WORDS:
            raise ValueError("words")
        return list(dict.fromkeys(filter(None, (line(word, WORD) for word in value))))

    def state(self, value):
        if value not in STATES:
            raise ValueError("state")
        return value

    def flag(self, value):
        if type(value) is not bool:
            raise ValueError("flag")
        return value

    def filled(self, value, limit):
        text = line(value, limit)
        if not text:
            raise ValueError("empty")
        return text

    def text(self):
        entry = self.entry
        entry["name"] = self.field("name", lambda v: self.filled(v, NAME), entry["id"])
        entry["description"] = self.field("description", lambda v: line(v, TEXT), "")
        entry["search"] = self.field("search", self.words, [])
        entry["notice"] = self.field("notice", lambda v: line(v, TEXT), "")
        entry["feedback_open"] = self.field("feedback_open", self.flag, True)
        entry["listing"] = self.field("listing", self.state, "listed")

    def held(self):
        """C65: `held` keeps a version from new installs only."""
        versions = {release["version"] for release in self.entry["releases"]}
        before = [r["version"] for r in self.entry["releases"] if r.get("held")]
        wanted = self.meta.get("held", [])
        if not isinstance(wanted, list) or not all(isinstance(v, str) and v in versions for v in wanted):
            self.problems.append("held")
            wanted = before + [v for v in wanted if v in versions] if isinstance(wanted, list) else before
        for release in self.entry["releases"]:
            release["held"] = release["version"] in wanted

    def stopped(self, before, now):
        """C65: rows for `removed`. A row that cannot be read keeps every stop made so far, and a stop on an
        earlier holder's file stays whatever the present holder writes."""
        rows, wanted = [], self.meta.get("stopped", [])
        try:
            for item in wanted:
                detail = self.filled(item["reason"], TEXT)
                found = [r for r in files(self.entry) if r["version"] == item["version"]]
                if not found:
                    raise ValueError("version")
                for release in found:
                    old = next((row for row in before if blocks(row, release)), None)
                    rows.append({"id": self.entry["id"], "reason": "security", "detail": detail, "by": "author",
                                 "at": old["at"] if old else now, "version": release["version"],
                                 "sha256": release["sha256"]})
        except (ValueError, TypeError, KeyError):
            self.problems.append("stopped")
            rows += [row for row in before if row not in rows]
        past = [release for group in self.entry.get("earlier", []) for release in group["releases"]]
        rows += [row for row in before if row not in rows and any(blocks(row, release) for release in past)]
        return list({(row["version"], row["sha256"]): row for row in rows}.values())

    def images(self, api):
        """C68: the pictures of the newest release, read again when their files or words changed."""
        newest, wanted = self.entry["releases"][-1:], self.meta.get("images")
        if not newest or wanted is None:
            return
        shown = [{"file": os.path.basename(row["url"]), "alt": row["alt"]} for row in newest[0].get("images", [])]
        if wanted == shown:
            return
        try:
            release = next(r for r in api.releases(self.entry["repo"]) if newest[0]["url"] in r["assets"].values())
            newest[0]["images"] = pictures.collect(self.entry["repo"], release, wanted, api.picture)
        except (ValueError, OSError, StopIteration):
            self.problems.append("images")

    def handoff(self):
        to = self.field("handoff_to", lambda v: v if v is None or REPO.fullmatch(v) else self.state(v), None)
        return None if to == self.entry["repo"] else to


def apply(entry, meta, removed, now, api):
    """Reads one author file into the entry. Returns its author stops and the repository it wants to move to."""
    before = [row for row in removed if row.get("by") == "author" and row["id"] == entry["id"]]
    reader = Reader(entry, meta)
    if state_of(entry) == "deleted":
        entry["listing_problem"] = None
        return before, None
    reader.text()
    if entry["listing"] == "deleted":
        entry["feedback_open"] = False
    reader.held()
    stops = reader.stopped(before, now)
    reader.images(api)
    to = None if entry["listing"] == "deleted" else reader.handoff()
    entry["listing_problem"] = ", ".join(reader.problems) or None
    return stops, to


def pending(state, entry, to, now):
    """C66: whether the wish to move still stands; it lapses 14 days after it was first read."""
    ident = entry["id"]
    entry["handoff_to"] = None
    if to is None:
        state.pop(ident, None)
        return False
    wish = state.get(ident)
    if not wish or (wish["from"], wish["to"]) != (entry["repo"], to):
        wish = state[ident] = {"from": entry["repo"], "to": to, "since": now}
    if now - wish["since"] >= HANDOVER_DAYS * DAY:
        return False
    entry["handoff_to"] = to
    return True


def move(entry, repo, tier):
    """C67: the new holder's entry. Files and counts of the earlier holder stay beside it."""
    earlier = entry.setdefault("earlier", [])
    past = sum(group["downloads"] for group in earlier)
    earlier.append({"repo": entry["repo"], "author": entry["author"], "releases": entry["releases"],
                    "downloads": max(entry["downloads"] - past, 0)})
    for field in ("owner_id", "repo_id"):
        if field in entry:
            earlier[-1][field] = entry.pop(field)
    entry["maintainers"].append(entry["repo"])
    back = next((group for group in earlier if group["repo"] == repo), None)
    if back:
        earlier.remove(back)
    entry.update(repo=repo, author=repo.split("/")[0], releases=back["releases"] if back else [], tier=tier,
                 handoff_to=None, last_failed=None)


def locks(entries, state):
    """C64: feedback issues to lock or open again. The scan has no right to do it, so it only names them."""
    rows = []
    for entry in entries:
        locked = not entry.get("feedback_open", True)
        if entry.get("feedback") and locked != state.get(entry["id"], False):
            rows.append({"issue": entry["feedback"], "locked": locked})
            state[entry["id"]] = locked
    return rows


def validate(entry, check):
    """The shape of the fields above in a list about to be published."""
    if state_of(entry) not in STATES:
        raise ValueError("listing")
    for name, limit in (("name", NAME), ("description", TEXT), ("notice", TEXT)):
        line(entry.get(name, ""), limit)
    for release in entry["releases"]:
        if type(release.get("held", False)) is not bool:
            raise ValueError("held")
    for group in groups(entry):
        if not REPO.fullmatch(group["repo"]) or group["author"] != group["repo"].split("/")[0]:
            raise ValueError("repo")
        for release in group["releases"]:
            check(group["repo"], release)
