"""Shared desktop controls for the guided workbench."""

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

INK = "#18374b"
TEAL = "#076e67"
PATH = {
    "brand": "M4 20 12 3l8 17M7.5 13h9M4 5h3M17 5h3M3 17q9 7 18 0M12 2v4",
    "open": "M3 18V5a1 1 0 0 1 1-1h5l2 3h8a1 1 0 0 1 1 1v2M3 19l3-9h16l-3 9z",
    "edit": "M3 7V4h13v3M9.5 4v15M6 19h5M14 16l5-5 2 2-5 5-3 1z",
    "wall": "M9 3h6v18H9zM10 8l4-4M10 14l4-4M10 20l4-4M2 12h5m-2-3-3 3 3 3M17 12h5m-3-3 3 3-3 3",
    "print": "M6 8V3h12v5M6 17H3V9a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v8h-3M6 14h12v7H6zM17.5 11h.5",
    "left": "M14 5 7 12l7 7",
    "right": "M10 5l7 7-7 7",
    "back": "M20 12H4m7-7-7 7 7 7",
    "down": "M6 9l6 6 6-6",
    "fit": "M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4",
    "plus": "M5 12h14M12 5v14",
    "minus": "M5 12h14",
    "shield": "M12 3 4 6v6q0 6 8 10 8-4 8-10V6zM8 12l3 3 5-6",
    "more": "M4 6h5m4 0h7M4 12h10m4 0h2M4 18h3m4 0h9M9 4v4h4V4zM14 10v4h4v-4zM7 16v4h4v-4z",
    "ok": "M4 12l5 5L20 6",
    "paper": "M5 3h10l4 4v14H5zM14 3v5h5M8 12h8M8 16h6",
    "mouse": "M5 4l14 8-6 1 4 6-3 2-4-6-4 4z",
}


def icon(name, color=INK):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="none" stroke="{color}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" d="{PATH[name]}"/></svg>'
    vector = QSvgRenderer(QByteArray(svg.encode()))
    px = QPixmap(80, 80)
    px.fill(Qt.transparent)
    p = QPainter(px)
    vector.render(p)
    p.end()
    return QIcon(px)


