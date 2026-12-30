"""Isolated regression tests for the daily schedule page."""

import json
import os
import time
import unittest
from dataclasses import asdict
from unittest.mock import AsyncMock, MagicMock, patch

from PySide6.QtCore import QSettings, QTime, Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QSpinBox, QTimeEdit

import lamp
import panel
from wake import Schedule


class MemorySettings:
    """Small QSettings stand-in that never touches the user's profile."""

    Status = QSettings.Status

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.sync_count = 0

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def sync(self):
        self.sync_count += 1

    def status(self):
        return self.Status.NoError

    def clear(self):
        self.values.clear()


class ScheduleUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.original_plan = Schedule(mode="fixed", clock="07:15")
        self.settings = MemorySettings(
            {"plan": json.dumps(asdict(self.original_plan), ensure_ascii=False)}
        )
        self.credential = lamp.Lamp("ABC-GB-123456A", b"K" * 16, b"U" * 16)
        self.radio = MagicMock()
        self.radio.execute = AsyncMock(return_value=lamp.State(True, 430, 3800))
        self.radio.prepare = AsyncMock(return_value=True)
        self.radio.set_pinned = AsyncMock(return_value=None)
        self.radio.monitor = AsyncMock(return_value=None)
        self.radio.output = AsyncMock(return_value=None)
        self.radio.close = AsyncMock(return_value=None)

        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": os.getcwd()}))
        self.enterContext(patch.object(lamp, "recall", return_value=self.credential))
        self.enterContext(patch.object(lamp, "remember"))
        qsettings = MagicMock(return_value=self.settings)
        qsettings.Status = QSettings.Status
        self.enterContext(patch("schedule_panel.QSettings", qsettings))
        self.enterContext(patch.object(panel, "Controller", return_value=self.radio))
        tray_factory = self.enterContext(patch.object(panel, "QSystemTrayIcon"))
        self.tray = tray_factory.return_value
        self.enterContext(patch.object(QApplication, "quit"))

        self.view = panel.Panel()
        self.view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.view.show()
        self.app.processEvents()
        self.addCleanup(self.view.quit_panel)
        self.wait_until_idle()
        self.radio.execute.reset_mock()

    def wait_until_idle(self):
        started = time.monotonic()
        while time.monotonic() - started < 3:
            self.app.processEvents()
            if self.view.callback is None:
                return
            time.sleep(0.005)
        self.fail("Panel still busy")

    def open_schedule(self):
        self.view.schedule_page()
        self.app.processEvents()
        return self.view.body

    def control(self, name, cls):
        item = self.view.body.findChild(cls, name)
        self.assertIsNotNone(item, f"schedule control {name!r} was not found")
        return item

    def assert_no_lamp_power_commands(self):
        for call in self.radio.execute.await_args_list:
            self.assertNotIn("power", call.kwargs)
            self.assertNotIn("source", call.kwargs)

    def test_modes_switch_dependent_controls_and_keep_off_time_independent(self):
        self.open_schedule()
        mode_off = self.control("mode_off", QPushButton)
        mode_fixed = self.control("mode_fixed", QPushButton)
        mode_sunrise = self.control("mode_sunrise", QPushButton)
        wake_clock = self.control("wakeClock", QTimeEdit)
        city = self.control("city", QLineEdit)
        offset = self.control("offset", QSpinBox)
        off_switch = self.control("offSwitch", QPushButton)
        off_clock = self.control("offClock", QTimeEdit)

        for button in (mode_off, mode_fixed, mode_sunrise, off_switch):
            self.assertTrue(button.isCheckable())

        self.assertTrue(mode_fixed.isChecked())
        self.assertTrue(wake_clock.isVisibleTo(self.view.body))
        self.assertFalse(city.isVisibleTo(self.view.body))
        self.assertFalse(offset.isVisibleTo(self.view.body))

        mode_sunrise.click()
        self.assertTrue(mode_sunrise.isChecked())
        self.assertFalse(mode_fixed.isChecked())
        self.assertFalse(wake_clock.isVisibleTo(self.view.body))
        self.assertTrue(city.isVisibleTo(self.view.body))
        self.assertTrue(offset.isVisibleTo(self.view.body))

        mode_off.click()
        self.assertTrue(mode_off.isChecked())
        self.assertFalse(mode_sunrise.isChecked())
        self.assertFalse(city.isVisibleTo(self.view.body))
        self.assertFalse(offset.isVisibleTo(self.view.body))
        self.assertFalse(off_clock.isEnabled())

        off_switch.click()
        self.assertTrue(off_switch.isChecked())
        self.assertTrue(off_clock.isEnabled())
        mode_fixed.click()
        self.assertTrue(mode_fixed.isChecked())
        self.assertTrue(off_switch.isChecked())
        self.assertTrue(off_clock.isEnabled())
        self.assert_no_lamp_power_commands()

    def test_invalid_sunrise_place_is_not_saved(self):
        self.open_schedule()
        mode_sunrise = self.control("mode_sunrise", QPushButton)
        city = self.control("city", QLineEdit)
        save = self.control("savePlan", QPushButton)

        mode_sunrise.click()
        city.setText("Not A Real Solarcycle City 847291")
        self.assertFalse(save.isEnabled())
        save.click()
        self.app.processEvents()

        self.assertTrue(self.view.in_schedule)
        self.assertEqual(self.view.plan, self.original_plan)
        self.assertEqual(
            self.settings.value("plan"),
            json.dumps(asdict(self.original_plan), ensure_ascii=False),
        )
        self.assert_no_lamp_power_commands()

    def test_step_buttons_update_preview_without_writing_a_plan(self):
        self.open_schedule()
        wake = self.control("wakeClock", QTimeEdit)
        wake.setTime(QTime(23, 58))
        down, up = wake.parentWidget().findChildren(QPushButton, "step")
        up.click()
        self.assertEqual(wake.time(), QTime(0, 3))
        self.assertIn("00:03", self.control("preview", QLabel).text())
        down.click()
        self.assertEqual(wake.time(), QTime(23, 58))
        self.control("mode_sunrise", QPushButton).click()
        offset = self.control("offset", QSpinBox)
        down, up = offset.parentWidget().findChildren(QPushButton, "step")
        offset.setValue(-118)
        down.click()
        self.assertEqual(offset.value(), -120)
        self.assertFalse(down.isEnabled())
        up.click()
        self.assertEqual(offset.value(), -115)
        self.assertTrue(down.isEnabled())
        self.assertEqual(self.settings.sync_count, 0)
        self.assert_no_lamp_power_commands()

    def test_saves_sunrise_schedule_and_optional_shutoff(self):
        self.open_schedule()
        self.control("mode_sunrise", QPushButton).click()
        self.control("city", QLineEdit).setText("51.5, -0.1")
        self.control("offset", QSpinBox).setValue(12)
        off_switch = self.control("offSwitch", QPushButton)
        off_switch.click()
        self.control("offClock", QTimeEdit).setTime(QTime(22, 30))
        self.control("savePlan", QPushButton).click()
        self.wait_until_idle()

        saved = Schedule(**json.loads(self.settings.value("plan")))
        self.assertEqual(
            saved,
            Schedule(
                mode="sunrise", place="51.5, -0.1", offset=12, clock="07:15", off_time="22:30"
            ),
        )
        self.assertEqual(self.view.plan, saved)
        self.assertGreater(self.settings.sync_count, 0)
        self.assert_no_lamp_power_commands()

    def test_off_time_can_be_saved_when_wake_mode_is_off(self):
        self.open_schedule()
        self.control("mode_off", QPushButton).click()
        self.control("offSwitch", QPushButton).click()
        self.control("offClock", QTimeEdit).setTime(QTime(23, 5))
        self.control("savePlan", QPushButton).click()
        self.wait_until_idle()

        saved = Schedule(**json.loads(self.settings.value("plan")))
        self.assertEqual(saved.mode, "off")
        self.assertEqual(saved.off_time, "23:05")
        self.assertEqual(self.view.plan, saved)
        self.assert_no_lamp_power_commands()

    def test_back_discards_unsaved_schedule_edits(self):
        self.open_schedule()
        self.control("mode_sunrise", QPushButton).click()
        self.control("city", QLineEdit).setText("London")
        self.control("offset", QSpinBox).setValue(-20)
        self.control("scheduleBack", QPushButton).click()
        self.wait_until_idle()

        self.assertFalse(self.view.in_schedule)
        self.assertEqual(self.view.plan, self.original_plan)
        self.assertEqual(
            self.settings.value("plan"),
            json.dumps(asdict(self.original_plan), ensure_ascii=False),
        )
        self.assert_no_lamp_power_commands()


if __name__ == "__main__":
    unittest.main()
