"""Exercise the bot and its standalone stdin contract, including changed expectations."""
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bot
import maker_cases

DATA = (ROOT / "tests/data/maker_cases.json").read_bytes()
CASES = json.loads(DATA)


def invoke(*command, data=DATA):
    return subprocess.run([sys.executable, "-B", *command], cwd=ROOT, input=data,
                          capture_output=True, timeout=10)


class MakerCases(unittest.TestCase):
    def test_bot_and_standalone_agree_on_all_pairs(self):
        for cmd in (["tools/maker_cases.py"], ["tools/bot.py", "maker-cases"]):
            with self.subTest(command=cmd):
                run = invoke(*cmd)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout), [["pass", f"maker_{i:02d}"] for i in range(1, 44)])

    def test_bot_cannot_fall_through_to_a_scan_or_read_the_catalog(self):
        with patch.object(sys, "stdin", StringIO(DATA.decode())), patch.object(sys, "stdout", StringIO()), \
                patch.object(bot, "load", side_effect=AssertionError), \
                patch.object(bot, "GitHub", side_effect=AssertionError):
            self.assertEqual(bot.main(["maker-cases"]), 0)

    def test_each_accept_and_reject_is_evaluated_independently(self):
        for n, case in enumerate(CASES, 1):
            with self.subTest(n=n):
                self.assertEqual(maker_cases.decision(n, case["reject"]), f"maker_{n:02d}")
                self.assertEqual(maker_cases.decision(n, case["accept"]), "pass")
                swapped = list(CASES)
                swapped[n-1] = dict(case, accept=case["reject"], reject=case["accept"])
                with self.assertRaises(ValueError):
                    maker_cases.results(swapped)

    def test_one_fact_per_pair_in_order_without_claimed_answers(self):
        for first in (dict(CASES[0], number=True), dict(CASES[0], number=2),
                      dict(CASES[0], expected=["pass", "pass"]),
                      dict(CASES[0], reject=CASES[0]["accept"]),
                      dict(CASES[0], reject=dict(CASES[0]["reject"], kind="other"))):
            with self.subTest(first=first), self.assertRaises(ValueError):
                maker_cases.results([first, *CASES[1:]])
        for data in (CASES[:-1], CASES[::-1], CASES + [CASES[-1]]):
            with self.assertRaises(ValueError):
                maker_cases.results(data)

    def test_different_valid_examples_work_and_tampering_fails_closed(self):
        data = deepcopy(CASES)
        data[8]["accept"].update(min=-10, default=-2)
        data[8]["reject"].update(min=-10, default=-11)
        self.assertEqual(maker_cases.results(data)[8], ["pass", "maker_09"])
        data[8]["reject"]["default"] = 2
        with self.assertRaises(ValueError):
            maker_cases.results(data)
        duplicate = DATA.replace(b'"number": 1,', b'"number": 1, "number": 1,', 1)
        self.assertNotEqual(duplicate, DATA)
        for source in (duplicate, json.dumps(data).encode()):
            run = invoke("tools/bot.py", "maker-cases", data=source)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, b"")

    def test_real_store_constraints_also_apply_outside_the_fixture(self):
        changes = {1: dict(aop_min="next"), 3: dict(accepted=["Unknown"], licence="Unknown"),
                   4: dict(pictures=[str(n) for n in range(7)]), 7: dict(listing="removed"),
                   14: dict(name="bad..host"), 20: dict(keys="App+C"),
                   23: dict(alt={"en": "x"*201}), 39: dict(current={"other": "read"})}
        for n, change in changes.items():
            with self.subTest(n=n):
                modified = dict(CASES[n-1]["accept"], **change)
                self.assertEqual(maker_cases.decision(n, modified), f"maker_{n:02d}")

    def test_regression_in_store_rule_changes_the_pair(self):
        with patch.object(bot.declarations, "check_shortcuts", return_value=None):
            with self.assertRaisesRegex(ValueError, "item 20"):
                maker_cases.results(CASES)
        with patch.object(bot.declarations, "check_names", return_value=None):
            with self.assertRaisesRegex(ValueError, "item 39"):
                maker_cases.results(CASES)