class Choice(QComboBox):
    def __init__(self):
        super().__init__()
        self.arrow = icon("down")
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isEnabled():
            painter = QPainter(self)
            self.arrow.paint(painter, self.width() - 26, (self.height() - 17) // 2, 17, 17)
            painter.end()

    def wheelEvent(self, event):
        # Wheel zooming or scrolling the sidebar should not discard a selection.
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


def line(text="", tag="body", wrap=True):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setObjectName(tag)
    w.setWordWrap(wrap)
    if wrap:
        w.setMinimumWidth(0)
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return w


def button(text, fn, tag="normal", symbol=None, tooltip=None):
    w = QPushButton(text)
    w.setObjectName(tag)
    w.setCursor(Qt.PointingHandCursor)
    if symbol:
        w.setIcon(icon(symbol, "white" if tag == "primary" else INK))
        w.setIconSize(QSize(18, 18))
    if tooltip:
        w.setToolTip(tooltip)
        w.setAccessibleName(tooltip)
    w.clicked.connect(lambda _=False: fn())
    return w


def group(vertical=False, tag="group", gap=8, padding=(0, 0, 0, 0)):
    w = QWidget()
    w.setObjectName(tag)
    box = (QVBoxLayout if vertical else QHBoxLayout)(w)
    box.setContentsMargins(*padding)
    box.setSpacing(gap)
    return w, box


def badge(symbol, color, bg, size=42):
    sq = QLabel()
    sq.setFixedSize(size, size)
    sq.setAlignment(Qt.AlignCenter)
    sq.setStyleSheet("background:" + bg + ";border-radius:10px")
    sq.setPixmap(icon(symbol, color).pixmap(QSize(25, 25)))
    return sq


def task(symbol, title, desc, fn, color, bg):
    w = button("", fn, "task")
    w.setAccessibleName(title)
    w.setAccessibleDescription(desc)
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    w.setFixedHeight(84)
    box = QHBoxLayout(w)
    box.setContentsMargins(14, 8, 12, 8)
    box.setSpacing(12)
    box.addWidget(badge(symbol, color, bg))
    labels = QVBoxLayout()
    labels.setSpacing(3)
    labels.addWidget(line(title, "cardTitle", False))
    labels.addWidget(line(desc, "sub", False))
    box.addLayout(labels, 1)
    arr = QLabel()
    arr.setPixmap(icon("right", "#718791").pixmap(17, 17))
    box.addWidget(arr)
    for child in w.findChildren(QLabel):
        child.setAttribute(Qt.WA_TransparentForMouseEvents)
    return w


def divider():
    w = QFrame()
    w.setFixedHeight(1)
    w.setStyleSheet("background:#dce5e9")
    return w


STYLE = """
QMainWindow, QWidget#base, QWidget#side, QWidget#header, QWidget#bar, QWidget#rail {background:white}
QWidget {color:#18374b;font-family:"Microsoft YaHei UI","Microsoft YaHei";font-size:14px}
QLabel {background:transparent; border:none}
QLabel#brand {font-size:20px;font-weight:700}
QLabel#title {font-size:22px;font-weight:700}
QLabel#cardTitle {font-size:17px;font-weight:650}
QLabel#form {font-size:14px;font-weight:600}
QLabel#sub {font-size:13px;color:#526a78}
QLabel#good {font-size:13px;color:#096a62}
QLabel#warn {font-size:13px;color:#884612;background:#fff2de;border-radius:7px;padding:10px}
QLabel#bad {font-size:13px;color:#962b1a;background:#fff0eb;padding:10px;border-radius:7px}
QLabel#number {font-size:16px;color:#076e67;font-weight:600}
QWidget#bar {border-bottom:1px solid #d9e3e8}
QWidget#rail {border-top:1px solid #d9e3e8}
QWidget#callout {background:#edf7f4;border-radius:9px}
QWidget#muted {background:#f2f6f8;border-radius:8px}
QPushButton,QComboBox,QLineEdit,QDoubleSpinBox {background:white;border:1px solid #c8d6dc;border-radius:7px;min-height:34px;padding:1px 10px}
QPushButton {font-weight:500}
QPushButton#primary {color:white;background:#066e66;border-color:#066e66;min-height:41px;font-weight:600}
QPushButton#flat,QPushButton#tool {border-color:transparent;background:transparent}
QPushButton#tool {min-width:29px;max-width:29px;padding:0;min-height:30px}
QPushButton#task {text-align:left;min-height:80px;max-height:80px;border:1px solid #d4e0e4;border-radius:12px}
QPushButton:hover,QPushButton#task:hover,QPushButton#flat:hover,QPushButton#tool:hover {background:#eff8f7;border-color:#80b6b0}
QPushButton#primary:hover{background:#055c54}
QPushButton:pressed,QPushButton#task:pressed,QPushButton#tool:pressed,QPushButton#flat:pressed{background:#d8eeeb}
QPushButton#primary:pressed{background:#034940}
QPushButton:focus,QPushButton#task:focus,QComboBox:focus,QLineEdit:focus,QDoubleSpinBox:focus,QListWidget:focus{border:2px solid #278581}
QPushButton:disabled,QPushButton#primary:disabled{background:#e6eef1;color:#68808c;border-color:#dce5e8}
QComboBox {padding-right:12px}
QComboBox::drop-down {width:23px;border:none}
QComboBox QAbstractItemView {background:white;color:#163546;selection-background-color:#e1f2ef;selection-color:#09695f;outline:0}
QListWidget {border:1px solid #d5e1e6;border-radius:8px;background:white;outline:0}
QListWidget::item {padding:7px 5px;border-bottom:1px solid #edf0f4}
QListWidget::item:selected {color:#075952;background:#e1f3ee}
QListWidget::item:hover {background:#eef7f6;color:#096459}
QListWidget::indicator,QCheckBox::indicator {width:18px;height:18px}
QListWidget::indicator:unchecked {border:1px solid #91a8b2;border-radius:4px;background:white}
QListWidget::indicator:unchecked:hover {border-color:#076e67;background:#e5f5f1}
QProgressBar {height:4px;background:#e3eeef;border:none}
QProgressBar::chunk {background:#168379}
QScrollArea {background:white;border:none}
QScrollBar:vertical {width:10px;background:#f4f7f8}
QScrollBar::handle:vertical {min-height:24px;border-radius:4px;background:#bdcdd3}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QToolTip {background:#153647;color:white;padding:5px;border:0}
"""
