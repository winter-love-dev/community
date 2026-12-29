"""Offline tests of the list bot with a fake GitHub and a fake aop checker: python3 -m unittest discover tests"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import bot  # noqa: E402

DAY = bot.DAY


def git(path, *args):
    subprocess.run(["git", "-C", path, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                   capture_output=True)


BUILD = ("python3 -c \"import json,os;m=json.load(open('m.json'));os.makedirs('dist',exist_ok=True);"
         "open('dist/%s-%s.aopx'%(m['id'],m['version']),'w').write(json.dumps({'manifest':m,'files':{}},sort_keys=True))\"")


class FakeApi:
    def __init__(self, root):
        self.root, self.repos, self.issues, self.list_issues = root, {}, {}, []
        self.reaction_counts = {}
        self.account_ids = {}

    def add_release(self, full, version, aop_min="1.0.0", aop_below="2.0.0", ident="theme-x", marker="", kind="theme", gives=()):
        path = os.path.join(self.root, "src", full)
        if full not in self.repos:
            os.makedirs(path)
            git(path, "init", "-q")
            login = full.split("/")[0]
            owner_id = self.account_ids.setdefault(login, len(self.account_ids) + 1)
            self.repos[full] = dict(archived=False, releases=[], full_name=full, private=False,
                                    id=len(self.repos) + 1, owner=dict(login=login, id=owner_id))
            meta = {"id": ident, "kind": kind, "build": BUILD, "output": "dist/{id}-{version}.aopx",
                    "license": "MIT"}
            json.dump(meta, open(os.path.join(path, "aop-extension.json"), "w"))
        manifest = {"id": ident, "kind": kind, "version": version, "aop_min": aop_min, "aop_below": aop_below,
                    "permissions": [], "marker": marker, "gives": list(gives)}
        json.dump(manifest, open(os.path.join(path, "m.json"), "w"))
        git(path, "add", "-A")
        git(path, "commit", "-qm", version)
        git(path, "tag", "v" + version)
        subprocess.run(BUILD, shell=True, cwd=path, check=True)
        asset = os.path.join(self.root, "assets", full.replace("/", "_") + "-" + version)
        os.makedirs(os.path.dirname(asset), exist_ok=True)
        shutil.copy(os.path.join(path, "dist", "%s-%s.aopx" % (ident, version)), asset)
        url = "file://" + asset
        self.repos[full]["releases"].append({"tag": "v" + version, "published": 1_800_000_000 + len(self.repos[full]["releases"]),
                                             "assets": {"%s-%s.aopx" % (ident, version): url},
                                             "downloads": {url: 100}})

    def add_pack(self, full, version, items):
        self.add_release(full, version, ident="my-pack", kind="pack")
        asset = self.repos[full]["releases"][-1]["assets"]["my-pack-%s.aopx" % version][len("file://"):]
        body = json.load(open(asset))
        body["files"]["pack.json"] = json.dumps({"items": items})
        json.dump(body, open(asset, "w"))

    def topic_repos(self):
        return list(self.repos)

    def repo(self, full):
        return self.repos.get(full)

    def meta(self, full):
        path = os.path.join(self.root, "src", full, "aop-extension.json")
        return json.load(open(path)) if os.path.exists(path) else None

    def releases(self, full):
        return self.repos[full]["releases"]

    def download(self, url, dest):
        shutil.copy(url[len("file://"):], dest)

    def source(self, full):
        return os.path.join(self.root, "src", full)

    def issue(self, full, number):
        return self.issues.get((full, int(number)))

    def takeover_issues(self, full):
        return self.list_issues

    def reactions(self, full, number):
        return self.reaction_counts.get(int(number), (0, 0))


class BotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        tools = os.path.join(self.tmp, "bin")
        os.makedirs(tools)
        fake_aop = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
opt = lambda k: args[args.index(k) + 1] if k in args else None
assert args[:2] == ["extension", "check"], args
release = args[2]
m = json.load(open(release))["manifest"]
stages, ok = [], True
def stage(name, result="pass"):
    global ok
    if ok:
        stages.append({"stage": name, "result": result, "detail": ""})
        ok = result in ("pass", "skipped")
v = lambda t: tuple(int(x) for x in t.split("."))
stage("manifest", "pass" if v(m["aop_min"]) < v(m["aop_below"]) else "no_range")
stage("kind_rules"); stage("hash")
src = open(release).read()
stage("rebuild", ("not_reproducible" if "evil" in src else "pass") if opt("--source") else "skipped")
stage("malware"); stage("vulnerabilities", "pass" if opt("--source") else "skipped")
stage("sandbox", "sandbox_crash" if os.environ.get("FAKE_AOP_BREAK") and "breakme" in src else "pass")
if "--strict" in args and any(s["result"] == "skipped" for s in stages):
    ok = False
print(json.dumps(dict(ok=ok, complete=ok and all(s["result"] == "pass" for s in stages), stages=stages,
                     sha256="0" * 64, size=len(src), gives=m["gives"],
                     **{k: m[k] for k in ("id", "version", "aop_min", "aop_below", "permissions")})))
"""
        open(os.path.join(tools, "aop"), "w").write(fake_aop)
        os.chmod(os.path.join(tools, "aop"), 0o755)
        os.environ["PATH"] = tools + os.pathsep + os.environ["PATH"]
        os.environ.pop("FAKE_AOP_BREAK", None)
        self.api = FakeApi(self.tmp)
        self.root = os.path.join(self.tmp, "list")
        os.makedirs(self.root)
        self.now = 1_800_000_000

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_bot(self, aop="1.0.0", days=0, owners=()):
        b = bot.Bot(self.api, self.root, aop, self.now + days * DAY, list(owners), ["forbidden-agent"],
                    aop_bin=os.path.join(self.tmp, "bin", "aop"))
        b.apply_removed()
        b.scan()
        b.authors()
        b.recheck()
        b.track_unfit()
        b.handoffs("makers/list")
        b.popularity("makers/list")
        b.suites()
        b.save(self.root)
        return b

    def entries(self):
        return {e["id"]: e for e in json.load(open(os.path.join(self.root, "list.json")))["entries"]}

    def test_tag_picks_its_own_asset_even_if_head_has_a_fixed_version(self):
        full = "alice/theme-x"
        self.api.add_release(full, "1.0.0")
        release, = self.api.releases(full)
        release["tag"] = "theme-x-v1.0.0"
        release["assets"]["theme-x-1.1.0.aopx"] = "file:///must-not-use"
        meta = self.api.meta(full)
        meta["output"] = "dist/theme-x-1.1.0.aopx"
        self.api.meta = lambda _: meta
        self.run_bot()
        row, = self.entries()["theme-x"]["releases"]
        self.assertEqual(row["url"], release["assets"]["theme-x-1.0.0.aopx"])
        self.assertEqual(row["version"], "1.0.0")

    def test_asset_selection_keeps_custom_outputs_and_does_not_guess(self):
        meta = {"id": "theme-x", "output": "dist/theme-x-1.2.0.aopx"}
        self.assertEqual(bot.asset_name(meta, "v1.0.0"), "theme-x-1.0.0.aopx")
        for output in ("custom.aopx", "other-1.2.0.aopx", "theme-x-1.2.0.debug.aopx"):
            meta["output"] = "dist/" + output
            self.assertEqual(bot.asset_name(meta, "v1.0.0"), output)
        meta["output"] = "dist/{id}-{version}.aopx"
        self.assertEqual(bot.asset_name(meta, "v1.0.0"), "theme-x-1.0.0.aopx")

    def test_signed_scan_distinguishes_missing_invalid_and_mismatched_assets(self):
        full = "alice/theme-x"
        self.api.add_release(full, "1.0.0")
        release, = self.api.releases(full)
        assets = release["assets"]
        package = Path(assets["theme-x-1.0.0.aopx"][len("file://"):])
        data = json.loads(package.read_bytes())
        data["manifest"].update(repo=full, author="alice")
        package.write_text(json.dumps(data))
        b = bot.Bot(self.api, self.root, "1.0.0", self.now, [], [])
        b.list["author_keys"] = {}
        for reason in ("signature_missing", "bad_signature", "identity_mismatch", "asset_missing"):
            with self.subTest(reason=reason):
                if reason == "bad_signature":
                    sig = Path(self.tmp, "wrong.sig")
                    sig.write_text("not a signature")
                    assets["theme-x-1.0.0.aopx.sig"] = sig.as_uri()
                if reason == "identity_mismatch":
                    data["manifest"]["version"] = "1.1.0"
                    package.write_text(json.dumps(data))
                if reason == "asset_missing":
                    assets.clear()
                b.scan()
                result = b.state["checked"][full]["v1.0.0"]
                self.assertFalse(result["ok"])
                self.assertEqual(result["stages"][0]["result"], reason)
                self.assertIsNone(b.entry("theme-x"))

    def test_newest_failure_survives_an_older_failure_and_an_older_success(self):
        full = "alice/theme-x"
        self.api.add_release(full, "1.0.0")
        self.run_bot()
        for version in ("1.10.0", "1.8.0"):
            self.api.add_release(full, version, marker="evil")
        self.api.add_release(full, "1.9.0")
        self.run_bot()
        self.assertEqual(self.entries()["theme-x"]["last_failed"], "1.10.0: rebuild not_reproducible")

    def test_listing_clock_comes_from_store_and_survives_same_file_recheck(self):
        full = "alice/theme-x"
        self.api.add_release(full, "1.0.0")
        self.run_bot(days=2)
        row, = self.entries()["theme-x"]["releases"]
        self.assertEqual(row["published"], self.now)
        self.assertEqual(row["listed_at"], self.now + 2 * DAY)
        b = bot.Bot(self.api, self.root, "1.0.1", self.now + 3 * DAY, [], [])
        report = dict(row, ok=True, complete=True, listed_at=1)
        meta = {"id": "theme-x", "kind": "theme"}
        b.record(full, meta, report, row["url"], row["published"])
        self.assertEqual(b.entry("theme-x")["releases"][0]["listed_at"], row["listed_at"])
        report["sha256"] = "e" * 64
        b.record(full, meta, report, row["url"], row["published"])
        self.assertEqual(b.entry("theme-x")["releases"][0]["listed_at"], b.now)

    def test_topic_release_is_listed_community(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot()
        entry = self.entries()["theme-x"]
        self.assertEqual(entry["tier"], "community")
        self.assertEqual([r["version"] for r in entry["releases"]], ["1.0.0"])

    def test_data_release_names_what_it_gives_and_raises_what_changes(self):
        full = "alice/paper"
        row = {"item": "paper", "form": "design.system", "version": 1, "name": "Paper", "release": 2,
               "sha256": "a" * 64, "bytes": 40}
        changed = dict(row, sha256="b" * 64)

        def put(version, given):
            self.api.add_release(full, version, ident="paper", kind="data", gives=[given])
            self.run_bot()
            return self.entries()["paper"]
        self.assertEqual(put("1.0.0", row)["releases"][0]["gives"], [row])
        for version, given in (("1.1.0", changed), ("1.2.0", dict(changed, release=1))):
            entry = put(version, given)
            self.assertEqual([r["version"] for r in entry["releases"]], ["1.0.0"])
            self.assertEqual(entry["last_failed"], version + ": offers release_not_raised paper")
        entry = put("1.3.0", dict(changed, release=3))
        self.assertEqual([r["gives"][0]["release"] for r in entry["releases"]], [2, 3])
        self.assertIsNone(entry["last_failed"])
        entry = put("1.4.0", dict(changed, release=3))
        self.assertEqual(entry["releases"][-1]["version"], "1.4.0")

    def test_only_a_data_release_names_what_it_gives(self):
        self.api.add_release("alice/theme-x", "1.0.0", gives=[{"item": "x"}])
        self.run_bot()
        self.assertNotIn("gives", self.entries()["theme-x"]["releases"][0])

    def test_release_images_recheck_and_failed_update(self):
        full = "alice/theme-x"
        self.api.add_release(full, "1.0.0")
        name = "santa-light.jpg"
        source = os.path.join(HERE, "../official/themes/themes/santa/images", name)
        self.api.picture = lambda url, limit: Path(source).read_bytes()[:limit]
        meta = self.api.meta(full)
        meta["images"] = [{"file": name, "alt": "Light"}]
        with open(os.path.join(self.tmp, "src", full, "aop-extension.json"), "w") as dest:
            json.dump(meta, dest)
        release = self.api.releases(full)[0]
        release["assets"][name] = "https://github.com/" + full + "/releases/download/v1.0.0/" + name
        self.run_bot()
        original = self.entries()["theme-x"]["releases"][0]["images"]
        self.assertEqual(original[0]["width"], 1600)
        self.run_bot(aop="1.1.0")
        self.api.add_release(full, "1.2.0")
        self.run_bot(aop="1.1.0")
        entry = self.entries()["theme-x"]
        self.assertEqual([r["images"] for r in entry["releases"]], [original])
        self.assertEqual(entry["releases"][0]["checked_with"], ["1.0.0", "1.1.0"])
        self.assertIn("image_release", entry["last_failed"])

    def test_download_history(self):
        repo = "alice/theme-x"
        self.api.add_release(repo, "1.0.0")
        counts = self.api.releases(repo)[0]["downloads"]
        url = next(iter(counts))
        counts[url] = 1200
        self.run_bot()
        self.run_bot()  # same timestamp
        counts[url] = 1204
        counts["unlisted"] = 500
        self.run_bot(days=1)
        del counts[url]
        self.run_bot(days=2)
        self.assertEqual(self.entries()["theme-x"]["downloads"], 1204)
        history = Path(self.root, "downloads.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line) for line in history], [
            {"at": self.now, "totals": {"theme-x": 1200}},
            {"at": self.now + DAY, "totals": {"theme-x": 1204}},
            {"at": self.now + 2 * DAY, "totals": {}},
        ])

    def test_publish_protects_past_samples(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot()
        out = Path(self.tmp, "out")
        candidate = bot.Bot(self.api, self.root, "1.0.0", self.now + DAY, [], [])
        candidate.popularity("makers/list")
        candidate.save(out)
        entries = candidate.list["entries"]
        bot.validate_history(self.root, out, entries)
        history = out / "downloads.jsonl"
        original = history.read_bytes()
        for change in (original.replace(b"100", b"101", 1),
                       original + b"{}\n",
                       original.splitlines(True)[0] + original.splitlines(True)[1].replace(b"100}", b"101}")):
            history.write_bytes(change)
            with self.assertRaises(ValueError):
                bot.validate_history(self.root, out, entries)

    def test_popularity_numbers(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        b = self.run_bot()
        entry = self.entries()["theme-x"]
        self.assertEqual((entry["downloads"], entry["author"]), (100, "alice"))
        self.assertEqual([i["id"] for i in b.new_issues], ["theme-x"])
        listed = json.load(open(os.path.join(self.root, "list.json")))
        listed["entries"][0]["feedback"] = "https://github.com/makers/list/issues/5"
        json.dump(listed, open(os.path.join(self.root, "list.json"), "w"))
        self.api.reaction_counts[5] = (40, 3)
        b = self.run_bot()
        entry = self.entries()["theme-x"]
        self.assertEqual((entry["likes"], entry["dislikes"]), (40, 3))
        self.assertEqual(b.new_issues, [])

    def test_suite_keeps_listed_ids_only(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.api.add_release("alice/theme-y", "1.0.0", ident="theme-y")
        meta_path = os.path.join(self.tmp, "src", "alice/theme-x", "aop-extension.json")
        meta = json.load(open(meta_path))
        meta["recommends"] = ["theme-y", "not-listed"]
        json.dump(meta, open(meta_path, "w"))
        self.run_bot()
        self.assertEqual(self.entries()["theme-x"]["recommends"], ["theme-y"])

    def test_pack_with_unknown_item_is_refused(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot()
        self.api.add_pack("kim/my-pack", "1.0.0", [{"id": "theme-x"}, {"id": "ghost"}])
        self.run_bot()
        self.assertNotIn("my-pack", self.entries())
        self.api.add_pack("kim/my-pack", "1.1.0", [{"id": "theme-x", "version": "1.0.0"}])
        self.run_bot()
        self.assertEqual([r["version"] for r in self.entries()["my-pack"]["releases"]], ["1.1.0"])

    def test_official_owner(self):
        self.api.add_release("makers/theme-x", "1.0.0")
        self.run_bot(owners=["makers"])
        self.assertEqual(self.entries()["theme-x"]["tier"], "official")

    def test_failing_update_keeps_last_passing(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot()
        self.api.add_release("alice/theme-x", "1.1.0", aop_min="3.0.0", aop_below="2.0.0")
        self.run_bot()
        entry = self.entries()["theme-x"]
        self.assertEqual([r["version"] for r in entry["releases"]], ["1.0.0"])
        self.assertIn("1.1.0", entry["last_failed"])

    def test_tampered_asset_is_not_listed(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        asset = self.api.repos["alice/theme-x"]["releases"][0]["assets"]["theme-x-1.0.0.aopx"][len("file://"):]
        body = json.load(open(asset))
        body["files"]["x.sh"] = "evil"
        json.dump(body, open(asset, "w"))
        b = self.run_bot()
        self.assertNotIn("theme-x", self.entries())
        self.assertEqual(b.state["checked"]["alice/theme-x"]["v1.0.0"]["stages"][0]["result"], "not_reproducible")

    def test_id_taken_by_another_repo(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot()
        self.api.add_release("mallory/theme-x", "1.0.0")
        self.run_bot()
        self.assertEqual(self.entries()["theme-x"]["repo"], "alice/theme-x")

    def test_new_aop_breaks_release_sets_broken_from(self):
        self.api.add_release("alice/theme-x", "1.0.0", marker="breakme")
        self.run_bot(aop="1.0.0")
        os.environ["FAKE_AOP_BREAK"] = "1"
        self.run_bot(aop="1.5.0")
        release = self.entries()["theme-x"]["releases"][0]
        self.assertEqual(release["broken_from"], "1.5.0")
        self.assertFalse(bot.fits(release, "1.5.0"))

    def test_new_aop_passes_records_checked_with(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot(aop="1.0.0")
        self.run_bot(aop="1.5.0")
        self.assertEqual(self.entries()["theme-x"]["releases"][0]["checked_with"], ["1.0.0", "1.5.0"])

    def test_removed_on_report(self):
        self.api.add_release("alice/theme-x", "1.0.0")
        self.run_bot()
        json.dump([{"id": "theme-x", "reason": "malware", "at": self.now}], open(os.path.join(self.root, "removed.json"), "w"))
        self.run_bot()
        self.assertNotIn("theme-x", self.entries())
        listed = json.load(open(os.path.join(self.root, "list.json")))
        self.assertEqual(listed["removed"][0]["reason"], "malware")

    def takeover(self, upstream_created, comments=()):
        self.api.add_release("alice/theme-x", "1.0.0", aop_below="2.0.0")
        self.run_bot(aop="1.0.0")
        self.api.add_release("bob/theme-x", "1.1.0", aop_below="3.0.0")
        self.api.issues[("alice/theme-x", 7)] = {"created": upstream_created, "author": "bob", "comments": list(comments)}
        self.api.list_issues = [{"number": 1, "body": "entry: theme-x\nfork: bob/theme-x\n"
                                                      "upstream: https://github.com/alice/theme-x/issues/7\n"}]

    def test_handoff_after_wait(self):
        self.takeover(self.now + 20 * DAY)
        self.run_bot(aop="2.0.0")
        self.assertEqual(self.entries()["theme-x"]["repo"], "alice/theme-x")
        b = self.run_bot(aop="2.0.0", days=31)
        self.assertEqual(self.entries()["theme-x"]["repo"], "alice/theme-x")
        self.assertEqual(b.state["handoffs"]["1"]["status"], "waiting")
        b = self.run_bot(aop="2.0.0", days=51)
        entry = self.entries()["theme-x"]
        self.assertEqual((entry["repo"], entry["maintainers"]), ("bob/theme-x", ["alice/theme-x"]))
        self.assertEqual(b.state["handoffs"]["1"]["status"], "handed_over")

    def test_handoff_stopped_by_author(self):
        self.takeover(self.now, comments=[{"author": "alice", "body": "I'm on it"}])
        self.run_bot(aop="2.0.0")
        b = self.run_bot(aop="2.0.0", days=31)
        self.assertEqual(self.entries()["theme-x"]["repo"], "alice/theme-x")
        self.assertEqual(b.state["handoffs"]["1"]["status"], "stopped")

    def test_handoff_archived_repo_needs_no_unfit_wait(self):
        self.takeover(self.now - 31 * DAY)
        self.api.repos["alice/theme-x"]["archived"] = True
        self.run_bot(aop="1.0.0")
        self.assertEqual(self.entries()["theme-x"]["repo"], "bob/theme-x")

    def test_handoff_author_yes_is_immediate(self):
        self.takeover(self.now, comments=[{"author": "alice", "body": "yes, take it"}])
        self.run_bot(aop="2.0.0")
        self.assertEqual(self.entries()["theme-x"]["repo"], "bob/theme-x")


if __name__ == "__main__":
    unittest.main()
