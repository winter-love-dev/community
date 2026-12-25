"""Packs each extension (runner adapters, workflow presets) into one release file for the aop extension catalog (EXT-CATALOG-01 C16).

dist/<id>-<version>.aopx = {"manifest": ..., "files": {path: text}} with the agent contracts, harness.json and the
English language file; prints the SHA-256 to paste with the path. Code (crate/) stays out: aop reads adapters as data.
Also writes catalog.json, the list file `aopw extension <id>` reads: one entry per extension, its release at the
GitHub Releases address of tag <id>-v<version> (publish with: gh release create <tag> dist/<file>)."""
import hashlib
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GROUPS = [os.path.join(ROOT, "extensions", g) for g in ("runners", "presets", "recipes", "transports")]
DIST = os.path.join(ROOT, "dist")


def pack(folder):
    meta = json.load(open(os.path.join(folder, "release.json"), encoding="utf-8"))
    rid = meta["id"]
    files = {}
    for name in sorted(os.listdir(folder)):
        if (name.startswith("v") and name.endswith(".md")) or name in ("harness.json", "preset.json", "recipes.json", "transport.json"):
            files[name] = open(os.path.join(folder, name), encoding="utf-8").read()
    files["i18n/en.ftl"] = rid + ".name = " + meta["text"] + "\n" + (
        rid + ".about = " + meta["about"] + "\n" if "about" in meta else "") + (
        open(os.path.join(folder, "en.ftl"), encoding="utf-8").read() if os.path.exists(os.path.join(folder, "en.ftl")) else "")
    manifest = {k: meta[k] for k in ("id", "kind", "version", "aop_min", "aop_below", "permissions", "slots",
                                     "settings", "author", "repo")}
    manifest["name"] = rid + ".name"
    body = json.dumps({"manifest": manifest, "files": files}, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    os.makedirs(DIST, exist_ok=True)
    path = os.path.join(DIST, rid + "-" + meta["version"] + ".aopx")
    open(path, "w", encoding="utf-8").write(body)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    name = os.path.basename(path)
    tag = rid + "-v" + meta["version"]
    entry = {"id": rid, "name": manifest["name"], "description": meta["text"], "author": meta["author"],
             "repo": meta["repo"], "kind": meta["kind"], "surfaces": [], "flagged": False,
             "releases": [{"version": meta["version"], "aop_min": meta["aop_min"], "aop_below": meta["aop_below"],
                           "url": "https://github.com/" + meta["repo"] + "/releases/download/" + tag + "/" + name,
                           "sha256": digest, "size": len(body.encode("utf-8")), "permissions": meta["permissions"],
                           "signature": None}]}
    return path, digest, entry


def main():
    entries = []
    folders = [os.path.join(g, n) for g in GROUPS for n in sorted(os.listdir(g))]
    for folder in folders:
        path, digest, entry = pack(folder)
        entries.append(entry)
        print(digest + "  " + os.path.relpath(path, ROOT))
    with open(os.path.join(ROOT, "catalog.json"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(entries, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
