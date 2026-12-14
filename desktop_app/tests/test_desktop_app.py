import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from healthdesk.api import DesktopApi
from healthdesk.service import HealthService
from healthdesk.storage import Store, data_root
from healthdesk.maintenance import version_key
from webview.util import parse_file_type


EXPORT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData>
  <Record type="HKQuantityTypeIdentifierStepCount" sourceName="Watch" unit="count"
    startDate="2026-03-01 09:00:00 +0000" endDate="2026-03-01 09:05:00 +0000" value="120"/>
  <Record type="HKQuantityTypeIdentifierStepCount" sourceName="Watch" unit="count"
    startDate="2026-03-01 10:00:00 +0000" endDate="2026-03-01 10:05:00 +0000" value="80"/>
  <Record type="HKQuantityTypeIdentifierHeartRate" sourceName="Watch" unit="count/min"
    startDate="2026-03-01 10:00:00 +0000" endDate="2026-03-01 10:00:00 +0000" value="72"/>
  <Workout workoutActivityType="HKWorkoutActivityTypeWalking" duration="30" durationUnit="min"
    startDate="2026-03-01 10:00:00 +0000" endDate="2026-03-01 10:30:00 +0000"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="Watch" value="HKCategoryValueSleepAnalysisAsleepCore"
    startDate="2026-03-01 22:00:00 +0000" endDate="2026-03-01 22:30:00 +0000"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="Watch" value="HKCategoryValueSleepAnalysisAsleepDeep"
    startDate="2026-03-01 22:30:00 +0000" endDate="2026-03-01 23:00:00 +0000"/>
</HealthData>
"""

ROUTE_GPX = """<gpx><trk><trkseg>
  <trkpt lat="47.60" lon="-122.33"><time>2026-03-01T10:00:00Z</time></trkpt>
  <trkpt lat="47.61" lon="-122.32"><time>2026-03-01T10:01:00Z</time></trkpt>
</trkseg></trk></gpx>"""


class DesktopAppTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "app-data")
        self.service = HealthService(self.store)
        self.export = self.root / "health-export.zip"
        with zipfile.ZipFile(self.export, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("apple_health_export/export.xml", EXPORT_XML)
            archive.writestr("apple_health_export/workout-routes/route.gpx", ROUTE_GPX)

    def tearDown(self):
        self.temp.cleanup()

    def test_profile_isolation_and_streamed_import(self):
        first = self.store.create_profile("Alex")
        second = self.store.create_profile("Sam")
        result = self.service.import_file(first["id"], self.export)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["records"], 6)
        self.assertEqual(result["routes"], 1)

        alex_data = self.service.metric_data(
            first["id"], "2026-03-01", "2026-03-01", ["HKQuantityTypeIdentifierStepCount"]
        )
        self.assertEqual(alex_data[0]["series"][0]["value"], 200)
        sleep_data = self.service.metric_data(
            first["id"], "2026-03-01", "2026-03-01",
            ["HKCategoryTypeIdentifierSleepAnalysis::HKCategoryValueSleepAnalysisAsleepCore"],
        )
        self.assertEqual(sleep_data[0]["series"][0]["value"], 30)
        self.assertEqual(sleep_data[0]["unit"], "min")
        self.assertEqual(self.service.dashboard(second["id"])["totals"]["records"], 0)
        self.assertEqual(len(self.service.dashboard(first["id"])["routes"]), 1)
        archive_dir = self.store.root / "profiles" / first["id"] / "imports"
        self.assertEqual(len(list(archive_dir.iterdir())), 1)

    def test_import_dialog_uses_valid_apple_health_file_filters(self):
        profile = self.store.create_profile("Alex")
        self.store.set_active_profile(profile["id"])
        window = Mock()
        window.create_file_dialog.return_value = (str(self.export),)
        api = DesktopApi(self.store, self.service)
        api.window = window

        result = api.select_and_import()

        self.assertEqual(result["status"], "completed")
        args = window.create_file_dialog.call_args.kwargs
        self.assertEqual(
            args["file_types"],
            ("Apple Health exports (*.zip;*.xml)", "All files (*.*)"),
        )
        for file_type in args["file_types"]:
            parse_file_type(file_type)
        self.assertEqual(self.store.import_history(profile["id"])[0]["status"], "completed")

    def test_default_profile_data_root_is_in_local_app_data(self):
        local_app_data = self.root / "user-data"
        installation_dir = local_app_data / "Programs" / "AppleHealthAnalyzer"
        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(local_app_data), "HEALTHDESK_DATA_DIR": ""},
        ):
            self.assertEqual(data_root(), local_app_data / "AppleHealthAnalyzer")
            self.assertFalse(data_root().is_relative_to(installation_dir))

    def test_pdf_report_contains_selected_trend(self):
        profile = self.store.create_profile("Alex")
        self.service.import_file(profile["id"], self.export)
        target = self.root / "reports" / "health-report.pdf"
        result = self.service.export_pdf(
            profile["id"], target, "2026-03-01", "2026-03-01",
            ["HKQuantityTypeIdentifierStepCount", "HKQuantityTypeIdentifierHeartRate"],
        )
        self.assertTrue(result.is_file())
        self.assertTrue(result.read_bytes().startswith(b"%PDF-"))

    def test_duplicate_export_is_not_reprocessed(self):
        profile = self.store.create_profile("Alex")
        self.service.import_file(profile["id"], self.export)
        duplicate = self.service.import_file(profile["id"], self.export)
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(len(self.store.import_history(profile["id"])), 2)

    def test_invalid_export_is_recorded_as_failed(self):
        profile = self.store.create_profile("Alex")
        invalid = self.root / "invalid.zip"
        invalid.write_text("not a zip file", encoding="utf-8")
        with self.assertRaises((ValueError, zipfile.BadZipFile)):
            self.service.import_file(profile["id"], invalid)
        self.assertEqual(self.store.import_history(profile["id"])[0]["status"], "failed")

    def test_audit_entries_include_profile_label(self):
        profile = self.store.create_profile("Alex")
        entries = self.store.audit_history(None)
        self.assertEqual(entries[0]["profile_name"], profile["name"])
        self.assertEqual(entries[0]["action"], "profile_created")

    def test_release_versions_sort_numerically(self):
        self.assertLess(version_key("2.2.5"), version_key("2.10.0"))


if __name__ == "__main__":
    unittest.main()
