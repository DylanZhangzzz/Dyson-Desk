"""Local styling and controls for the daily schedule editor."""

from math import cos, pi, sin

from PySide6.QtCore import QPointF, Qt, QTime
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QButtonGroup,
    QHBoxLayout,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from panel_widgets import label, paint_switch, row
from ui_language import tr

STYLE = """
QLabel#product {font: 500 15px "Segoe UI"; color:#434346;}
QLabel#planTitle {font-size:26px; font-weight:600; color:#18181a;}
QLabel#preview {font-size:13px; color:#606064;}
QLabel#section {font-size:16px; font-weight:600; color:#202022;}
QLabel#field {font-size:14px; color:#48484c;}
QLabel#hairline {background:#e6e6e8;}
QWidget#segments, QWidget#stepper {background:#f1f1f3; border-radius:12px;}
QPushButton[segment="true"] {border:1px solid transparent; background:transparent; min-height:34px; max-height:34px;
    padding:0; color:#555558; font-size:14px; border-radius:9px;}
QPushButton[segment="true"]:hover {color:#101010; background:#e5e5e8;}
QPushButton[segment="true"]:checked {color:white; background:#252527; font-weight:600;}
QPushButton[segment="true"]:focus {border-color:#bc9900;}
QPushButton#step {border:1px solid transparent; font: 20px "Segoe UI"; background:transparent; min-height:32px;
    border-radius:8px; padding:0; color:#242426;}
QPushButton#step:hover {background:white;}
QPushButton#step:pressed {background:#dddde0;}
QPushButton#step:disabled {color:#b5b5b9;}
QLineEdit#city, QTimeEdit, QSpinBox {padding:0; border:1px solid transparent;
    border-radius:8px; color:#202022; background:transparent; min-height:0;}
QTimeEdit {font: 600 18px "Segoe UI"; min-height:32px;}
QSpinBox {font-size:14px; font-weight:600; min-height:32px;}
QLineEdit#city {background:#f1f1f3; padding:0 12px; border-radius:10px; font-size:14px; min-height:38px;}
QLineEdit#city:focus, QTimeEdit:focus, QSpinBox:focus {border-color:#48484a; background:white;}
QPushButton#savePlan, QPushButton#scheduleBack {
    border:1px solid transparent; border-radius:12px; padding:0; font-size:15px; font-weight:600;
    min-height:44px; max-height:44px;}
QPushButton#savePlan {background:#ffcc00; color:#171717;}
QPushButton#savePlan:hover {background:#ffda3b;}
QPushButton#savePlan:pressed {background:#eaba00;}
QPushButton#savePlan:disabled {background:#f1f1f3; color:#929297;}
QPushButton#scheduleBack {background:#f1f1f3; color:#252527; font-weight:500;}
QPushButton#scheduleBack:hover {background:#e7e7e9;}
QPushButton#scheduleBack:pressed {background:#dcdcdf;}
QPushButton#step:focus, QPushButton#scheduleBack:focus, QPushButton#savePlan:focus {border-color:#39393b;}
"""


def divider():
    line = label("", "hairline")
    line.setFixedHeight(1)
    return line


class PlanBanner(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(125)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 16, 0, 15)
        box.setSpacing(0)
        box.addWidget(label("Dyson Desk", "product"))
        box.addStretch()
        box.addWidget(label(tr("每日计划", "Daily schedule"), "planTitle"))
        box.addSpacing(5)
        self.preview = label("", "preview")
        box.addWidget(self.preview)


