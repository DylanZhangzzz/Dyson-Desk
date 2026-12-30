"""Dyson Desk tray controller. Run using .venv/Scripts/pythonw.exe."""

import asyncio
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QColor, QCursor, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QSystemTrayIcon,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

import dyson_cloud
import lamp
from fast_ble import Controller
from lamp_actions import perform
from lamp_ipc import Server
from monitor import Recorder
from panel_widgets import button, label, paint_switch, row
from schedule_panel import SchedulePanel
from ui_language import language, load_language, save_language, tr

STYLE = """
QWidget {background:transparent;color:#202020;font:14px "Microsoft YaHei UI";}
QMenu,QComboBox QAbstractItemView {background:#fff;color:#202020;border:1px solid #dedede;padding:5px;selection-background-color:#eeeeee;selection-color:#111;}
QMenu::item {padding:7px 20px;border-radius:5px;}
QMenu::item:selected {background:#eee;}
QLabel {background:transparent;}
QLabel#title {font:600 23px "Segoe UI";letter-spacing:-0.6px;}
QLabel#caption {color:#616163;font-size:12px;}
QLabel#model {color:#69696b;font-size:13px;}
QLabel#metric {font-size:18px;font-weight:600;color:#161616;}
QLabel#error {color:#aa341d;font-size:13px;}
QLineEdit,QComboBox,QTimeEdit,QSpinBox {background:white;border:1px solid #b9b9b9;
 border-radius:5px;padding:9px 11px;min-height:22px;selection-background-color:#ffe080;selection-color:black;}
QLineEdit:focus,QComboBox:focus,QTimeEdit:focus,QSpinBox:focus {border-color:#252525;}
QPushButton {background:#f1f1f2;border:1px solid #f1f1f2;
 border-radius:6px;padding:10px 14px;font-weight:500;min-height:20px;}
QPushButton:hover {background:#e5e5e6;}
QPushButton#scene {padding:7px 10px;font-size:13px;}
QPushButton#apply {padding:7px 12px;font-size:13px;background:#252525;color:white;border-color:#252525;}
QPushButton#apply:hover {background:#474747;}
QToolTip {background:#232323;color:white;border:1px solid #55575b;padding:6px;}
QPushButton#primary {background:#ffcd00;color:#171717;border-color:#ffcd00;font-weight:600;}
QPushButton#primary:hover {background:#ffdc43;}
QPushButton#link {border:0;background:transparent;color:#333333;font-size:13px;padding:5px 1px;}
QPushButton#link:hover {color:#000;text-decoration:underline;}
QPushButton#language {background:#f3f3f3;border:0;border-radius:12px;padding:4px 11px;font-size:12px;color:#373737;}
QPushButton#language:hover {background:#e6e6e6;}
QPushButton:disabled,QPushButton#primary:disabled,QPushButton#link:disabled,QPushButton#apply:disabled {background:#f3f3f3;color:#969696;border-color:#eeeeee;}
QSlider {height:24px;}
QSlider::groove:horizontal {height:6px;border-radius:3px;background:#dededf;}
QSlider::sub-page:horizontal {background:#ffcc00;border-radius:3px;}
QSlider#temp::groove:horizontal {
 background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #f59d36,stop:0.5 #f6e8ce,stop:1 #7dace9);}
QSlider#temp::sub-page:horizontal {background:transparent;}
QSlider::handle:horizontal {background:white;border:2px solid #252525;width:16px;margin:-7px 0;border-radius:10px;}
QLabel#rule {background:#e6e6e6;}
"""


def rule():
    line = label("", "rule")
    line.setFixedHeight(1)
    return line


class Toggle(QPushButton):
    def __init__(self, name, action):
        super().__init__()
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 26)
        self.value = None
        self.setEnabled(False)
        self.clicked.connect(lambda: action(int(not self.value)))

    def paintEvent(self, event):
        paint_switch(self, self.value)


def tray_icon():
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 32, size / 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#252525"))
        painter.drawRoundedRect(QRectF(0, 0, 32, 32), 9, 9)
        painter.setBrush(QColor("#ffd45c"))
        painter.drawEllipse(QRectF(7, 7, 18, 18))
        painter.setBrush(QColor("#fff4cd"))
        painter.drawChord(QRectF(7, 7, 18, 18), 90 * 16, 180 * 16)
        painter.end()
        icon.addPixmap(pix)
    return icon


