"""Bilingual UI tests with isolated preferences, an offline account and a fake lamp."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from PySide6.QtCore import QSettings, Qt, QTime
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QTimeEdit,
)

import lamp
import monitor
import panel
import ui_language as ui


class LanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.pref = QSettings(str(Path(folder) / "language.ini"), QSettings.Format.IniFormat)
        self.enterContext(patch.object(ui, "_language", "zh"))
        mock_settings = self.enterContext(patch.object(ui, "QSettings", return_value=self.pref))
        mock_settings.Status = QSettings.Status
        ui.load_language()
        self.enterContext(patch.object(QSystemTrayIcon, "show"))
        self.enterContext(patch.object(QApplication, "quit"))
        self.enterContext(patch.object(lamp, "recall", return_value=None))
        self.enterContext(patch.object(lamp, "remember"))
        self.enterContext(patch.object(panel.dyson_cloud, "cancel"))
        self.enterContext(patch.object(panel.dyson_cloud, "begin", return_value=object()))
        self.settings = self.enterContext(patch("schedule_panel.QSettings", return_value=MagicMock()))
        self.radio = MagicMock()
        self.radio.close = AsyncMock()
        self.radio.execute = AsyncMock(return_value=lamp.State(True, 420, 3600, False, False, True))
        self.enterContext(patch.object(panel, "Controller", return_value=self.radio))
        self.view = panel.Panel()
        self.view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.view.show()
        self.addCleanup(self.view.quit_panel)
        self.app.processEvents()

    def wait_idle(self):
        start = time.monotonic()
        while self.view.callback and time.monotonic() - start < 3:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertIsNone(self.view.callback)
        self.app.processEvents()

    def connected(self):
        self.view.select(lamp.Lamp("DEMO", b"K" * 16, b"U" * 16))
        self.wait_idle()
        self.radio.execute.reset_mock()

    def test_default_and_persistence(self):
        p = self.view
        self.assertEqual(ui.language(), "en")
        self.assertEqual(p.open_action.text(), "Open Dyson Desk")
        p.header.language_button.click()
        self.assertEqual(p.open_action.text(), "打开台灯面板")
        self.assertEqual(p.languages.title(), "语言")
        self.assertEqual(p.language_group.checkedAction().data(), "zh")
        ui._language = "en"
        ui.load_language()
        self.assertEqual(ui.language(), "zh")
        p.language_group.actions()[0].trigger()
        self.assertEqual(p.languages.title(), "Language")
        self.assertEqual(self.pref.value("language"), "en")
        self.assertEqual(self.pref.allKeys(), ["language"])

    def test_keep_sign_in_fields_and_challenge(self):
        p = self.view
        self.assertEqual(set(p.body.findChildren(QLineEdit)), {p.email, p.region})
        p.email.setText("test@example.invalid")
        p.region.setText("US")
        p.switch_language("zh")
        self.assertEqual(set(p.body.findChildren(QLineEdit)), {p.email, p.region})
        self.assertEqual(p.region.text(), "US")
        p.email.returnPressed.emit()
        self.wait_idle()
        panel.dyson_cloud.begin.assert_called_once_with("test@example.invalid", "US")
        challenge = p.challenge
        p.otp.setText("000000")
        p.password.setText("example")
        p.switch_language("en")
        self.app.processEvents()
        self.assertIs(p.challenge, challenge)
        self.assertEqual(p.password.text(), "example")
        self.assertEqual(p.password.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(p.otp.text(), "000000")
        self.assertEqual(p.otp.placeholderText(), "Email verification code")
        panel.dyson_cloud.cancel.assert_not_called()
        self.radio.execute.assert_not_called()

    def test_keep_selected_lamp(self):
        p = self.view
        p.choose([("ONE", b"K", b"U"), ("TWO", b"L", b"V")])
        choices = p.body.findChild(QComboBox)
        choices.setCurrentIndex(1)
        p.switch_language("zh")
        self.assertEqual(p.connect_button.text(), "连接所选台灯")
        self.assertEqual(choices.currentIndex(), 1)
        self.radio.execute.assert_not_called()

    def test_switch_preserves_pending_edits_without_writing(self):
        self.connected()
        p = self.view
        p.sliders["lumens"].setValue(630)
        self.assertEqual(p.power.text(), "Turn off")
        p.switch_language("zh")
        self.assertEqual(p.power.text(), "关灯")
        p.switch_language("en")
        self.assertEqual(p.sliders["lumens"].value(), 630)
        self.assertEqual(p.modified, {"lumens"})
        self.assertEqual(p.state.lumens, 420)
        self.assertEqual(p.switches["auto"].accessibleName(), "Auto brightness")
        self.radio.execute.assert_not_called()

    def test_switch_preserves_unsaved_schedule(self):
        self.connected()
        p = self.view
        p.schedule_page()
        p.body.findChild(QPushButton, "mode_sunrise").click()
        p.body.findChild(QLineEdit, "city").setText("London")
        p.body.findChild(QSpinBox, "offset").setValue(-15)
        p.body.findChild(QTimeEdit, "offClock").setTime(QTime(21, 15))
        before = p.schedule_draft()
        p.switch_language("zh")
        self.assertEqual(p.body.findChild(QPushButton, "savePlan").text(), "保存计划")
        p.switch_language("en")
        self.assertEqual(p.body.findChild(QLabel, "planTitle").text(), "Daily schedule")
        self.assertEqual(p.schedule_draft(), before)
        self.settings.return_value.setValue.assert_not_called()
        self.radio.execute.assert_not_called()

    def test_readme_in_english(self):
        readme = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        self.assertNotRegex(readme, r"[\u3400-\u9fff]")
        self.assertIn("Simplified Chinese", readme)

    def test_history_follows_current_language(self):
        p = self.view
        p.switch_language("zh")
        p.record("schedule", True)
        p.switch_language("en")
        with patch.object(panel.QMessageBox, "information") as show:
            p.show_history()
        self.assertIn("Schedule", show.call_args.args[2])
        self.assertNotRegex(show.call_args.args[2], r"[\u3400-\u9fff]")

    def test_validation_and_monitor_reports_in_english(self):
        self.view.begin()
        self.assertIn("email", self.view.status.text())
        self.connected()
        self.view.schedule_page()
        self.view.body.findChild(QPushButton, "mode_sunrise").click()
        self.view.body.findChild(QLineEdit, "city").setText("NoCity123456")
        self.assertIn("City not found", self.view.status.text())
        with tempfile.TemporaryDirectory() as tmp:
            alerts = []
            recorder = monitor.Recorder(Path(tmp), alerts.append)
            recorder.sample(lamp.State(True, 300, 3500, False, True, True))
            recorder.power(False)
            self.assertEqual(len(alerts), 1)
            self.assertNotRegex(alerts[0], r"[\u3400-\u9fff]")
            self.assertEqual((Path(tmp) / "last_report.txt").read_text(encoding="utf-8"), alerts[0])
