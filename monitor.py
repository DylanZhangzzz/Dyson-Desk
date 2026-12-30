"""Local lamp diagnostics. Only lamp readings and fixed event labels are stored."""

import json
import time
from datetime import datetime
from pathlib import Path

from ui_language import tr


def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def mode(value):
    chinese = {True: "开", False: "关", None: "未知"}[value]
    english = {True: "On", False: "Off", None: "Unknown"}[value]
    return tr(chinese, english)


class Recorder:
    def __init__(self, directory: Path, alert, status=lambda text: None):
        self.directory = directory
        self.alert = alert
        self.status = status
        self.last_report = None
        self.previous = None
        self.last_state = None
        self.last_time = None
        self.pending = None
        self.interrupted = False
        self.bad_disk = False
        self._write("start")

    def _write(self, event, **data):
        try:
            self.directory.mkdir(exist_ok=True, parents=True)
            path = self.directory / "events.jsonl"
            if path.exists() and path.stat().st_size >= 4 * 1024 * 1024:
                path.replace(self.directory / "previous.jsonl")
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(dict(time=stamp(), event=event, **data), ensure_ascii=False) + "\n")
            self.bad_disk = False
        except OSError:
            self.bad_disk = True
            self.status(tr("无法保存监控记录", "Could not save the monitoring record."))

    def command(self, source, target):
        self.pending = (time.time(), source, bool(target))
        self._write("command", source=source, power=bool(target))

    def gap(self, reason):
        self.interrupted = True
        self.pending = None
        self._write("gap", reason=reason)
        self.status(tr("监控中断 · 正在重连", "Monitoring interrupted · reconnecting"))

    def discovered(self):
        self._write("discovered")

    def beacon(self, count, strongest):
        if not self.interrupted:
            return
        self._write("beacon", count=count, rssi=strongest)
        observed_zh = "收到广播" if count else "未收到广播"
        observed_en = "Bluetooth signal detected" if count else "No Bluetooth signal"
        observed = tr(observed_zh, observed_en)
        self.status(
            tr("{observed} · 开关未知 · {time}", "{observed} · Power unknown · {time}").format(
                observed=observed, time=f"{datetime.now():%H:%M:%S}"
            )
        )

    def stop(self):
        self._write("stop")

    def _observe(self, value, event, **data):
        now = time.time()
        if self.last_time is not None and not self.interrupted and not 0 <= now - self.last_time <= 15:
            self.gap("采样间隔异常")
        source = None
        changed = self.previous is not None and value != self.previous
        if self.pending:
            when, who, target = self.pending
            if not 0 <= now - when <= 5:
                self.pending = None
            elif target == value:
                source = who
                self.pending = None
        self._write(event, power=value, source=source, after_gap=self.interrupted, **data)
        was_on = self.previous
        self.previous = value
        self.last_time = now
        gap, self.interrupted = self.interrupted, False
        if changed and was_on and not source:
            detail_zh = (
                "监控曾中断，恢复时发现灯已关，关灯时刻和原因未知。"
                if gap
                else "灯具从开变为关，前 5 秒未记录到本程序的关灯指令。"
            )
            detail_en = (
                "The light was off when monitoring resumed. The time and cause of the shutoff are unknown."
                if gap
                else "The light turned off. This app recorded no shutoff command in the previous 5 seconds."
            )
            timestamp = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
            report = f"{timestamp}  {tr(detail_zh, detail_en)}"
            s = self.last_state
            if s and s.power:
                reading_zh = (
                    "\n最近开灯读数为 {lumens} lm，{kelvin} K。人体感应{motion}，"
                    "自动亮度{auto}，日光同步{daylight}。"
                )
                reading = tr(
                    reading_zh,
                    "\nLast reading while the light was on: {lumens} lm, {kelvin} K. Motion sensing {motion}, "
                    "auto brightness {auto}, daylight sync {daylight}.",
                ).format(
                    lumens=s.lumens,
                    kelvin=s.kelvin,
                    motion=mode(s.motion),
                    auto=mode(s.auto),
                    daylight=mode(s.daylight),
                )
                report += reading
                if s.motion:
                    motion_note_zh = "\n可排查人体感应超时，未记录到人员活动数据。"
                    report += tr(
                        motion_note_zh,
                        "\nThe motion sensor may have timed out. No motion data was recorded.",
                    )
            conclusion_zh = "\n无法区分灯上按键、灯内计划或其他控制，也没有电压读数。"
            report += tr(
                conclusion_zh,
                "\nThe app cannot tell whether a button, a schedule or another control switched the light off. Voltage data is unavailable.",
            )
            self.last_report = report
            self._write("incident", report=report)
            try:
                path = self.directory / "last_report.txt"
                tmp = path.with_suffix(".tmp")
                tmp.write_text(report, encoding="utf-8")
                tmp.replace(path)
            except OSError:
                self.status(tr("无法保存关灯报告", "Could not save the lamp-off report."))
            self.alert(report)
        return changed

    def power(self, value):
        return self._observe(bool(value), "power")

    def sample(self, state):
        changed = self._observe(
            state.power,
            "sample",
            lumens=state.lumens,
            kelvin=state.kelvin,
            auto=state.auto,
            motion=state.motion,
            daylight=state.daylight,
        )
        self.last_state = state
        if not self.bad_disk:
            self.status(
                tr("监控中 · {time} · {power}", "Monitoring · {time} · {power}").format(
                    time=f"{datetime.now():%H:%M:%S}",
                    power=tr("开灯" if state.power else "关灯", "On" if state.power else "Off"),
                )
            )
        return changed
