"""EXT-CATALOG-01 C64 to C68, offline: what an author's own file does to the list."""
import json
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_bot  # noqa: E402
import bot  # noqa: E402
import listing  # noqa: E402

HERE = test_bot.HERE
ALICE, BOB = "alice/theme-x", "bob/theme-x"
FEEDBACK = "https://github.com/makers/list/issues/5"


class ListingTest(unittest.TestCase):
    setUp, tearDown = test_bot.BotTest.setUp, test_bot.BotTest.tearDown
    run_bot, entries = test_bot.BotTest.run_bot, test_bot.BotTest.entries

    def write(self, repo, **fields):
        path = Path(self.tmp, "src", repo, "aop-extension.json")
        meta = json.loads(path.read_text())
        for name, value in fields.items():
            meta.pop(name, None)
            if value is not None:
                meta[name] = value
        path.write_text(json.dumps(meta))

    def entry(self):
        return self.entries()["theme-x"]

    def removed(self):
        return json.loads(Path(self.root, "list.json").read_text())["removed"]

    def listed(self, *versions):
        for version in versions or ("1.0.0",):
            self.api.add_release(ALICE, version)
        self.run_bot()

    def with_feedback(self):
        path = Path(self.root, "list.json")
        value = json.loads(path.read_text())
        value["entries"][0]["feedback"] = FEEDBACK
        path.write_text(json.dumps(value))

    def test_every_state_keeps_the_entry_and_its_files(self):
        self.listed()
        files = self.entry()["releases"]
        for state in ("hidden", "ended", "withdrawn", "listed", "deleted"):
            self.write(ALICE, listing=state, notice="Use theme-y")
            self.run_bot()
            entry = self.entry()
            self.assertEqual((entry["listing"], entry["notice"], entry["releases"]), (state, "Use theme-y", files))
            self.assertEqual(self.removed(), [])

    def test_another_repository_changes_nothing(self):
        self.listed()
        before = self.entry()
        self.api.add_release(BOB, "9.0.0")
        self.write(BOB, listing="deleted", name="Mine", stopped=[{"version": "1.0.0", "reason": "no"}],
                   handoff_to=BOB)
        self.run_bot()
        self.assertEqual(self.entry(), before)
        self.assertEqual(self.removed(), [])

    def test_deleted_id_is_never_given_again(self):
        self.listed()
        self.write(ALICE, listing="deleted")
        self.run_bot()
        self.write(ALICE, listing="listed", handoff_to=BOB)
        self.api.add_release(ALICE, "1.1.0")
        self.write(ALICE, listing="listed", handoff_to=BOB)
        self.api.add_release(BOB, "2.0.0")
        self.run_bot(days=1)
        entry = self.entry()
        self.assertEqual((entry["listing"], entry["repo"], len(entry["releases"])), ("deleted", ALICE, 1))

    def test_deleted_locks_its_feedback_once(self):
        self.listed()
        self.with_feedback()
        self.write(ALICE, listing="deleted")
        self.assertEqual(self.run_bot().locks, [{"issue": FEEDBACK, "locked": True}])
        self.assertEqual(self.run_bot(days=1).locks, [])

    def test_feedback_closes_and_opens_again(self):
        self.listed()
        self.with_feedback()
        self.write(ALICE, feedback_open=False)
        self.assertEqual(self.run_bot().locks, [{"issue": FEEDBACK, "locked": True}])
        self.write(ALICE, feedback_open=None)
        self.assertEqual(self.run_bot().locks, [{"issue": FEEDBACK, "locked": False}])

    def test_held_marks_a_version_and_lets_go(self):
        self.listed("1.0.0", "1.1.0")
        self.write(ALICE, held=["1.1.0"])
        self.run_bot()
        self.assertEqual([r["held"] for r in self.entry()["releases"]], [False, True])
        self.write(ALICE, held=None)
        self.run_bot()
        self.assertEqual([r["held"] for r in self.entry()["releases"]], [False, False])

    def test_stopped_blocks_one_file_and_keeps_its_date(self):
        self.listed("1.0.0", "1.1.0")
        self.write(ALICE, stopped=[{"version": "1.0.0", "reason": "Reads files it should not"}])
        self.run_bot()
        self.run_bot(days=3)
        entry = self.entry()
        self.assertEqual(self.removed(), [{
            "id": "theme-x", "reason": "security", "detail": "Reads files it should not", "by": "author",
            "at": self.now, "version": "1.0.0", "sha256": entry["releases"][0]["sha256"]}])
        self.assertEqual(len(entry["releases"]), 2)
        self.write(ALICE, stopped=None)
        self.run_bot(days=4)
        self.assertEqual(self.removed(), [])

    def test_removal_of_one_version_keeps_the_rest(self):
        self.listed("1.0.0")
        row = {"id": "theme-x", "reason": "malware", "at": 1, "version": "1.0.0",
               "sha256": self.entry()["releases"][0]["sha256"]}
        Path(self.root, "removed.json").write_text(json.dumps([row]))
        self.api.add_release(ALICE, "1.1.0")
        self.run_bot()
        self.assertEqual([r["version"] for r in self.entry()["releases"]], ["1.0.0", "1.1.0"])
        self.assertEqual(self.removed(), [row])

    def test_words_are_read_again_without_a_release(self):
        self.listed()
        self.write(ALICE, name="Night", description="Dark and calm", search=["dark", "dark", "calm"])
        self.run_bot()
        entry = self.entry()
        self.assertEqual((entry["name"], entry["description"], entry["search"]),
                         ("Night", "Dark and calm", ["dark", "calm"]))

    def test_unreadable_fields_keep_their_last_value(self):
        self.listed()
        self.write(ALICE, name="Night", listing="hidden", stopped=[{"version": "1.0.0", "reason": "Fault"}])
        self.run_bot()
        stops = self.removed()
        self.write(ALICE, name="two\nlines", listing="gone", held=["7.0.0"], search="dark",
                   stopped=[{"version": "7.0.0", "reason": "Fault"}])
        self.run_bot()
        entry = self.entry()
        self.assertEqual((entry["name"], entry["listing"], self.removed()), ("Night", "hidden", stops))
        self.assertEqual(entry["listing_problem"], "name, search, listing, held, stopped")

    def test_a_file_that_is_gone_changes_nothing(self):
        self.listed()
        self.write(ALICE, listing="ended")
        self.run_bot()
        before = self.entry()
        Path(self.tmp, "src", ALICE, "aop-extension.json").unlink()
        self.run_bot(days=1)
        self.assertEqual(self.entry(), before)

    def test_pictures_are_read_again_without_a_release(self):
        self.listed()
        name = "santa-light.jpg"
        source = Path(HERE, "../official/themes/themes/santa/images", name)
        self.api.picture = lambda url, limit: source.read_bytes()[:limit]
        release = self.api.releases(ALICE)[0]
        release["assets"][name] = "https://github.com/%s/releases/download/v1.0.0/%s" % (ALICE, name)
        self.write(ALICE, images=[{"file": name, "alt": "Light"}])
        self.run_bot()
        self.assertEqual([i["alt"] for i in self.entry()["releases"][0]["images"]], ["Light"])
        self.write(ALICE, images=[{"file": "missing.png", "alt": "Dark"}])
        self.run_bot()
        self.assertEqual([i["alt"] for i in self.entry()["releases"][0]["images"]], ["Light"])
        self.assertEqual(self.entry()["listing_problem"], "images")

    def test_author_hands_over_at_once_and_counts_stay(self):
        self.listed()
        old = self.entry()["releases"]
        self.write(ALICE, handoff_to=BOB, stopped=[{"version": "1.0.0", "reason": "Fault"}])
        self.api.add_release(BOB, "1.1.0")
        b = self.run_bot(days=1)
        entry = self.entry()
        self.assertEqual((entry["repo"], entry["author"], entry["maintainers"]), (BOB, "bob", [ALICE]))
        self.assertEqual((entry["downloads"], b.totals["theme-x"]), (200, 200))
        self.assertEqual([(g["repo"], g["downloads"], g["releases"][0]["sha256"]) for g in entry["earlier"]],
                         [(ALICE, 100, old[0]["sha256"])])
        self.run_bot(days=2)
        self.assertEqual([row["version"] for row in self.removed()], ["1.0.0"])
        self.assertEqual((self.entry()["repo"], self.entry()["downloads"]), (BOB, 200))

    def test_handing_back_joins_the_files_again(self):
        self.listed()
        self.write(ALICE, handoff_to=BOB)
        self.api.add_release(BOB, "1.1.0")
        self.run_bot(days=1)
        self.write(ALICE, handoff_to=None)
        self.write(BOB, handoff_to=ALICE)
        self.run_bot(days=2)
        entry = self.entry()
        self.assertEqual((entry["repo"], [g["repo"] for g in entry["earlier"]], entry["downloads"]),
                         (ALICE, [BOB], 200))
        self.assertEqual([r["version"] for r in entry["releases"]], ["1.0.0"])

    def test_a_wish_lapses_after_fourteen_days(self):
        self.listed()
        self.write(ALICE, handoff_to=BOB)
        self.run_bot()
        self.assertEqual(self.entry()["handoff_to"], BOB)
        self.run_bot(days=14)
        self.assertIsNone(self.entry()["handoff_to"])
        self.api.add_release(BOB, "1.1.0")
        self.run_bot(days=15)
        self.assertEqual(self.entry()["repo"], ALICE)
        self.write(ALICE, handoff_to=None)
        self.run_bot(days=16)
        self.write(ALICE, handoff_to=BOB)
        self.run_bot(days=17)
        self.assertEqual(self.entry()["repo"], BOB)

    def test_a_receiver_that_fails_the_check_waits(self):
        self.listed()
        self.write(ALICE, handoff_to=BOB)
        self.api.add_release(BOB, "1.1.0", aop_min="3.0.0")
        self.run_bot()
        self.assertEqual((self.entry()["repo"], self.entry()["handoff_to"]), (ALICE, BOB))

    def test_closed_entries_leave_suites(self):
        self.listed()
        self.api.add_release("kim/theme-y", "1.0.0", ident="theme-y")
        self.write("kim/theme-y", recommends=["theme-x"])
        self.run_bot()
        self.assertEqual(self.entries()["theme-y"]["recommends"], ["theme-x"])
        self.write(ALICE, listing="ended")
        self.run_bot()
        self.assertEqual(self.entries()["theme-y"]["recommends"], [])

    def test_publish_refuses_a_stop_on_another_file(self):
        root = Path(HERE, "..")
        value = json.loads((root / "list.json").read_text())
        value["removed"] = [{"id": value["entries"][0]["id"], "by": "author", "reason": "security", "at": 1,
                             "detail": "x", "version": "1.0.0", "sha256": "0" * 64}]
        path = Path(self.root, "list.json")
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            bot.validate(str(path), str(root))

    def test_earlier_files_keep_their_own_signature(self):
        import trust
        root = Path(HERE, "..")
        value = json.loads((root / "list.json").read_text())
        entry = value["entries"][0]
        listing.move(entry, entry["repo"].split("/")[0] + "/next", entry["tier"])
        pins = json.loads((root / "publishers.json").read_text())
        self.assertEqual(trust.migrate(value, pins), value)
        entry["earlier"][0]["releases"][0]["size"] += 1
        with self.assertRaises(ValueError):
            trust.migrate(value, pins)


if __name__ == "__main__":
    unittest.main()
