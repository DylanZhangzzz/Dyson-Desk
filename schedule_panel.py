"""Private local schedule for the Windows tray app. All actions are opt-in."""

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLineEdit, QSpinBox

from ui_language import tr
from wake import Schedule, due


def next_action(plan, now):
    candidates = []
    wake = plan.wake_time(now.date())
    if wake:
        if wake <= now:
            wake = plan.wake_time(now.date() + timedelta(days=1))
        candidates.append((wake, tr("开灯", "Turn on")))
    if plan.off_time:
        end = datetime.combine(now.date(), datetime.strptime(plan.off_time, "%H:%M").time())
        if end <= now:
            end += timedelta(days=1)
        candidates.append((end, tr("关灯", "Turn off")))
    if not candidates:
        return tr("暂未设置自动开关时间", "No automatic on/off times set")
    if len(candidates) == 2 and candidates[0][0] == candidates[1][0]:
        candidates = candidates[1:]

    def describe(moment, action):
        template = (
            tr("今天 {time} {action}", "Today {time} {action}")
            if moment.date() == now.date()
            else tr("明天 {time} {action}", "Tomorrow {time} {action}")
        )
        return template.format(time=moment.strftime("%H:%M"), action=action)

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

    def schedule_page(self, draft=None):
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
        self.setWindowTitle(tr("Dyson Desk  ·  每日计划", "Dyson Desk  ·  Daily schedule"))
        initial = draft if draft is not None else self.plan
        box = self.page()
        self.body.setStyleSheet(STYLE)
        box.setContentsMargins(0, 0, 0, 5)
        box.setSpacing(0)
        banner = PlanBanner()
        box.addWidget(banner)
        box.addWidget(divider())
        box.addSpacing(18)
        box.addLayout(section(tr("定时开灯", "Scheduled wake")))
        box.addSpacing(12)
        modes = ModeBar(initial.mode)
        box.addWidget(modes)
        clock = clock_edit("wakeClock", initial.clock)
        wake_title = tr("开灯时间", "Wake time")
        clock_row = field(wake_title, stepper(wake_title, clock))
        city = QLineEdit(initial.place)
        city.setObjectName("city")
        city.setAccessibleName(tr("日出地点", "Sunrise location"))
        city.setPlaceholderText(tr("英文城市名或经纬度坐标", "English city name or coordinates"))
        city.setToolTip(
            tr(
                "例如 London 或 51.50,-0.12（纬度,经度）",
                "For example, London or 51.50,-0.12 (latitude, longitude)",
            )
        )
        city.setMaxLength(100)
        city.setFixedSize(260, 40)
        city.setClearButtonEnabled(True)
        city_row = field(tr("地点", "Location"), city)
        offset = QSpinBox()
        offset.setObjectName("offset")
        offset.setRange(-120, 120)
        offset.setValue(initial.offset)
        offset.setSuffix(tr(" 分钟", " min"))
        offset.setToolTip(
            tr(
                "负数提前，正数延后，最多两小时",
                "Use negative minutes for earlier, positive for later (up to 2 hours).",
            )
        )
        offset_title = tr("相对日出", "Sunrise offset")
        offset_row = field(offset_title, stepper(offset_title, offset))
        off = PlanSwitch(bool(initial.off_time))
        end = clock_edit("offClock", initial.off_time or "23:00")
        end_title = tr("关灯时间", "Shutoff time")
        end_row = field(end_title, stepper(end_title, end))

        def add_field(item):
            item.layout().setContentsMargins(0, 12, 0, 0)
            box.addWidget(item)

        add_field(clock_row)
        add_field(city_row)
        add_field(offset_row)
        box.addSpacing(20)
        box.addWidget(divider())
        box.addSpacing(18)
        box.addLayout(section(tr("定时关灯", "Scheduled shutoff"), off))
        add_field(end_row)
        box.addSpacing(22)
        box.addWidget(divider())
        box.addSpacing(20)
        back = button(tr("返回", "Back"), self.back_to_controls, "scheduleBack")
        submit = button(tr("保存计划", "Save schedule"), lambda: save(), "savePlan")
        back.setFixedHeight(46)
        submit.setFixedHeight(46)
        actions = row(back, submit)
        actions.setStretch(0, 1)
        actions.setStretch(1, 2)
        box.addLayout(actions)

        def collect():
            return Schedule(
                mode=modes.mode(),
                place=city.text(),
                offset=offset.value(),
                clock=clock.time().toString("HH:mm"),
                off_time=end.time().toString("HH:mm") if off.isChecked() else "",
            )

        # Preserve unsaved input if the panel is recreated for a language change.
        self.schedule_draft = lambda: (collect(), end.time())

        def update(*_):
            plan = collect()
            solar = plan.mode == "sunrise"
            city_row.setVisible(solar)
            offset_row.setVisible(solar)
            clock_row.setVisible(plan.mode == "fixed")
            end_row.setVisible(off.isChecked())
            end.setEnabled(off.isChecked())
            self.status.setMinimumHeight(36 if solar else 22)
            note = tr(
                "计划按本地时间执行，需保持电脑唤醒和托盘程序运行。",
                "Keep the PC awake and the tray app running.",
            )
            if solar:
                note += "\n" + tr(
                    "日出时间离线计算，地点仅保存在本机。",
                    "Sunrise is calculated offline using your saved location.",
                )
            try:
                plan.validate()
                text = next_action(plan, datetime.now())
            except ValueError as exc:
                submit.setEnabled(False)
                if solar and not plan.place:
                    banner.preview.setText(
                        tr("填写地点，预览日出唤醒时间", "Enter a location to preview sunrise wake time")
                    )
                    self.message(note)
                else:
                    banner.preview.setText(
                        tr("暂时无法计算开灯时间", "Wake time cannot be calculated yet")
                    )
                    self.message(str(exc), True)
            else:
                submit.setEnabled(True)
                banner.preview.setText(text)
                self.message(note)
            self.anchor()

        def save():
            plan = collect()
            plan.place = plan.place.strip()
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
                self.preferences.setValue(key, now.date().isoformat() if when and when <= now else "")
            self.preferences.sync()
            if self.preferences.status() != QSettings.Status.NoError:
                self.message(
                    tr(
                        "无法保存计划，请检查 Windows 用户设置。",
                        "Could not save the schedule. Check your Windows user settings.",
                    ),
                    True,
                )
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
            self.message(
                tr(
                    "无法计算日出时间，请检查每日计划。",
                    "Could not calculate sunrise. Check the daily schedule.",
                ),
                True,
            )
            return
        if not action:
            return
        self.retry_after = now + timedelta(minutes=2)
        self.scheduled_action = (action, now.date().isoformat())
        power = int(action == "on")
        if self.in_schedule:
            self.record("schedule", power)
            self.run(
                partial(self.radio.execute, self.current, power=power),
                self.schedule_result,
                tr("正在执行已保存的计划…", "Running the saved schedule…"),
            )
        else:
            self.sync(power=power)

    def schedule_result(self, state):
        self.header.state = state
        self.header.update()
        self.header.detail.setText(
            self.current.label
            + ("   ·   " + tr("已开灯", "On") if state.power else "   ·   " + tr("已关灯", "Off"))
        )
        self.message(
            tr("已按计划开灯。", "Turned on according to schedule.")
            if state.power
            else tr("已按计划关灯。", "Turned off according to schedule.")
        )

    def finish_scheduled(self, error):
        action, day = self.scheduled_action
        self.scheduled_action = None
        if error:
            self.failed_attempts += 1
            if self.failed_attempts < 3:
                return
            self.tray.showMessage(
                "Dyson Desk",
                tr(
                    "定时操作失败，请检查台灯供电和蓝牙连接。",
                    "Scheduled action failed. Check lamp power and Bluetooth connection.",
                ),
            )
        self.preferences.setValue(action, day)
        self.preferences.sync()
        self.failed_attempts = 0
        self.retry_after = datetime.min
