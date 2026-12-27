"""EXT-CATALOG-01 C20. Sample only completed scheduled scans."""
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import scan_health


NOW = dt.datetime(2026, 12, 26, 23, tzinfo=dt.timezone.utc)


def run(number, result="skipped", event="schedule", age=0):
    return {"event": event, "run_number": number, "conclusion": result,
            "status": "completed" if result else "in_progress",
            "created_at": (NOW - dt.timedelta(hours=age)).isoformat()}


def health(*rows):
    return scan_health.summary({"workflow_runs": rows}, NOW)


class ScanHealth(unittest.TestCase):
    def test_manual_success_and_current_run_do_not_hide_a_streak(self):
        warn, reason = health(run(2), run(1), run(3, "success", "workflow_dispatch"), run(4), run(5, None))
        self.assertTrue(warn)
        self.assertIn("3 consecutive", reason)
        self.assertIn("AOP_REPO", reason)

    def test_success_resets_the_count(self):
        self.assertFalse(health(run(1), run(3), run(4), run(2, "success"))[0])
        self.assertFalse(health(run(4, "success"), run(3), run(2), run(1))[0])

    def test_dead_schedule_and_unknown_history(self):
        self.assertTrue(health()[0])
        self.assertTrue(health(run(1, "success", age=37))[0])
        self.assertFalse(health(run(1, "success", age=36))[0])

    def test_failures_do_not_look_like_skips(self):
        for conclusion in ("cancelled", "failure", "timed_out"):
            self.assertTrue(health(run(1, conclusion))[0])
            self.assertNotIn("skipped", health(run(1, conclusion))[1])
