import tempfile
import unittest
from pathlib import Path

import lamp
import monitor


def state(power, *, auto=None, motion=None, lumens=450, kelvin=4000):
    return lamp.State(
        power=power,
        lumens=lumens,
        kelvin=kelvin,
        auto=auto,
        motion=motion,
    )


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.directory = Path(self.temp_dir.name)
        self.alerts = []
        self.recorder = monitor.Recorder(self.directory, self.alerts.append)

    def event_text(self):
        files = [path for path in self.directory.rglob("*") if path.is_file()]
        return "\n".join(path.read_text(encoding="utf-8") for path in files)

    def test_off_baseline_does_not_create_incident(self):
        self.recorder.sample(state(False))
        self.recorder.sample(state(False))

        self.assertEqual(self.alerts, [])
        self.assertIsNone(self.recorder.last_report)

    def test_unexplained_on_to_off_transition_alerts_once(self):
        self.recorder.sample(state(True))
        self.recorder.sample(state(False))

        self.assertEqual(len(self.alerts), 1)
        self.assertTrue(self.alerts[0].strip())
        self.assertEqual(self.recorder.last_report, self.alerts[0])

    def test_notification_then_polling_does_not_duplicate_incident(self):
        self.recorder.sample(state(True))
        self.recorder.power(False)
        self.recorder.sample(state(False))
        self.recorder.sample(state(False))

        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.recorder.last_report, self.alerts[0])

    def test_recent_local_power_off_is_attributed_and_recorded(self):
        self.recorder.sample(state(True))
        self.recorder.command("local", False)
        self.recorder.power(False)
        self.recorder.sample(state(False))

        self.assertEqual(self.alerts, [])
        events = self.event_text()
        self.assertIn("local", events)
        self.assertRegex(events.lower(), r"false|0")

    def test_off_after_disconnect_is_labeled_interruption(self):
        self.recorder.sample(state(True))
        self.recorder.gap("BLE disconnected")
        self.recorder.sample(state(False))

        self.assertEqual(len(self.alerts), 1)
        self.assertIn("中断", self.alerts[0])
        self.assertNotIn("停电", self.alerts[0])

    def test_auto_and_motion_changes_are_recorded_separately(self):
        self.recorder.sample(state(True, auto=False, motion=False))
        self.recorder.sample(state(True, auto=True, motion=False))
        self.recorder.sample(state(True, auto=True, motion=True))

        events = self.event_text()
        self.assertIn("auto", events.lower())
        self.assertIn("motion", events.lower())
        self.assertIn("false", events.lower())
        self.assertIn("true", events.lower())

    def test_records_are_persisted_without_device_credentials(self):
        self.recorder.sample(state(True, auto=True, motion=False, lumens=481, kelvin=4273))
        files = [path for path in self.directory.rglob("*") if path.is_file()]

        self.assertTrue(files, "expected the recorder to persist its events")
        events = self.event_text().lower()
        self.assertIn("481", events)
        self.assertIn("4273", events)
        for secret_name in ("ltk", "account", "serial", "device_key"):
            self.assertNotIn(secret_name, events)


if __name__ == "__main__":
    unittest.main()