class Symbol(QWidget):
    def __init__(self, sun):
        super().__init__()
        self.sun = sun
        self.setFixedSize(24, 24)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(
            QPen(
                QColor("#232325"),
                1.65,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        if self.sun:
            p.translate(12, 12)
            p.setBrush(QColor("#ffcf0b"))
            p.drawEllipse(QPointF(0, 0), 5, 5)
            for i in range(8):
                v = QPointF(cos(i * pi / 4), sin(i * pi / 4))
                p.drawLine(v * 8, v * 10)
        else:
            moon = QPainterPath(QPointF(10, 3))
            moon.cubicTo(6, 12, 14, 17, 21, 14)
            moon.cubicTo(19, 23, 6, 24, 3.5, 14)
            moon.cubicTo(2.3, 9, 5.5, 4, 10, 3)
            moon.closeSubpath()
            p.drawPath(moon)
            p.drawLine(17, 4, 17, 9)
            p.drawLine(QPointF(14.5, 6.5), QPointF(19.5, 6.5))
        p.end()


def section(text, toggle=None):
    line = row(Symbol(toggle is None), label(text, "section"), None)
    line.setSpacing(10)
    if toggle is not None:
        line.addWidget(toggle)
    return line


class PlanSwitch(QPushButton):
    def __init__(self, enabled):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(enabled)
        self.setObjectName("offSwitch")
        self.setAccessibleName(tr("定时关灯", "Scheduled shutoff"))
        self.setFixedSize(44, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        paint_switch(self, self.isChecked())


MODES = ("off", "fixed", "sunrise")


class ModeBar(QWidget):
    def __init__(self, selection):
        super().__init__()
        self.setObjectName("segments")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        box = QHBoxLayout(self)
        box.setContentsMargins(4, 4, 4, 4)
        box.setSpacing(2)
        self.group = QButtonGroup(self)
        for i, text in enumerate(
            (tr("关闭", "Off"), tr("固定时间", "Fixed time"), tr("日出唤醒", "At sunrise"))
        ):
            item = QPushButton(text)
            item.setObjectName("mode_" + MODES[i])
            item.setAccessibleName(tr("定时开灯，{mode}", "Scheduled wake, {mode}").format(mode=text))
            item.setProperty("segment", True)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.setFixedHeight(36)
            item.setCheckable(True)
            self.group.addButton(item, i)
            item.setChecked(MODES[i] == selection)
            box.addWidget(item, 1)

    def mode(self):
        return MODES[self.group.checkedId()]


def clock_edit(name, value):
    item = QTimeEdit(QTime.fromString(value, "HH:mm"))
    item.setObjectName(name)
    item.setDisplayFormat("HH:mm")
    return item


def stepper(title, editor):
    """Direct keyboard editing plus two large pointer targets."""
    wrapper = QWidget()
    wrapper.setObjectName("stepper")
    wrapper.setFixedSize(176, 40)
    box = QHBoxLayout(wrapper)
    box.setContentsMargins(3, 3, 3, 3)
    box.setSpacing(0)
    editor.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    editor.setAccessibleName(title)
    editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
    editor.setFixedHeight(34)
    editor.setKeyboardTracking(False)
    for sign, glyph, verb_zh, verb_en in ((-1, "−", "减少", "Decrease"), (1, "+", "增加", "Increase")):
        verb = tr(verb_zh, verb_en)
        btn = QPushButton(glyph)
        btn.setObjectName("step")
        btn.setFixedSize(34, 34)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAccessibleName(
            tr("{title}，{verb} 5 分钟", "{title}, {verb} 5 min").format(title=title, verb=verb)
        )
        btn.setToolTip(
            tr("减少 5 分钟", "Decrease 5 min") if sign < 0 else tr("增加 5 分钟", "Increase 5 min")
        )
        btn.setAutoRepeat(True)
        btn.setAutoRepeatInterval(100)
        if isinstance(editor, QSpinBox):
            btn.clicked.connect(lambda _, s=sign: editor.setValue(editor.value() + s * 5))

            def enabled(_, b=btn, s=sign):
                b.setEnabled(
                    editor.value() < editor.maximum() if s > 0 else editor.value() > editor.minimum()
                )

            editor.valueChanged.connect(enabled)
            enabled(None)
        else:
            btn.clicked.connect(lambda _, s=sign: editor.setTime(editor.time().addSecs(s * 300)))
        box.addWidget(btn)
        if sign < 0:
            box.addWidget(editor, 1)
    return wrapper


def field(title, control):
    wrapper = QWidget()
    box = row(label(title, "field"), None, control)
    box.setContentsMargins(0, 0, 0, 0)
    wrapper.setLayout(box)
    return wrapper
