"""Stable GitHub ownership for catalog entries and their earlier holders."""
import listing


def numbers(value):
    owner, repo = value.get("owner_id"), value.get("repo_id")
    if owner is None and repo is None:
        return {}
    if any(type(n) is not int or n <= 0 for n in (owner, repo)):
        raise ValueError("invalid_github_identity")
    return dict(owner_id=owner, repo_id=repo)


def parse(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("owner"), dict):
        raise ValueError("invalid_github_identity")
    name, owner = doc.get("full_name"), doc["owner"]
    if (not isinstance(name, str) or not listing.REPO.fullmatch(name)
            or name.split("/")[0] != owner.get("login") or doc.get("private") is not False):
        raise ValueError("invalid_github_identity")
    ids = numbers(dict(owner_id=owner.get("id"), repo_id=doc.get("id")))
    if not ids:
        raise ValueError("invalid_github_identity")
    return name, ids


class Registry:
    def __init__(self, api):
        self.api = api
        self.cache, self.blocked = {}, set()

    def lookup(self, name):
        if name not in self.cache:
            self.cache[name] = parse(self.api.repo(name))
        return self.cache[name]

    def register(self, name):
        current, ids = self.lookup(name)
        if current != name or name in self.blocked:
            raise ValueError("github_identity_mismatch")
        return ids

    def reconcile(self, entries, tier):
        checked = {}
        for entry in entries:
            old = entry["repo"]
            held = numbers(entry)
            try:
                if held and callable(getattr(self.api, "by_number", None)):
                    rid = held["repo_id"]
                    if rid not in checked:
                        checked[rid] = parse(self.api.by_number(rid))
                    current, ids = checked[rid]
                    if self.lookup(current) != (current, ids):
                        raise ValueError("github_identity_mismatch")
                else:
                    current, ids = self.lookup(old)
                if held and ids != held:
                    raise ValueError("github_identity_mismatch")
            except (OSError, ValueError, KeyError, TypeError):
                self.blocked.add(old)
                entry["last_failed"] = "github_identity_mismatch: owner_id or repo_id could not be confirmed"
                continue
            if current != old:
                self.blocked.add(old)
                listing.move(entry, current, tier(current))
            entry.update(ids)
            if (entry.get("last_failed") or "").startswith("github_identity_mismatch:"):
                entry["last_failed"] = None
