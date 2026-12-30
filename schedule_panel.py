"""Private local schedule for the Windows tray app. All actions are opt-in."""

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLineEdit, QSpinBox

from wake import Schedule, due


def next_action(plan, now):
    candidates = []
    wake = plan.wake_time(now.date())
    if wake:
        if wake <= now:
            wake = plan.wake_time(now.date() + timedelta(days=1))
        candidates.append((wake, "开灯"))
    if plan.off_time:
        end = datetime.combine(now.date(), datetime.strptime(plan.off_time, "%H:%M").time())
        if end <= now:
            end += timedelta(days=1)
        candidates.append((end, "关灯"))
    if not candidates:
        return "暂未设置自动开关时间"
    if len(candidates) == 2 and candidates[0][0] == candidates[1][0]:
        candidates = candidates[1:]

    def describe(moment, action):
        day = "今天" if moment.date() == now.date() else "明天"
        return f"{day} {moment:%H:%M} {action}"

    return "   ·   ".join(describe(*event) for event in sorted(candidates))


class SchedulePanel:
    """Methods used by the control panel; the timer serializes with all other BLE work."""

    def load_plan(self):
        identifier = sha256(self.current.serial.encode()).hexdigest()[:24]
        self.preferences = QSettings("DeskLightTray", identifier)
        self.plan = Schedule()
        self.retry_after = datetime.min
        self.failed_attempts = 0
        try:
            saved = json.loads(self.preferences.value("plan", "{}"))
            plan = Schedule(**saved)
            plan.validate()
            self.plan = plan
        except (ValueError, TypeError, OverflowError):
            pass

    def schedule_page(self):
        from panel_widgets import button, row
        from schedule_widgets import (
            STYLE,
            ModeBar,
            PlanBanner,
            PlanSwitch,
            clock_edit,
            divider,
            field,
            section,
            stepper,
        )

        self.in_schedule = True
        box = self.page()
        self.body.setStyleSheet(STYLE)
        box.setContentsMargins(0, 0, 0, 5)
        box.setSpacing(0)
        banner = PlanBanner()
        box.addWidget(banner)
        box.addWidget(divider())
        box.addSpacing(18)
        box.addLayout(section("定时开灯"))
        box.addSpacing(12)
        modes = ModeBar(self.plan.mode)
        box.addWidget(modes)
        clock = clock_edit("wakeClock", self.plan.clock)
        clock_row = field("开灯时间", stepper("开灯时间", clock))
        city = QLineEdit(self.plan.place)
        city.setObjectName("city")
        city.setAccessibleName("日出地点")
        city.setPlaceholderText("英文城市名或经纬度坐标")
        city.setToolTip("例如 London 或 51.50,-0.12（纬度,经度）")
        city.setMaxLength(100)
        city.setFixedSize(260, 40)
        city.setClearButtonEnabled(True)
        city_row = field("地点", city)
        offset = QSpinBox()
        offset.setObjectName("offset")
        offset.setRange(-120, 120)
        offset.setValue(self.plan.offset)
        offset.setSuffix(" 分钟")
        offset.setToolTip("负数提前，正数延后，最多两小时")
        offset_row = field("相对日出", stepper("相对日出", offset))
        off = PlanSwitch(bool(self.plan.off_time))
        end = clock_edit("offClock", self.plan.off_time or "23:00")
        end_row = field("关灯时间", stepper("关灯时间", end))

        def add_field(item):
            item.layout().setContentsMargins(0, 12, 0, 0)
            box.addWidget(item)

        add_field(clock_row)
        add_field(city_row)
        add_field(offset_row)
        box.addSpacing(20)
        box.addWidget(divider())
        box.addSpacing(18)
        box.addLayout(section("定时关灯", off))
        add_field(end_row)
        box.addSpacing(22)
        box.addWidget(divider())
        box.addSpacing(20)
        back = button("返回", self.back_to_controls, "scheduleBack")
        submit = button("保存计划", lambda: save(), "savePlan")
        back.setFixedHeight(46)
        submit.setFixedHeight(46)
        actions = row(back, submit)
        actions.setStretch(0, 1)
        actions.setStretch(1, 2)
        box.addLayout(actions)

        def collect():
            return Schedule(
                mode=modes.mode(),
                place=city.text().strip(),
                offset=offset.value(),
                clock=clock.time().toString("HH:mm"),
                off_time=end.time().toString("HH:mm") if off.isChecked() else "",
            )

        def update(*_):
            plan = collect()
            solar = plan.mode == "sunrise"
            city_row.setVisible(solar)
            offset_row.setVisible(solar)
            clock_row.setVisible(plan.mode == "fixed")
            end_row.setVisible(off.isChecked())
            end.setEnabled(off.isChecked())
            self.status.setMinimumHeight(36 if solar else 22)
            note = "计划按本地时间执行，需保持电脑唤醒和托盘程序运行。"
            if solar:
                note += "\n日出时间离线计算，地点仅保存在本机。"
            try:
                plan.validate()
                text = next_action(plan, datetime.now())
            except ValueError as exc:
                submit.setEnabled(False)
                if solar and not plan.place:
                    banner.preview.setText("填写地点，预览日出唤醒时间")
                    self.message(note)
                else:
                    banner.preview.setText("暂时无法计算开灯时间")
                    self.message(str(exc), True)
            else:
                submit.setEnabled(True)
                banner.preview.setText(text)
                self.message(note)
            self.anchor()

        def save():
            plan = collect()
            try:
                plan.validate()
                if plan.mode != "off":
                    plan.wake_time(datetime.now().date())
            except ValueError as exc:
                self.message(str(exc), True)
                return
            now = datetime.now()
            self.preferences.setValue("plan", json.dumps(asdict(plan), ensure_ascii=False))
            # Never replay an action that had already passed when a schedule was saved.
            for key, when in (
                ("on", plan.wake_time(now.date())),
                (
                    "off",
                    datetime.combine(now.date(), datetime.strptime(plan.off_time, "%H:%M").time())
                    if plan.off_time
                    else None,
                ),
            ):
                self.preferences.setValue(
                    key, now.date().isoformat() if when and when <= now else ""
                )
            self.preferences.sync()
            if self.preferences.status() != QSettings.Status.NoError:
                self.message("无法保存计划，请检查 Windows 用户设置。", True)
                return
            self.plan = plan
            self.retry_after = datetime.min
            self.failed_attempts = 0
            self.back_to_controls()

        modes.group.idToggled.connect(lambda _, checked: update() if checked else None)
        city.textChanged.connect(update)
        offset.valueChanged.connect(update)
        clock.timeChanged.connect(update)
        end.timeChanged.connect(update)
        off.toggled.connect(update)
        update()

    def back_to_controls(self):
        self.controls()

    def tick(self):
        if not self.current or self.callback or self.quitting or QApplication.activeModalWidget():
            return
        if self.plan.mode == "off" and not self.plan.off_time:
            return
        now = datetime.now()
        if now < self.retry_after:
            return
        try:
            action = due(
                self.plan, now, self.preferences.value("on", ""), self.preferences.value("off", "")
            )
        except ValueError:
            self.retry_after = now + timedelta(minutes=30)
            self.message("无法计算日出时间，请检查每日计划。", True)
            return
        if not action:
            return
        self.retry_after = now + timedelta(minutes=2)
        self.scheduled_action = (action, now.date().isoformat())
        power = int(action == "on")
        if self.in_schedule:
            self.record("电脑定时请求", power)
            self.run(
                partial(self.radio.execute, self.current, power=power),
                self.schedule_result,
                "正在执行已保存的计划…",
            )
        else:
            self.sync(power=power)

    def schedule_result(self, state):
        self.header.state = state
        self.header.update()
        self.header.detail.setText(
            self.current.label + ("   ·   已开灯" if state.power else "   ·   已关灯")
        )
        self.message("已按计划开灯。" if state.power else "已按计划关灯。")

    def finish_scheduled(self, error):
        action, day = self.scheduled_action
        self.scheduled_action = None
        if error:
            self.failed_attempts += 1
            if self.failed_attempts < 3:
                return
            self.tray.showMessage("Solarcycle Morph", "定时操作失败，请检查台灯供电和蓝牙连接。")
        self.preferences.setValue(action, day)
        self.preferences.sync()
        self.failed_attempts = 0
        self.retry_after = datetime.min