class Header(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(125)
        self.state = None
        box = QVBoxLayout(self)
        box.setSpacing(3)
        box.setContentsMargins(0, 17, 0, 12)
        self.language_button = QPushButton()
        self.language_button.setObjectName("language")
        self.language_button.setCursor(Qt.CursorShape.PointingHandCursor)
        box.addLayout(row(label("Dyson Desk", "title"), None, self.language_button))
        self.model = label("", "model")
        box.addWidget(self.model)
        self.detail = label(tr("蓝牙控制", "Bluetooth controls"), "caption")
        box.addWidget(self.detail)


class Panel(QWidget, SchedulePanel):
    incident = Signal(str)
    monitor_status = Signal(str)
    sample_event = Signal(object)
    completed = Signal(object, str)
    background = Signal(int, object)
    power_event = Signal(bool)

    def __init__(self, *, startup_check=False):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(tr("台灯控制  ·  Dyson Desk", "Dyson Desk  ·  Light controls"))
        self.setWindowIcon(tray_icon())
        self.setFixedWidth(416)
        self.last_hide = 0
        self.quitting = False
        self.setStyleSheet(STYLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 2, 22, 16)
        box.setSpacing(7)
        self.header = Header()
        self.header.language_button.clicked.connect(
            lambda: self.switch_language("zh" if language() == "en" else "en")
        )
        box.addWidget(self.header)
        self.header_rule = rule()
        box.addWidget(self.header_rule)
        self.body = QWidget()
        box.addWidget(self.body)
        box.addStretch()
        self.status = label("", "caption")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(38)
        box.addWidget(self.status)
        self.loop = asyncio.new_event_loop()
        self.radio = Controller()
        self.history = deque(maxlen=16)
        self.power_event.connect(self.power_changed)
        self.radio.on_power = self.power_event.emit
        self.sample_event.connect(self.update_sample)
        self.radio.on_sample = self.sample_event.emit
        self.generation = 0
        self.preparing = None
        self.background.connect(self.update_background)
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.completed.connect(self.done)
        self.callback = None
        self.current = None
        self.challenge = None
        self.in_schedule = False
        self.scheduled_action = None
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.tick)
        self.clock_timer.start(25000)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.menu = QMenu(self)
        self.open_action = self.menu.addAction("", self.reveal)
        self.monitor_dir = Path(os.environ["LOCALAPPDATA"]) / "DeskLightTray" / "monitor"
        self.watch = self.menu.addAction("")
        self.watch.setCheckable(True)
        self.watch.setEnabled(False)
        self.watch.triggered.connect(self.change_watch)
        self.watch_status = self.menu.addAction("")
        self.watch_status.setEnabled(False)
        self.report_action = self.menu.addAction("", self.show_report)
        self.monitor_status.connect(self.update_watch)
        self.incident.connect(self.notify_off)
        self.menu.addSeparator()
        self.pin = self.menu.addAction("")
        self.pin.setCheckable(True)
        self.pin.setEnabled(False)
        self.pin.triggered.connect(self.change_pin)
        self.release = self.menu.addAction("")
        self.release.setEnabled(False)
        self.release.triggered.connect(lambda: self.change_pin(False))
        self.history_action = self.menu.addAction("", self.show_history)
        self.menu.addSeparator()
        self.languages = self.menu.addMenu("Language")
        self.language_group = QActionGroup(self.languages)
        for code, name in (("en", "English"), ("zh", "简体中文")):
            action = self.languages.addAction(name)
            action.setCheckable(True)
            action.setData(code)
            self.language_group.addAction(action)
        self.language_group.triggered.connect(lambda action: self.switch_language(action.data()))
        self.exit_action = self.menu.addAction("", self.quit_panel)
        self.translate_frame()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate_tray)
        if startup_check:
            self.login()
            return
        self.tray.show()
        try:
            self.current = lamp.recall()
        except Exception:
            self.login()
            self.message(
                tr(
                    "无法读取 Windows 凭据管理器。可重新登录后重试。",
                    "Cannot read Windows Credential Manager. Sign in again to retry.",
                ),
                True,
            )
        else:
            if self.current:
                self.load_plan()
                watching = "--monitor" in sys.argv or self.preferences.value("monitor", "0") == "1"
                self.controls(initial_read=not watching)
                if watching:
                    self.change_watch(True)
            else:
                self.login()

    def translate_frame(self):
        self.header.language_button.setText(tr("English", "简体中文"))
        self.header.language_button.setAccessibleName(tr("切换至英文", "Switch to Simplified Chinese"))
        self.header.model.setText(
            tr("Solarcycle Morph  ·  CD06  /  非官方工具", "Solarcycle Morph  ·  CD06  /  Unofficial")
        )
        self.languages.setTitle(tr("语言", "Language"))
        for action in self.language_group.actions():
            action.setChecked(action.data() == language())
        self.tray.setToolTip(tr("Dyson Desk  ·  台灯控制", "Dyson Desk  ·  Light controls"))
        self.open_action.setText(tr("打开台灯面板", "Open Dyson Desk"))
        self.watch.setText(tr("持续监控异常关灯", "Monitor unexpected shutoffs"))
        self.watch_status.setText(
            tr("监控已开启", "Monitoring enabled")
            if self.watch.isChecked()
            else tr("监控已关闭", "Monitoring off")
        )
        self.report_action.setText(tr("最近关灯报告", "Latest shutoff report"))
        self.pin.setText(tr("保持蓝牙连接（手机暂时无法连接）", "Keep connected (blocks phone access)"))
        self.release.setText(tr("立即断开蓝牙", "Disconnect Bluetooth"))
        self.history_action.setText(tr("最近开关记录", "Power history"))
        self.exit_action.setText(tr("退出", "Quit"))

    def switch_language(self, code):
        if self.callback or self.quitting or code == language():
            return
        saved = save_language(code)
        self.translate_frame()
        if self.in_schedule:
            draft, end_time = self.schedule_draft()
            self.schedule_page(draft)
            self.body.findChild(QTimeEdit, "offClock").setTime(end_time)
        elif self.current:
            state = self.state
            edits = {key: self.sliders[key].value() for key in self.modified}
            self.controls(initial_read=False)
            if state is not None:
                self.display({}, state)
                for key, value in edits.items():
                    self.sliders[key].setValue(value)
            else:
                self.message(tr("点“刷新”读取台灯状态。", "Select Refresh to read the lamp."))
        elif self.challenge is not None:
            self.verify(self.challenge, reuse=True)
        elif self.selecting:
            self.translate_selection()
        else:
            self.login(reuse=True)
        if not saved:
            self.message(tr("无法保存语言选择。", "Could not save your language preference."), True)
        self.anchor()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#c9c9c9"))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 21, 21)
        p.end()

    def activate_tray(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            elif time.monotonic() - self.last_hide > 0.22:
                self.reveal()

    def anchor(self):
        self.adjustSize()
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        rect = screen.availableGeometry()
        self.move(rect.right() - self.width() - 11, rect.bottom() - self.height() - 11)

    def reveal(self):
        self.anchor()
        self.show()
        self.raise_()
        self.activateWindow()
        if self.current and not self.callback and not self.in_schedule and not self.quitting:
            if self.preparing is not None and not self.preparing.done():
                return
            self.generation += 1
            self.message(
                tr(
                    "正在提前连接蓝牙，可以直接操作。",
                    "Connecting over Bluetooth. You can use the controls now.",
                )
            )
            self.preparing = self.quiet(self.radio.prepare(self.current))

    def quiet(self, task):
        generation = self.generation

        async def work():
            try:
                result = await task
            except Exception:
                result = None
            self.background.emit(generation, result)

        return asyncio.run_coroutine_threadsafe(work(), self.loop)

    def update_background(self, generation, result):
        if (
            self.generation != generation
            or not self.current
            or self.callback
            or self.in_schedule
            or self.quitting
        ):
            return
        if result is True:
            self.message(
                tr(
                    "蓝牙已就绪。点“刷新”可同步手机或灯上的操作。",
                    "Bluetooth ready. Select Refresh to see changes made elsewhere.",
                )
            )
        elif result is False:
            self.message(
                tr(
                    "蓝牙尚未连接，下次操作时会重试。",
                    "Bluetooth is offline. The next action will reconnect.",
                )
            )
        elif isinstance(result, lamp.State) and not self.modified and self.state.power:
            self.display({}, result)

    def notify_off(self, report):
        self.tray.showMessage(
            tr("Dyson Desk · 检测到关灯", "Dyson Desk · Light turned off"),
            report.splitlines()[0]
            + tr(
                "\n右键托盘图标查看最近关灯报告。",
                "\nRight-click the tray icon for the latest shutoff report.",
            ),
        )

    def show_report(self):
        try:
            report = (self.monitor_dir / "last_report.txt").read_text(encoding="utf-8")
        except FileNotFoundError:
            report = tr("尚未记录到需要排查的关灯事件。", "No unexpected shutoffs recorded.")
        except (OSError, UnicodeError):
            report = tr("无法读取本机关灯报告。", "Could not read the latest shutoff report.")
        QMessageBox.information(self, tr("最近关灯报告", "Latest shutoff report"), report)

    def update_watch(self, text):
        if self.watch.isChecked():
            self.watch_status.setText(text)

    def update_sample(self, state):
        if (
            self.watch.isChecked()
            and self.current
            and not self.quitting
            and not self.in_schedule
            and not self.callback
            and not self.modified
            and not any(s.isSliderDown() for s in self.sliders.values())
            and self.state != state
        ):
            self.display({}, state)

    def change_watch(self, enabled):
        if not self.current:
            return
        self.watch.setChecked(enabled)
        self.preferences.setValue("monitor", "1" if enabled else "0")
        self.preferences.sync()
        self.pin.setEnabled(not enabled)
        if enabled:
            self.pin.setChecked(True)
            self.watch_status.setText(tr("正在连接台灯…", "Connecting to the light…"))
            recorder = Recorder(self.monitor_dir, self.incident.emit, self.monitor_status.emit)
            asyncio.run_coroutine_threadsafe(self.radio.monitor(self.current, recorder), self.loop)
            self.message(
                tr(
                    "正在监控关灯。若要用手机连接，请在托盘菜单中断开蓝牙。",
                    "Monitoring shutoffs. Disconnect Bluetooth in the tray menu to use your phone.",
                )
            )
        else:
            self.watch_status.setText(tr("监控已关闭", "Monitoring off"))
            self.change_pin(False)

    def change_pin(self, enabled):
        if not enabled and self.watch.isChecked():
            return self.change_watch(False)
        self.generation += 1
        self.pin.setChecked(enabled)
        if not self.current:
            return
        future = asyncio.run_coroutine_threadsafe(self.radio.set_pinned(self.current, enabled), self.loop)
        if enabled:
            self.message(
                tr(
                    "已启用保持连接。使用手机前可在托盘右键菜单中断开。",
                    "Keeping the connection open. Disconnect from the tray menu before using your phone.",
                )
            )
        else:
            self.message(
                tr(
                    "已请求释放蓝牙，操作面板时将重新连接。",
                    "Disconnect requested. The panel will reconnect when needed.",
                )
            )
        return future

    def record(self, source, power):
        self.history.append((datetime.now(), source, bool(power)))

    def power_changed(self, power):
        if not self.current or self.quitting:
            return
        self.record("lamp", power)
        if self.callback or self.in_schedule or not self.state or self.state.power == power:
            return
        from dataclasses import replace

        self.display({"power": power}, replace(self.state, power=power))

    def show_history(self):
        sources = {
            "lamp": tr("灯具上报", "Lamp"),
            "schedule": tr("电脑定时请求", "Schedule"),
            "panel": tr("面板请求", "Panel"),
            "skill": tr("台灯技能", "Agent skill"),
        }
        lines = "\n".join(
            f"{when:%H:%M:%S}   {sources[source]}   {tr('开灯', 'On') if power else tr('关灯', 'Off')}"
            for when, source, power in reversed(self.history)
        ) or tr("暂无记录。", "No events yet.")
        QMessageBox.information(
            self,
            tr("最近开关记录", "Power history"),
            lines
            + tr(
                "\n\n仅记录本次运行。灯具上报只在蓝牙连接时可见。",
                "\n\nThis session only. Lamp events are available while Bluetooth is connected.",
            ),
        )

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            if not QApplication.activeModalWidget() and not QApplication.activePopupWidget():
                self.last_hide = time.monotonic()
                self.hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def page(self):
        self.selecting = False
        self.schedule_draft = None
        self.header.setVisible(not self.in_schedule)
        self.header_rule.setVisible(not self.in_schedule)
        self.status.setMinimumHeight(22 if self.in_schedule else 38)
        self.status.setAlignment(
            Qt.AlignmentFlag.AlignCenter
            if self.in_schedule
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        old = self.body
        self.body = QWidget()
        self.layout().replaceWidget(old, self.body)
        old.hide()
        old.deleteLater()
        box = QVBoxLayout(self.body)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(13)
        box.setContentsMargins(0, 7, 0, 0)
        self.message("")
        QTimer.singleShot(0, self.anchor)
        return box

    def message(self, text, error=False):
        self.status.setObjectName("error" if error else "caption")
        self.status.setText(text)
        self.status.style().polish(self.status)
        QTimer.singleShot(0, self.anchor)

    def run(self, fn, callback, message):
        if self.callback:
            return
        self.generation += 1
        self.callback = callback
        self.languages.setEnabled(False)
        self.header.language_button.setEnabled(False)
        self.body.setEnabled(False)
        self.message(message)

        async def work():
            try:
                value = fn()
                if asyncio.iscoroutine(value):
                    value = await value
            except (lamp.LampError, dyson_cloud.CloudError) as exc:
                self.completed.emit(None, str(exc))
            except Exception:
                self.completed.emit(
                    None,
                    tr(
                        "操作未完成，请检查网络、蓝牙或本机凭据后重试。",
                        "Action failed. Check your network, Bluetooth and local credentials.",
                    ),
                )
            else:
                self.completed.emit(value, "")

        asyncio.run_coroutine_threadsafe(work(), self.loop)

    def done(self, value, error):
        cb, self.callback = self.callback, None
        self.languages.setEnabled(True)
        self.header.language_button.setEnabled(True)
        self.body.setEnabled(True)
        if self.quitting:
            if cb == self.verify and value:
                dyson_cloud.cancel(value)
            self.quit_panel()
            return
        if error:
            if self.scheduled_action:
                self.finish_scheduled(error)
            if cb == self.choose:
                self.login()
            self.message(error, True)
        else:
            if self.scheduled_action:
                self.finish_scheduled("")
            cb(value)

    def login(self, reuse=False):
        self.setWindowTitle(tr("台灯控制  ·  等待登录", "Dyson Desk  ·  Sign in"))
        if self.challenge:
            dyson_cloud.cancel(self.challenge)
        self.challenge = None
        box = self.page()
        self.header.detail.setText(tr("蓝牙控制   /   首次连接", "Bluetooth  /  First connection"))
        self.header.state = None
        self.header.update()
        box.addWidget(label(tr("连接 MyDyson", "Connect to MyDyson"), "metric"))
        box.addWidget(
            label(
                tr(
                    "请使用已绑定台灯的账号登录。",
                    "Sign in with the account linked to your light.",
                ),
                "caption",
            )
        )
        if not reuse:
            self.email = QLineEdit()
            self.region = QLineEdit("GB")
            self.app_code = QLineEdit()
            self.app_code.setEchoMode(QLineEdit.EchoMode.Password)
            self.app_code.setMaxLength(256)
            self.app_code.returnPressed.connect(self.begin)
            self.email.returnPressed.connect(self.begin)
            self.region.returnPressed.connect(self.begin)
        self.email.setPlaceholderText(tr("MyDyson 登录邮箱", "MyDyson email address"))
        self.email.setMaxLength(254)
        self.region.setFixedWidth(68)
        self.region.setMaxLength(2)
        self.region.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.region.setAccessibleName(tr("账号注册地区代码", "Account region code"))
        box.addLayout(row(self.email, self.region))
        box.addWidget(
            label(
                tr(
                    "右侧填写账号地区代码，英国为 GB，美国为 US。",
                    "Enter your two-letter account region (e.g. GB or US).",
                ),
                "caption",
            )
        )
        if not dyson_cloud.app_code_configured():
            self.app_code.setPlaceholderText(tr("应用授权码（与邮件验证码不同）", "App authorization code"))
            box.addWidget(self.app_code)
            help_text = label(tr(
                "需另行获得应用授权。请勿在此处输入密码或邮件验证码。",
                "Separate app authorization is required. Never enter a password or email verification code in this field.",
            ), "caption")
            help_text.setWordWrap(True)
            box.addWidget(help_text)
        else:
            self.app_code.hide()
        box.addSpacing(5)
        box.addWidget(button(tr("发送邮箱验证码", "Send verification code"), self.begin, "primary"))
        self.email.setFocus()
        self.message(
            tr(
                "这是非官方本地工具。登录信息仅发送给 Dyson，台灯授权保存在当前用户的 Windows 凭据管理器中。",
                "Unofficial app. Only Dyson receives your sign-in details. Windows Credential Manager stores the device authorization.",
            )
        )

    def begin(self):
        email, country = self.email.text().strip(), self.region.text().strip().upper()
        if "@" not in email or len(country) != 2 or not country.isascii() or not country.isalpha():
            self.message(
                tr("请填写邮箱和两位地区代码。", "Enter your email and two-letter account region."), True
            )
            return
        code = self.app_code.text().strip()
        self.app_code.clear()
        self.run(
            partial(dyson_cloud.begin, email, country, **({"app_code": code} if code else {})),
            self.verify,
            tr("正在向 Dyson 请求验证码…", "Requesting a code from Dyson…"),
        )

    def verify(self, challenge, reuse=False):
        self.setWindowTitle(tr("台灯控制  ·  等待验证", "Dyson Desk  ·  Verify account"))
        self.challenge = challenge
        self.header.detail.setText(tr("蓝牙控制   /   首次连接", "Bluetooth  /  First connection"))
        box = self.page()
        box.addWidget(label(tr("验证 MyDyson 账号", "Verify your MyDyson account"), "metric"))
        box.addWidget(
            label(
                tr(
                    "请输入发到登录邮箱的验证码和账号密码。",
                    "Enter your email code and MyDyson password.",
                ),
                "caption",
            )
        )
        if not reuse:
            self.otp = QLineEdit()
            self.password = QLineEdit()
            self.password.setEchoMode(QLineEdit.EchoMode.Password)
            self.password.returnPressed.connect(self.finish)
            self.otp.returnPressed.connect(self.password.setFocus)
        self.otp.setPlaceholderText(tr("邮箱验证码", "Email verification code"))
        self.otp.setMaxLength(12)
        self.password.setPlaceholderText(tr("MyDyson 密码", "MyDyson password"))
        box.addWidget(self.otp)
        box.addWidget(self.password)
        box.addWidget(button(tr("验证并连接台灯", "Verify and connect"), self.finish, "primary"))
        box.addWidget(
            button(tr("返回登录或重新发送", "Go back or request a new code"), self.login, "link")
        )
        self.otp.setFocus()
        self.message(
            tr(
                "电脑不会保存账号密码或验证码。请先退出手机上的 MyDyson，以便电脑连接台灯。",
                "Your password and code are never saved. Close MyDyson on your phone so this PC can connect.",
            )
        )

    def finish(self):
        code, password = self.otp.text().strip(), self.password.text()
        if not code or not password:
            self.message(
                tr("请填写验证码和密码。", "Enter both your verification code and password."), True
            )
            return
        if password.strip() == code:
            self.password.clear()
            self.message(
                tr(
                    "第二栏请填平时登录 MyDyson 的账号密码，验证码只填第一栏。",
                    "Enter the email code in the first field and your usual MyDyson password in the second.",
                ),
                True,
            )
            return
        self.password.clear()
        self.otp.clear()
        self.run(
            partial(dyson_cloud.finish, self.challenge, password, code),
            self.choose,
            tr("正在验证并查找已绑定的台灯…", "Verifying your account and finding your lights…"),
        )

    def choose(self, items):
        self.challenge = None
        if not items:
            self.login()
            self.message(
                tr(
                    "此账号下没有找到已绑定的 Morph 台灯。", "No Morph desk lights found on this account."
                ),
                True,
            )
        elif len(items) == 1:
            self.select(lamp.Lamp(*items[0]))
        else:
            box = self.page()
            self.selecting = True
            self.selection_title = label("", "metric")
            box.addWidget(self.selection_title)
            choices = QComboBox()
            for parts in items:
                choices.addItem(lamp.Lamp(*parts).label)
            box.addWidget(choices)
            self.connect_button = button(
                "", lambda: self.select(lamp.Lamp(*items[choices.currentIndex()])), "primary"
            )
            self.cancel_button = button("", self.login, "link")
            box.addWidget(self.connect_button)
            box.addWidget(self.cancel_button)
            self.translate_selection()

    def translate_selection(self):
        self.setWindowTitle(tr("Dyson Desk  ·  选择台灯", "Dyson Desk  ·  Choose a light"))
        self.header.detail.setText(tr("蓝牙控制   /   首次连接", "Bluetooth  /  First connection"))
        self.selection_title.setText(tr("选择一盏台灯", "Choose a light"))
        self.connect_button.setText(tr("连接所选台灯", "Connect selected light"))
        self.cancel_button.setText(tr("取消", "Cancel"))

    def select(self, selected):
        self.current = selected
        self.load_plan()
        try:
            lamp.remember(selected)
        except Exception:
            QMessageBox.warning(
                self,
                tr("授权未保存", "Authorization not saved"),
                tr(
                    "Windows 凭据管理器不可用。本次仍可控制台灯，关闭后需重新登录。",
                    "Windows Credential Manager is unavailable. You can use the lamp now, but you will need to sign in again after closing the app.",
                ),
            )
        self.controls()

    def controls(self, initial_read=True):
        self.setWindowTitle(tr("台灯控制  ·  Dyson Desk", "Dyson Desk  ·  Light controls"))
        self.in_schedule = False
        self.watch.setEnabled(True)
        self.pin.setEnabled(not self.watch.isChecked())
        self.release.setEnabled(True)
        box = self.page()
        box.setSpacing(8)
        self.header.detail.setText(
            self.current.label + tr("   /   等待读取", "   /   Waiting for a reading")
        )
        self.power = button(tr("电源", "Power"), self.toggle, "primary")
        self.refresh = button(tr("刷新", "Refresh"), self.sync)
        box.addLayout(row(self.power, self.refresh))
        self.values = {}
        self.sliders = {}
        self.state = None
        self.modified = set()
        for key, name, unit, step in [
            ("lumens", tr("亮度", "Brightness"), " lm", 10),
            ("kelvin", tr("色温", "Color temperature"), " K", 50),
        ]:
            val = label("—", "metric")
            box.addLayout(row(label(name), None, val))
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(name)
            slider.setRange(*lamp.CHANNELS[key][2:])
            slider.setSingleStep(step)
            slider.setPageStep(step * 5)
            if key == "kelvin":
                slider.setObjectName("temp")
            slider.valueChanged.connect(lambda x, v=val, u=unit: v.setText(str(x) + u))
            slider.valueChanged.connect(lambda _, k=key: self.modified.add(k))
            self.values[key] = val
            self.sliders[key] = slider
            box.addWidget(slider)
        self.apply = button(tr("应用调节", "Apply"), self.adjust, "apply")
        self.apply.setToolTip(tr("手动调节可能影响自动模式", "Manual changes may affect automatic modes"))
        self.scenes = [
            button(name, partial(self.sync, preset=i), "scene")
            for i, name in enumerate(
                (tr("学习", "Study"), tr("放松", "Relax"), tr("精细", "Precision")), 1
            )
        ]
        box.addLayout(row(*self.scenes, self.apply))
        box.addWidget(rule())
        self.switches = {}
        for key, name, tip in [
            ("auto", tr("自动亮度", "Auto brightness"), tr("随环境光调整", "Match ambient light")),
            (
                "motion",
                tr("人体感应", "Motion sensing"),
                tr("靠近开灯 · 无活动 5 分钟后关灯", "Off after 5 min without motion"),
            ),
            (
                "daylight",
                tr("日光同步", "Daylight sync"),
                tr("跟随灯内的地点和时间", "Follow local daylight"),
            ),
        ]:
            switch = Toggle(name, lambda value, k=key: self.sync(**{k: value}))
            self.switches[key] = switch
            box.addLayout(row(label(name), None, label(tip, "caption"), switch))
        box.addWidget(rule())
        active = self.plan.mode != "off" or self.plan.off_time
        schedule = button(
            tr("每日计划  ·  已启用", "Daily schedule  ·  On")
            if active
            else tr("每日计划  ›", "Daily schedule  ›"),
            self.schedule_page,
            "link",
        )
        box.addLayout(
            row(schedule, None, button(tr("移除本机授权", "Remove access"), self.reset, "link"))
        )
        for item in [self.power, self.apply, *self.sliders.values(), *self.scenes]:
            item.setEnabled(False)
        if initial_read:
            self.sync()

    def toggle(self):
        self.sync(power=int(not self.state.power))

    def adjust(self):
        changes = {
            key: s.value()
            for key, s in self.sliders.items()
            if key in self.modified and s.value() != getattr(self.state, key)
        }
        if changes:
            self.sync(**changes)
        else:
            self.message(tr("拖动滑块后点“应用调节”。", "Move a slider, then select Apply."))

    def sync(self, **changes):
        if "power" in changes and not self.callback:
            self.record("schedule" if self.scheduled_action else "panel", changes["power"])
        self.run(
            partial(
                self.radio.execute,
                self.current,
                **({"source": tr("电脑定时", "Schedule")} if self.scheduled_action else {}),
                **changes,
            ),
            partial(self.display, changes),
            tr("蓝牙连接中，正在读取实际状态…", "Reading the lamp over Bluetooth…")
            if not changes
            else tr("正在发送调节指令并读取台灯状态…", "Applying changes and checking the lamp…"),
        )

    def skill_command(self, args, respond):
        if not self.current:
            respond(
                {
                    "ok": False,
                    "error": tr(
                        "请先在 Dyson Desk 面板登录并选择台灯。",
                        "Sign in and choose a light in Dyson Desk.",
                    ),
                }
            )
            return
        if self.callback or self.quitting or QApplication.activeModalWidget():
            respond(
                {
                    "ok": False,
                    "busy": bool(self.callback and not self.quitting),
                    "error": tr(
                        "面板正在操作，未发送指令。请稍后再试。",
                        "The panel is busy. No command was sent. Try again shortly.",
                    ),
                }
            )
            return

        async def execute():
            try:
                return await perform(self.radio, self.current, args)
            except lamp.LampError as exc:
                return {"ok": False, "error": str(exc)}
            except Exception:
                return {
                    "ok": False,
                    "error": tr(
                        "未能确认本次指令，请查询台灯状态。",
                        "Could not confirm the change. Check the lamp status.",
                    ),
                }

        def finish(result):
            respond(result)
            if not result["ok"]:
                self.message(result["error"], True)
                return
            state = lamp.State(**result["state"])
            changes = result["requested"]
            if "power" in changes:
                self.record("skill", changes["power"])
            if self.in_schedule:
                self.header.state = state
                self.header.detail.setText(
                    self.current.label
                    + (
                        tr("   ·   已开灯", "   ·   On")
                        if state.power
                        else tr("   ·   已关灯", "   ·   Off")
                    )
                )
                self.header.update()
                self.message(tr("台灯状态已同步。", "Lamp status updated."))
            elif self.modified and not changes:
                self.message(
                    tr(
                        "技能已读取台灯状态，保留面板上尚未应用的调节。",
                        "The agent checked the light. Your pending edits are unchanged.",
                    )
                )
            else:
                self.display(changes, state)

        self.run(execute, finish, tr("正在执行台灯技能…", "Running the lamp skill…"))

    def display(self, changes, state):
        self.setWindowTitle(tr("台灯控制  ·  已同步", "Dyson Desk  ·  Connected"))
        self.header.state = self.state = state
        self.header.update()
        self.header.detail.setText(
            self.current.label
            + (tr("   ·   已开灯", "   ·   On") if state.power else tr("   ·   已关灯", "   ·   Off"))
        )
        self.tray.setToolTip(
            tr("Dyson Desk  ·  上次读取  ", "Dyson Desk  ·  Last reading  ")
            + (f"{state.lumens} lm   {state.kelvin} K" if state.power else tr("关灯", "Off"))
        )
        self.power.setText(tr("关灯", "Turn off") if state.power else tr("开灯", "Turn on"))
        self.power.setEnabled(True)
        self.apply.setEnabled(state.power)
        for item in self.scenes:
            item.setEnabled(state.power)
        for key, switch in self.switches.items():
            switch.value = getattr(state, key, None)
            switch.setEnabled(switch.value is not None)
            switch.setAccessibleDescription(
                {True: tr("已开", "On"), False: tr("已关", "Off"), None: tr("读取失败", "Unavailable")}[
                    switch.value
                ]
            )
            switch.setToolTip(
                tr("未读取到该模式，请刷新重试", "Mode unavailable. Select Refresh to try again.")
                if switch.value is None
                else ""
            )
            switch.update()
        for key, slider in self.sliders.items():
            value = getattr(state, key)
            slider.setValue(value)
            self.values[key].setText(f"{value}" + (" lm" if key == "lumens" else " K"))
            slider.setEnabled(state.power)
        self.modified.clear()
        now = datetime.now().strftime("%H:%M:%S")
        note = tr("手动调节可能影响自动模式。", "Manual changes can exit auto mode.")
        if any(s.value is None for s in self.switches.values()):
            note = tr("灰色居中的开关尚未读取，请刷新。", "Select Refresh to check unavailable switches.")
        detail = (
            tr("已确认电源", "Power confirmed")
            if "power" in changes
            else tr("已读取状态", "Status updated")
        )
        self.message(f"{now}  {detail}" + tr("。", ". ") + note)
        if changes.get("power") and state.power:
            if not state.lumens:
                self.values["lumens"].setText("—")
            version = self.generation
            QTimer.singleShot(700, lambda: self.refresh_output(version))

    def refresh_output(self, version):
        if (
            version == self.generation
            and self.current
            and not self.callback
            and not self.quitting
            and not self.in_schedule
            and not self.modified
        ):
            self.quiet(self.radio.output(self.current))

    def reset(self):
        if self.callback:
            return
        if (
            QMessageBox.question(
                self,
                tr("移除本机授权", "Remove access"),
                tr(
                    "将清除电脑保存的台灯授权，手机绑定保持不变。继续吗？",
                    "Clear the lamp authorization and schedule from this PC? Your phone will stay paired.",
                ),
            )
            == QMessageBox.StandardButton.Yes
        ):
            try:
                lamp.forget()
            except Exception:
                self.message(
                    tr(
                        "未能清除本机凭据，请检查 Windows 凭据管理器。",
                        "Could not clear local access. Check Windows Credential Manager.",
                    ),
                    True,
                )
                return
            self.history.clear()
            self.change_pin(False)
            self.watch.setEnabled(False)
            self.preferences.clear()
            self.pin.setEnabled(False)
            self.release.setEnabled(False)
            self.current = None
            self.tray.setToolTip(tr("Dyson Desk  ·  台灯控制", "Dyson Desk  ·  Light controls"))
            self.login()

    def closeEvent(self, event):
        event.ignore()
        self.hide()

    def quit_panel(self):
        if self.callback:
            self.quitting = True
            self.hide()
            return
        if self.challenge:
            dyson_cloud.cancel(self.challenge)
        self.quitting = True
        self.tray.hide()
        if self.preparing and not self.preparing.done():
            self.preparing.cancel()
        future = asyncio.run_coroutine_threadsafe(self.radio.close(), self.loop)
        try:
            future.result(timeout=5)
        except Exception:
            future.cancel()
        self.loop.call_soon_threadsafe(self.loop.stop)
        QApplication.quit()


def startup_test(app):
    """Exercise the frozen Qt and WinRT modules without using accounts or hardware."""
    from bleak.backends.winrt.client import BleakClientWinRT
    from bleak.backends.winrt.scanner import BleakScannerWinRT
    from winrt.windows.devices.bluetooth import BluetoothLEDevice
    import certifi
    import ssl
    from wake import Schedule

    if not all((BleakClientWinRT, BleakScannerWinRT, BluetoothLEDevice)):
        return 2
    ssl.create_default_context(cafile=certifi.where())
    Schedule(mode="sunrise", place="London").wake_time(datetime.now().date())
    window = Panel(startup_check=True)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    app.processEvents()
    if window.grab().isNull() or window.windowIcon().isNull():
        return 3
    QTimer.singleShot(0, window.quit_panel)
    return app.exec()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    load_language()
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    if "--self-test" in sys.argv:
        sys.exit(startup_test(app))
    # A second shortcut click should reveal the existing panel, even in the overflow tray.
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    channel = "DeskLightTray-v1"
    peer = QLocalSocket()
    peer.connectToServer(channel)
    if peer.waitForConnected(300):
        peer.disconnectFromServer()
        sys.exit(0)
    if not server.listen(channel):
        peer.abort()
        peer.connectToServer(channel)
        if peer.waitForConnected(1000):
            peer.disconnectFromServer()
            sys.exit(0)
        QMessageBox.warning(
            None,
            tr("台灯控制", "Light controls"),
            tr(
                "无法启动托盘服务，请退出其他实例后重试。",
                "Could not start the tray app. Close other instances and try again.",
            ),
        )
        sys.exit(1)
    panel = Panel()
    skill_server = Server(panel, panel.skill_command)

    def reopen():
        conn = server.nextPendingConnection()
        if conn:
            conn.close()
            conn.deleteLater()
        panel.reveal()

    server.newConnection.connect(reopen)
    if "--schedule" in sys.argv and panel.current and not panel.callback:
        panel.schedule_page()
        QTimer.singleShot(40, panel.reveal)
    elif "--monitor" not in sys.argv or not panel.current:
        QTimer.singleShot(40, panel.reveal)
    sys.exit(app.exec())
