import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bot


class Retirement(unittest.TestCase):
    def setUp(self):
        self.first = dict(version="1.0.0", listed_at=10, names=["command:open"])
        self.notice = dict(self.first, version="1.1.0", listed_at=100, notes=["Closing: command:open"])
        self.removed = dict(version="2.0.0", listed_at=100 + 30 * 86400, names=[])

    def test_scan_and_publication_use_the_list_clock_in_both_orders(self):
        history = [self.notice, self.first]
        bot.check_candidate(history, self.removed)
        bot.check_retirements([self.removed, *history])
        with self.assertRaisesRegex(ValueError, "missing_closing_notice"):
            bot.check_candidate([self.first], self.removed)
        for t in (self.removed["listed_at"] - 1, None, True, 0):
            with self.assertRaisesRegex(ValueError, "closing_period"):
                bot.check_candidate(history, dict(self.removed, listed_at=t, published=99999999))

    def test_rescan_cannot_backdate_or_invent_a_notice(self):
        for notes in [["Closing: command:open"], ["Closing: place:bad"]]:
            with self.assertRaisesRegex(ValueError, "invalid_closing_notice"):
                bot.check_candidate([self.first], dict(self.first, notes=notes))
        with self.assertRaisesRegex(ValueError, "invalid_closing_notice"):
            bot.check_candidate([], dict(self.notice, notes=self.notice["notes"] * 2))

    def test_continuity_and_late_insert(self):
        history = [self.first, self.notice, self.removed]
        bot.check_candidate(history, dict(self.notice, version="1.2.0", listed_at=500))
        with self.assertRaisesRegex(ValueError, "missing_closing_notice"):
            bot.check_candidate(history, dict(self.first, version="1.2.0", listed_at=500))
        with self.assertRaisesRegex(ValueError, "closing_period"):
            bot.check_retirements([*history[:-1], dict(self.first, version="1.2.0"),
                                   dict(self.notice, version="1.3.0", listed_at=900), self.removed])

    def test_checked_closing_point_is_a_notice(self):
        point = dict(name="side", form="rows", state="closing", versions="1", permissions=[], gaps=[])
        row = dict(self.notice, notes=[], names=["point:side"], opening=dict(en=[point], ko=[point]))
        bot.check_candidate([row], self.removed)
        with self.assertRaisesRegex(ValueError, "closing_period"):
            bot.check_candidate([dict(row, listed_at=101)], self.removed)

    def test_publish_rejects_backdating(self):
        now = 40 * bot.DAY
        bot.verify_notice_history([self.notice], [self.notice], now)
        bot.verify_notice_history([], [dict(self.notice, listed_at=now)], now)
        for previous in ([], [dict(self.notice, listed_at=now)], [dict(self.notice, notes=[])]):
            with self.assertRaisesRegex(ValueError, "invalid_closing_notice"):
                bot.verify_notice_history(previous, [self.notice], now)
