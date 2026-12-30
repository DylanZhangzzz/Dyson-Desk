"""Windows UI regression tests with fake account, storage and BLE."""

import time
import unittest
from unittest.mock import patch, MagicMock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QSystemTrayIcon
import panel
import lamp
from wake import Schedule


class PanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.enterContext(patch.object(QSystemTrayIcon, "show"))
        self.enterContext(patch.object(QApplication, "quit"))
        self.enterContext(patch.object(lamp, "recall", return_value=None))
        self.saved = self.enterContext(patch.object(lamp, "remember"))
        self.enterContext(patch.object(panel.dyson_cloud, "begin", return_value=object()))
        self.enterContext(patch.object(panel.dyson_cloud, "cancel"))
        self.enterContext(
            patch.object(
                panel.dyson_cloud, "finish", return_value=[("ABC-GB-123456A", b"K" * 16, b"U" * 16)]
            )
        )
        self.enterContext(patch("schedule_panel.QSettings", return_value=MagicMock()))
        self.ble = self.enterContext(
            patch.object(panel.Controller, "execute", return_value=lamp.State(True, 430, 3800))
        )
        self.view = panel.Panel()
        self.view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.view.show()
        self.addCleanup(self.view.quit_panel)

    def complete(self):
        start = time.monotonic()
        while time.monotonic() - start < 3:
            self.app.processEvents()
            if self.view.callback is None:
                return
            time.sleep(0.005)
        self.fail("Panel still busy")

    def login(self):
        p = self.view
        p.email.setText("test@example.invalid")
        p.begin()
        self.complete()
        p.password.setText("example")
        p.otp.setText("000000")
        p.finish()
        self.complete()
        self.saved.assert_called_once()
        self.ble.assert_awaited_once_with(p.current)
        self.assertTrue(p.power.isEnabled())

    def test_login_refresh_and_single_slider(self):
        self.login()
        p = self.view
        self.assertEqual(p.modified, set())
        p.sliders["kelvin"].setValue(3500)
        p.apply.click()
        self.complete()
        self.ble.assert_awaited_with(p.current, kelvin=3500)
        p.refresh.click()
        self.complete()
        self.ble.assert_awaited_with(p.current)

    def test_invalid_login_can_request_new_challenge(self):
        p = self.view
        p.email.setText("test@example.invalid")
        p.begin()
        self.complete()
        p.password.setText("example")
        p.otp.setText("000000")
        with patch.object(
            panel.dyson_cloud, "finish", side_effect=panel.dyson_cloud.CloudError("验证失败")
        ):
            p.finish()
            self.complete()
        self.assertEqual(p.status.text(), "验证失败")
        self.assertEqual(p.email.text(), "")
        self.assertIsNone(p.challenge)

    def test_duplicate_code_cannot_be_submitted_as_password(self):
        p = self.view
        p.email.setText("test@example.invalid")
        p.begin()
        self.complete()
        p.otp.setText("000000")
        p.password.setText("000000")
        p.finish()
        panel.dyson_cloud.finish.assert_not_called()
        self.assertEqual(p.password.text(), "")
        self.assertEqual(p.otp.text(), "000000")

    def test_schedule_page(self):
        self.login()
        p = self.view
        p.plan = Schedule(mode="sunrise", place="London", offset=-5, off_time="23:00")
        p.schedule_page()
        self.app.processEvents()
        self.assertTrue(p.in_schedule)
        p.back_to_controls()
        self.complete()
        self.assertFalse(p.in_schedule)

    def test_schedule_skips_confirmation_dialog(self):
        self.login()
        p = self.view
        p.plan = Schedule(mode="fixed")
        with (
            patch.object(QApplication, "activeModalWidget", return_value=p),
            patch("schedule_panel.due", return_value="on") as due,
        ):
            p.tick()
        due.assert_not_called()
        self.ble.assert_awaited_once()
