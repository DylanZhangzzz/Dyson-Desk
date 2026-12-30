from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton


def paint_switch(widget, value):
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    active = "#424244" if widget.underMouse() else "#252527"
    inactive = "#bdbdc1" if widget.underMouse() else "#d0d0d4"
    p.setBrush(QColor(active if value else inactive))
    p.drawRoundedRect(QRectF(0, 1, 44, 24), 12, 12)
    p.setBrush(QColor("#ffffff" if widget.isEnabled() else "#aaaaac"))
    p.drawEllipse(12 if value is None else 21 if value else 3, 3, 20, 20)
    if widget.hasFocus():
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#bd9600"), 1.5))
        p.drawRoundedRect(QRectF(1, 1, 42, 24), 12, 12)
    p.end()


def label(text, role=""):
    item = QLabel(text)
    item.setObjectName(role)
    item.setTextFormat(Qt.TextFormat.PlainText)
    return item


def button(text, action, role=""):
    item = QPushButton(text)
    item.setObjectName(role)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.clicked.connect(lambda: action())
    return item


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(12)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout
