"""Solarcycle desktop controller. Run using .venv/Scripts/pythonw.exe."""

import asyncio
import os
from monitor import Recorder
import sys
import threading
import time
from collections import deque
from pathlib import Path
from datetime import datetime
from functools import partial

from PySide6.QtCore import Qt, Signal, QTimer, QRectF, QEvent
from PySide6.QtGui import QColor, QPainter, QIcon, QCursor
from panel_widgets import label, button, row, paint_switch
from schedule_panel import SchedulePanel
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
    QSystemTrayIcon,
    QMenu,
)

import dyson_cloud
import lamp
from fast_ble import Controller
from lamp_actions import perform
from lamp_ipc import Server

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
        box.addWidget(label("Desk Light", "title"))
        box.addWidget(label("Solarcycle Morph  ·  CD06  /  非官方工具", "model"))
        self.detail = label("蓝牙控制", "caption")
        box.addWidget(self.detail)


class Panel(QWidget, SchedulePanel):
    incident = Signal(str)
    monitor_status = Signal(str)
    sample_event = Signal(object)
    completed = Signal(object, str)
    background = Signal(int, object)
    power_event = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("台灯控制  ·  Desk Light")
        self.setWindowIcon(tray_icon())
        self.setFixedWidth(416)
        self.last_hide = 0
        self.quitting = False
        self.setStyleSheet(STYLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 2, 22, 16)
        box.setSpacing(7)
        self.header = Header()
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
        self.tray.setToolTip("Desk Light  ·  台灯控制")
        self.menu = QMenu(self)
        self.menu.addAction("打开台灯面板", self.reveal)
        self.monitor_dir = Path(os.environ["LOCALAPPDATA"]) / "DeskLightTray" / "monitor"
        self.watch = self.menu.addAction("持续监控异常关灯")
        self.watch.setCheckable(True)
        self.watch.setEnabled(False)
        self.watch.triggered.connect(self.change_watch)
        self.watch_status = self.menu.addAction("监控已关闭")
        self.watch_status.setEnabled(False)
        self.menu.addAction("最近关灯报告", self.show_report)
        self.monitor_status.connect(self.update_watch)
        self.incident.connect(self.notify_off)
        self.menu.addSeparator()
        self.pin = self.menu.addAction("保持蓝牙连接（手机暂时无法连接）")
        self.pin.setCheckable(True)
        self.pin.setEnabled(False)
        self.pin.triggered.connect(self.change_pin)
        self.release = self.menu.addAction("立即断开蓝牙")
        self.release.setEnabled(False)
        self.release.triggered.connect(lambda: self.change_pin(False))
        self.menu.addAction("最近开关记录", self.show_history)
        self.menu.addSeparator()
        self.menu.addAction("退出", self.quit_panel)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate_tray)
        self.tray.show()
        try:
            self.current = lamp.recall()
        except Exception:
            self.login()
            self.message("无法读取 Windows 凭据管理器。可重新登录后重试。", True)
        else:
            if self.current:
                self.load_plan()
                watching = "--monitor" in sys.argv or self.preferences.value("monitor", "0") == "1"
                self.controls(initial_read=not watching)
                if watching:
                    self.change_watch(True)
            else:
                self.login()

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
            self.message("正在提前连接蓝牙，可以直接操作。")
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
            self.message("蓝牙已就绪。点“刷新”可同步手机或灯上的操作。")
        elif result is False:
            self.message("蓝牙尚未连接，下次操作时会重试。")
        elif isinstance(result, lamp.State) and not self.modified and self.state.power:
            self.display({}, result)

    def notify_off(self, report):
        self.tray.showMessage(
            "Solarcycle · 检测到关灯", report.splitlines()[0] + "\n右键托盘图标查看最近关灯报告。"
        )

    def show_report(self):
        try:
            report = (self.monitor_dir / "last_report.txt").read_text(encoding="utf-8")
        except FileNotFoundError:
            report = "尚未记录到需要排查的关灯事件。"
        except (OSError, UnicodeError):
            report = "无法读取本机关灯报告。"
        QMessageBox.information(self, "最近关灯报告", report)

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
            self.watch_status.setText("正在连接台灯…")
            recorder = Recorder(self.monitor_dir, self.incident.emit, self.monitor_status.emit)
            asyncio.run_coroutine_threadsafe(self.radio.monitor(self.current, recorder), self.loop)
            self.message("正在监控关灯。若要用手机连接，请在托盘菜单中断开蓝牙。")
        else:
            self.watch_status.setText("监控已关闭")
            self.change_pin(False)

    def change_pin(self, enabled):
        if not enabled and self.watch.isChecked():
            return self.change_watch(False)
        self.generation += 1
        self.pin.setChecked(enabled)
        if not self.current:
            return
        future = asyncio.run_coroutine_threadsafe(
            self.radio.set_pinned(self.current, enabled), self.loop
        )
        if enabled:
            self.message("已启用保持连接。使用手机前可在托盘右键菜单中断开。")
        else:
            self.message("已请求释放蓝牙，操作面板时将重新连接。")
        return future

    def record(self, source, power):
        self.history.append(f"{datetime.now():%H:%M:%S}   {source}   {'开灯' if power else '关灯'}")

    def power_changed(self, power):
        if not self.current or self.quitting:
            return
        self.record("灯具上报", power)
        if self.callback or self.in_schedule or not self.state or self.state.power == power:
            return
        from dataclasses import replace

        self.display({"power": power}, replace(self.state, power=power))

    def show_history(self):
        lines = "\n".join(reversed(self.history)) or "暂无记录。"
        QMessageBox.information(
            self, "最近开关记录", lines + "\n\n仅记录本次运行。灯具上报只在蓝牙连接时可见。"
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
                self.completed.emit(None, "操作未完成，请检查网络、蓝牙或本机凭据后重试。")
            else:
                self.completed.emit(value, "")

        asyncio.run_coroutine_threadsafe(work(), self.loop)

    def done(self, value, error):
        cb, self.callback = self.callback, None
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

    def login(self):
        self.setWindowTitle("台灯控制  ·  等待登录")
        if self.challenge:
            dyson_cloud.cancel(self.challenge)
        self.challenge = None
        box = self.page()
        self.header.detail.setText("蓝牙控制   /   首次连接")
        self.header.state = None
        self.header.update()
        box.addWidget(label("连接 MyDyson", "metric"))
        box.addWidget(label("需先配置应用授权，再使用已绑定台灯的账号登录。", "caption"))
        self.email = QLineEdit()
        self.email.setPlaceholderText("MyDyson 登录邮箱")
        self.email.setMaxLength(254)
        self.region = QLineEdit("GB")
        self.region.setFixedWidth(68)
        self.region.setMaxLength(2)
        self.region.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.region.setAccessibleName("账号注册地区代码")
        box.addLayout(row(self.email, self.region))
        box.addWidget(label("右侧填写账号地区代码，英国为 GB，美国为 US。", "caption"))
        box.addSpacing(5)
        box.addWidget(button("发送邮箱验证码", self.begin, "primary"))
        self.email.returnPressed.connect(self.begin)
        self.region.returnPressed.connect(self.begin)
        self.email.setFocus()
        self.message(
            "这是非官方本地工具。登录信息仅发送给 Dyson，台灯授权保存在当前用户的 Windows 凭据管理器中。"
        )

    def begin(self):
        email, country = self.email.text().strip(), self.region.text().strip().upper()
        if "@" not in email or len(country) != 2 or not country.isascii() or not country.isalpha():
            self.message("请填写邮箱和两位地区代码。", True)
            return
        self.run(
            partial(dyson_cloud.begin, email, country), self.verify, "正在向 Dyson 请求验证码…"
        )

    def verify(self, challenge):
        self.setWindowTitle("台灯控制  ·  等待验证")
        self.challenge = challenge
        box = self.page()
        box.addWidget(label("验证 MyDyson 账号", "metric"))
        box.addWidget(label("请输入发到登录邮箱的验证码和账号密码。", "caption"))
        self.otp = QLineEdit()
        self.otp.setPlaceholderText("邮箱验证码")
        self.otp.setMaxLength(12)
        self.password = QLineEdit()
        self.password.setPlaceholderText("MyDyson 密码")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.returnPressed.connect(self.finish)
        self.otp.returnPressed.connect(self.password.setFocus)
        box.addWidget(self.otp)
        box.addWidget(self.password)
        box.addWidget(button("验证并连接台灯", self.finish, "primary"))
        box.addWidget(button("返回登录或重新发送", self.login, "link"))
        self.otp.setFocus()
        self.message("电脑不会保存账号密码或验证码。请先退出手机上的 MyDyson，以便电脑连接台灯。")

    def finish(self):
        code, password = self.otp.text().strip(), self.password.text()
        if not code or not password:
            self.message("请填写验证码和密码。", True)
            return
        if password.strip() == code:
            self.password.clear()
            self.message("第二栏请填平时登录 MyDyson 的账号密码，验证码只填第一栏。", True)
            return
        self.password.clear()
        self.otp.clear()
        self.run(
            partial(dyson_cloud.finish, self.challenge, password, code),
            self.choose,
            "正在验证并查找已绑定的台灯…",
        )

    def choose(self, items):
        self.challenge = None
        if not items:
            self.login()
            self.message("此账号下没有找到已绑定的 Morph 台灯。", True)
        elif len(items) == 1:
            self.select(lamp.Lamp(*items[0]))
        else:
            box = self.page()
            box.addWidget(label("选择一盏台灯", "metric"))
            choices = QComboBox()
            for parts in items:
                choices.addItem(lamp.Lamp(*parts).label)
            box.addWidget(choices)
            box.addWidget(
                button(
                    "连接所选台灯",
                    lambda: self.select(lamp.Lamp(*items[choices.currentIndex()])),
                    "primary",
                )
            )
            box.addWidget(button("取消", self.login, "link"))

    def select(self, selected):
        self.current = selected
        self.load_plan()
        try:
            lamp.remember(selected)
        except Exception:
            QMessageBox.warning(
                self, "授权未保存", "Windows 凭据管理器不可用。本次仍可控制台灯，关闭后需重新登录。"
            )
        self.controls()

    def controls(self, initial_read=True):
        self.in_schedule = False
        self.watch.setEnabled(True)
        self.pin.setEnabled(not self.watch.isChecked())
        self.release.setEnabled(True)
        box = self.page()
        box.setSpacing(8)
        self.header.detail.setText(self.current.label + "   /   等待读取")
        self.power = button("电源", self.toggle, "primary")
        self.refresh = button("刷新", self.sync)
        box.addLayout(row(self.power, self.refresh))
        self.values = {}
        self.sliders = {}
        self.state = None
        self.modified = set()
        for key, name, unit, step in [("lumens", "亮度", " lm", 10), ("kelvin", "色温", " K", 50)]:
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
        self.apply = button("应用调节", self.adjust, "apply")
        self.apply.setToolTip("手动调节可能影响自动模式")
        self.scenes = [
            button(name, partial(self.sync, preset=i), "scene")
            for i, name in enumerate(("学习", "放松", "精细"), 1)
        ]
        box.addLayout(row(*self.scenes, self.apply))
        box.addWidget(rule())
        self.switches = {}
        for key, name, tip in [
            ("auto", "自动亮度", "随环境光调整"),
            ("motion", "人体感应", "靠近开灯 · 无活动 5 分钟后关灯"),
            ("daylight", "日光同步", "跟随灯内的地点和时间"),
        ]:
            switch = Toggle(name, lambda value, k=key: self.sync(**{k: value}))
            self.switches[key] = switch
            box.addLayout(row(label(name), None, label(tip, "caption"), switch))
        box.addWidget(rule())
        active = self.plan.mode != "off" or self.plan.off_time
        schedule = button(
            "每日计划  ·  已启用" if active else "每日计划  ›", self.schedule_page, "link"
        )
        box.addLayout(row(schedule, None, button("移除本机授权", self.reset, "link")))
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
            self.message("拖动滑块后点“应用调节”。")

    def sync(self, **changes):
        if "power" in changes and not self.callback:
            self.record("电脑定时请求" if self.scheduled_action else "面板请求", changes["power"])
        self.run(
            partial(
                self.radio.execute,
                self.current,
                **({"source": "电脑定时"} if self.scheduled_action else {}),
                **changes,
            ),
            partial(self.display, changes),
            "蓝牙连接中，正在读取实际状态…" if not changes else "正在发送调节指令并读取台灯状态…",
        )

    def skill_command(self, args, respond):
        if not self.current:
            respond({"ok": False, "error": "请先在 Desk Light 面板登录并选择台灯。"})
            return
        if self.callback or self.quitting or QApplication.activeModalWidget():
            respond(
                {
                    "ok": False,
                    "busy": bool(self.callback and not self.quitting),
                    "error": "面板正在操作，未发送指令。请稍后再试。",
                }
            )
            return

        async def execute():
            try:
                return await perform(self.radio, self.current, args)
            except lamp.LampError as exc:
                return {"ok": False, "error": str(exc)}
            except Exception:
                return {"ok": False, "error": "未能确认本次指令，请查询台灯状态。"}

        def finish(result):
            respond(result)
            if not result["ok"]:
                self.message(result["error"], True)
                return
            state = lamp.State(**result["state"])
            changes = result["requested"]
            if "power" in changes:
                self.record("台灯技能", changes["power"])
            if self.in_schedule:
                self.header.state = state
                self.header.detail.setText(
                    self.current.label + ("   ·   已开灯" if state.power else "   ·   已关灯")
                )
                self.header.update()
                self.message("台灯状态已同步。")
            elif self.modified and not changes:
                self.message("技能已读取台灯状态，保留面板上尚未应用的调节。")
            else:
                self.display(changes, state)

        self.run(execute, finish, "正在执行台灯技能…")

    def display(self, changes, state):
        self.setWindowTitle("台灯控制  ·  已同步")
        self.header.state = self.state = state
        self.header.update()
        self.header.detail.setText(
            self.current.label + ("   ·   已开灯" if state.power else "   ·   已关灯")
        )
        self.tray.setToolTip(
            "Solarcycle Morph  ·  上次读取  "
            + (f"{state.lumens} lm   {state.kelvin} K" if state.power else "关灯")
        )
        self.power.setText("关灯" if state.power else "开灯")
        self.power.setEnabled(True)
        self.apply.setEnabled(state.power)
        for item in self.scenes:
            item.setEnabled(state.power)
        for key, switch in self.switches.items():
            switch.value = getattr(state, key, None)
            switch.setEnabled(switch.value is not None)
            switch.setAccessibleDescription(
                {True: "已开", False: "已关", None: "读取失败"}[switch.value]
            )
            switch.setToolTip("未读取到该模式，请刷新重试" if switch.value is None else "")
            switch.update()
        for key, slider in self.sliders.items():
            value = getattr(state, key)
            slider.setValue(value)
            self.values[key].setText(f"{value}" + (" lm" if key == "lumens" else " K"))
            slider.setEnabled(state.power)
        self.modified.clear()
        now = datetime.now().strftime("%H:%M:%S")
        note = "手动调节可能影响自动模式。"
        if any(s.value is None for s in self.switches.values()):
            note = "灰色居中的开关尚未读取，请刷新。"
        detail = "已确认电源" if "power" in changes else "已读取状态"
        self.message(f"{now}  {detail}。" + note)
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
                self, "移除本机授权", "将清除电脑保存的台灯授权，手机绑定保持不变。继续吗？"
            )
            == QMessageBox.StandardButton.Yes
        ):
            try:
                lamp.forget()
            except Exception:
                self.message("未能清除本机凭据，请检查 Windows 凭据管理器。", True)
                return
            self.history.clear()
            self.change_pin(False)
            self.watch.setEnabled(False)
            self.preferences.clear()
            self.pin.setEnabled(False)
            self.release.setEnabled(False)
            self.current = None
            self.tray.setToolTip("Desk Light  ·  台灯控制")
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


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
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
        QMessageBox.warning(None, "台灯控制", "无法启动托盘服务，请退出其他实例后重试。")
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
