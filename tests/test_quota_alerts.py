import os
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from kimi_island.island import KimiIsland, QuotaWorker, _alert_band, _code_usage, _threshold_color


def quota_with_code_usage(used):
    return {
        "usages": [
            {
                "id": "limit5h",
                "label": "5 小时已使用",
                "remaining": 1.0 - used,
                "resetAt": None,
            }
        ]
    }


class QuotaAlertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.worker_start = mock.patch.object(QuotaWorker, "start", lambda worker: None)
        self.worker_start.start()
        self.island = KimiIsland()
        self.island.frame_timer.stop()
        self.island.refresh_timer.stop()

    def tearDown(self):
        self.island.tray.hide()
        self.island.close()
        self.worker_start.stop()

    def test_threshold_bands(self):
        self.assertEqual(_alert_band(0.7999), 0)
        self.assertEqual(_alert_band(0.8), 1)
        self.assertEqual(_alert_band(0.9999), 1)
        self.assertEqual(_alert_band(1.0), 2)
        self.assertEqual(_alert_band(None), 0)

    def test_code_usage_prefers_five_hour_window(self):
        quota = quota_with_code_usage(0.8)
        quota["usages"].append({"id": "monthCode", "remaining": 0.5})
        self.assertAlmostEqual(_code_usage(quota), 0.8)

    def test_threshold_colors(self):
        self.assertEqual(_threshold_color(0.79, "#2f8cff").name(), "#2f8cff")
        self.assertEqual(_threshold_color(0.8, "#2f8cff").name(), "#f4eb48")
        self.assertEqual(_threshold_color(1.0, "#2f8cff").name(), "#ff3658")

    def test_warning_does_not_repeat_until_usage_resets(self):
        quota = quota_with_code_usage(0.8)
        self.island._quota_ready(quota)
        self.assertEqual(self.island.alert_kind, "warning")
        started = self.island.alert_started
        self.island._quota_ready(quota)
        self.assertEqual(self.island.alert_started, started)

        self.island._quota_ready(quota_with_code_usage(0.4))
        self.island._quota_ready(quota)
        self.assertEqual(self.island.alert_kind, "warning")
        self.assertGreaterEqual(self.island.alert_started, started)

    def test_full_usage_upgrades_warning(self):
        self.island._quota_ready(quota_with_code_usage(0.8))
        self.island._quota_ready(quota_with_code_usage(1.0))
        self.assertEqual(self.island.alert_kind, "full")
        self.assertEqual(self.island.alert_stage, "active")

    def test_full_alert_expands_after_one_and_a_half_seconds(self):
        self.island._start_alert("full")
        self.island.alert_started = time.monotonic() - 1.49
        with mock.patch.object(self.island, "expand") as expand:
            self.island._advance_alert()
            expand.assert_not_called()
            self.island.alert_started = time.monotonic() - 1.51
            self.island._advance_alert()
            expand.assert_called_once_with(from_alert=True)

    def test_warning_ring_retracts_after_sequence(self):
        self.island._start_alert("warning")
        self.island.alert_started = time.monotonic() - 2.16
        self.island._advance_alert()
        self.assertEqual(self.island.alert_stage, "retiring")
        self.assertTrue(self.island.alert_hide_after)

    def test_compact_alert_frames_render(self):
        self.island.reveal_progress = 1.0
        self.island._update_geometry()
        for kind, elapsed in (("warning", 1.3), ("full", 1.2)):
            self.island.alert_kind = kind
            self.island.alert_stage = "active"
            self.island.alert_progress = 1.0
            self.island.alert_started = time.monotonic() - elapsed
            self.island.eye_x = 5.5
            image = self.island.grab().toImage()
            self.assertFalse(image.isNull())
            self.assertGreater(image.width(), 0)


if __name__ == "__main__":
    unittest.main()
