import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import alert_declarations
import declarations


class Alerts(unittest.TestCase):
    sample = dict(name="reminder", when_key="events.when", reach="list", press="go", place="event", ends="read")
    popup = dict(sample, reach="popup", why_key="events.why")

    def release(self, item, version="1.1.0", entry=None, *, part=None, names=None, kind="panel",
                permissions=(), report_permissions=None):
        about = dict(version=1, places=dict(rows=[dict(name="event")]),
                     alerts=dict(rows=[item]) if part is None else part)
        package = dict(format=2, manifest=dict(kind=kind, permissions=list(permissions)),
                       files={"about.json": json.dumps(about)})
        report = dict(version=version, names=["alert:reminder", "place:event"] if names is None else names,
                      permissions=list(permissions) if report_permissions is None else report_permissions,
                      about={"alerts": {"closed": "spoofed"}})
        declarations.check(package, report, entry)
        self.assertEqual(about, report["about"])
        return report

    def test_supported_actions_and_exact_report(self):
        self.release(self.sample)
        self.release(self.popup, permissions=["notify_popup"], kind="tab")
        self.release(dict(self.sample, press="peek"))
        self.release({k: v if k != "press" else "none" for k, v in self.sample.items() if k != "place"})
        self.release(None, part={"closed": "No background alerts"}, names=["place:event"])
        for names in (["place:event"], ["alert:invented", "place:event"], ["alert:reminder"]):
            with self.assertRaisesRegex(ValueError, "invalid_public_names"):
                self.release(self.sample, names=names)

    def test_korean_alert_name_fits_the_wire_and_preserves_legacy_rows(self):
        fits = "한" * 10 + "ab"
        too_long = "한" * 11
        self.release(dict(self.sample, name=fits), names=["alert:" + fits, "place:event"])
        with self.assertRaisesRegex(ValueError, "bad_alert_name_bytes"):
            self.release(dict(self.sample, name=too_long), names=["alert:" + too_long, "place:event"])
        row = self.release(self.sample)
        row["about"]["alerts"]["rows"][0]["name"] = too_long
        row["names"] = ["alert:" + too_long, "place:event"]
        alert_declarations.preserve(row, row)
        alert_declarations.check(row, "panel")
        with self.assertRaisesRegex(ValueError, "bad_alert_name_bytes"):
            alert_declarations.check(row, "panel", required=True)
        with self.assertRaisesRegex(ValueError, "bad_alert_name_bytes"):
            alert_declarations.check(row, "panel", files={
                "panel.json": json.dumps({"logic": {"uses": [{"point": "alert.post"}]}})})

    def test_missing_duplicate_and_unknown_fields(self):
        for part in ([], {}, {"closed": ""}, {"closed": "line\nbreak"}, {"closed": "none", "rows": []},
                     {"rows": []}, {"rows": [self.sample] * 2}, {"rows": [None]}):
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, "bad_alerts"):
                self.release(None, part=part)
        for key, value in (("press", "run"), ("when_key", " "), ("name", "a"*33), ("extra", True),
                           ("reach", "external"), ("ends", "never"), ("why_key", None)):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "bad_alerts"):
                self.release(dict(self.sample, **{key: value}))
        with self.assertRaisesRegex(ValueError, "bad_alerts"):
            self.release(self.sample, kind="theme")

    def test_go_and_popup(self):
        for item in (dict(self.sample, place="elsewhere"), dict(self.sample, press="none"),
                     {k: v for k, v in self.sample.items() if k != "place"}):
            with self.assertRaisesRegex(ValueError, "bad_alert_place"):
                self.release(item)
        with self.assertRaisesRegex(ValueError, "bad_alert_popup"):
            self.release(dict(self.sample, reach="popup"), permissions=["notify_popup"])
        for requested, reported in (([], []), ([], ["notify_popup"]), (["notify_popup"], []),
                                    (["notify_popup"], "notify_popup")):
            with self.assertRaisesRegex(ValueError, "bad_alert_popup"):
                self.release(self.popup, permissions=requested, report_permissions=reported)

    def test_older_rechecks_and_major_updates(self):
        old = self.release(self.sample)
        entry = dict(releases=[], earlier=[dict(releases=[old])])
        for version in ("1.2.0", "2.0.0"):
            self.release(dict(self.sample, when_key="new.when"), version, entry)
            with self.assertRaisesRegex(ValueError, "public_name_removed"):
                self.release(None, version, entry, part=dict(closed="No more"), names=["place:event"])
            with self.assertRaisesRegex(ValueError, "public_press_changed"):
                self.release(dict(self.sample, press="peek"), version, entry)
        with self.assertRaisesRegex(ValueError, "public_press_changed"):
            self.release(dict(self.sample, press="peek"), "1.0.0", entry)
        with self.assertRaisesRegex(ValueError, "public_name_removed"):
            declarations.check({}, dict(version="3.0.0", names=[]), entry)

    def test_publish_rechecks_report_against_stored_names(self):
        row = self.release(self.sample)
        with self.assertRaisesRegex(ValueError, "invalid_public_names"):
            alert_declarations.check(dict(row, names=[]), "panel")
        with self.assertRaisesRegex(ValueError, "bad_alerts"):
            alert_declarations.check(row, "source_parser")
        with self.assertRaisesRegex(ValueError, "invalid_public_names"):
            declarations.check(dict(format=2, manifest=dict(kind="theme"), files={}),
                               dict(version="1.0.0", names=["alert:fake"]), None)

    def test_required_parts_and_only_real_use(self):
        row = dict(version="1.0.0", names=[])
        files = {"about.json": json.dumps({"version": 1})}
        for kind in ("panel", "tab"):
            package = dict(format=2, manifest=dict(kind=kind), files=files)
            with self.assertRaisesRegex(ValueError, "missing_alerts"):
                declarations.check(package, row.copy(), None)
            with self.assertRaisesRegex(ValueError, "missing_alerts"):
                alert_declarations.check(row, kind, required=True)
            declarations.check(dict(package, format=1), row.copy(), None)
        files["about.json"] = json.dumps(dict(version=1, alerts=dict(closed="No alert.post calls")))
        files["panel.json"] = json.dumps(dict(title_key="alert.post", logic=dict(uses=[dict(point="goal.items")])))
        package = dict(format=2, manifest=dict(kind="panel"), files=files)
        declarations.check(package, row.copy(), None)
        files["panel.json"] = json.dumps(dict(logic=dict(uses=[dict(point="alert.post", version=1)])))
        for version in (1, 2):
            with self.assertRaisesRegex(ValueError, "alerts_closed"):
                declarations.check(dict(package, format=version), row.copy(), None)
        files["about.json"] = json.dumps(dict(version=1, alerts=dict(rows=[self.sample]),
                                              places=dict(rows=[dict(name="event")])))
        declarations.check(package, dict(row, names=["alert:reminder", "place:event"]), None)
