import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bot
import identity


def github(name="alice/weather", owner=11, repo=42):
    return dict(id=repo, full_name=name, private=False, owner=dict(login=name.split("/")[0], id=owner))


class Identity(unittest.TestCase):
    def setUp(self):
        self.entry = dict(id="weather", repo="alice/weather", author="alice", kind="theme", owner_id=11,
                          repo_id=42, downloads=8, releases=[{"version": "1.0.0"}], maintainers=[],
                          last_failed=None)
        self.api = Mock()
        self.api.by_number.return_value = self.api.repo.return_value = github()
        self.registry = identity.Registry(self.api)

    def test_new_registration_and_existing_catalog(self):
        self.assertEqual(self.registry.register("alice/weather"), {"owner_id": 11, "repo_id": 42})
        catalog = json.loads((ROOT/"list.json").read_text())
        for entry in catalog["entries"]:
            self.assertTrue(identity.numbers(entry))

    def test_reused_login_or_name_cannot_supply_a_release_or_listing_changes(self):
        for held in (github(owner=90), github(repo=71), None, dict(github(), private=True)):
            with self.subTest(held=held), tempfile.TemporaryDirectory() as folder:
                api = Mock()
                api.by_number.return_value = api.repo.return_value = held
                api.topic_repos.return_value = ["alice/weather"]
                check = bot.Bot(api, folder, "1.0.0", 1, [], [])
                row = copy.deepcopy(self.entry)
                check.list["entries"] = [row]
                check.scan()
                check.authors()
                check.suites()
                api.releases.assert_not_called()
                api.meta.assert_not_called()
                self.assertIn("github_identity_mismatch", row["last_failed"])
                self.assertEqual(row["releases"], self.entry["releases"])
                self.assertEqual(identity.numbers(row), dict(owner_id=11, repo_id=42))

    def test_rename_keeps_old_signed_rows_bound_to_original_repository(self):
        self.api.by_number.return_value = self.api.repo.return_value = github("eve/rain")
        self.registry.reconcile([self.entry], lambda _: "community")
        self.assertEqual((self.entry["repo"], self.entry["author"]), ("eve/rain", "eve"))
        self.assertEqual(self.entry["earlier"][0]["repo"], "alice/weather")
        self.assertEqual(self.entry["earlier"][0]["releases"][0]["version"], "1.0.0")
        self.assertEqual(self.registry.register("eve/rain"), dict(owner_id=11, repo_id=42))
        with self.assertRaises(ValueError):
            self.registry.register("alice/weather")

    def test_real_ids_are_positive_integers_and_public(self):
        for value in (github(owner=True), github(repo=0), github(owner=None),
                      dict(github(), private=True), dict(github(), full_name="other/weather")):
            with self.assertRaises(ValueError):
                identity.parse(value)
