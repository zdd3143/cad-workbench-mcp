"""A sheet viewer with model-to-paper hit testing. All annotations here are previews."""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


def text_box(r):
    return rotated_box(r["x"], r["y"], r["height"], r["width"], r["rotation"], r["text"], r["kind"])


@lru_cache(maxsize=8192)
def rotated_box(x, y, h, width, rotation, text, kind):
    h = max(0.001, h)
    rows = text.split("\n")
    w = h * width * max(sum(0.68 if ord(c) < 128 else 1.10 for c in s) for s in rows)
    w = max(w, h * 0.5)
    low, high = (-1.6 * h * len(rows), 0.15 * h) if kind == "MTEXT" else (-h * 0.17, h * 1.20)
    rad = math.radians(rotation)
    c, s = math.cos(rad), math.sin(rad)
    pts = [(x + u * c - v * s, y + u * s + v * c) for u in (0, w) for v in (low, high)]
    xs, ys = zip(*pts)
    return (min(xs), min(ys), max(xs), max(ys))


def wall_line(r):
    a, b, y = r["start"], r["end"], r["center"]
    return ((a, y), (b, y)) if r["direction"] == "水平" else ((y, a), (y, b))


class Canvas(QWidget):
    selected = Signal(object)
    detail = Signal(object)
    zoomed = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(290, 230)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("图纸预览，滚轮放大，按住拖动")
        self.setCursor(Qt.OpenHandCursor)
        self.paper = None
        self.page = (1.0, 1.0)
        self.full = None
        self.zoom = 1.0
        self.pan = QPointF()
        self.drag = None
        self.mode = ""
        self.targets = []
        self.choice = None
        self.hover = None
        self.distance = 0
        self.revision = 0
        self.timer = QTimer(self, singleShot=True, interval=170)
        self.timer.timeout.connect(self.refine)
        self.dots = QPixmap(20, 20)
        self.dots.fill(QColor("#e8eff2"))
        q = QPainter(self.dots)
        q.fillRect(10, 10, 1, 1, QColor("#c1d1d7"))
        q.end()

    def show_sheet(self, result, frame):
        self.paper, _, self.page = result
        self.frame = frame
        self.set_mode("")
        self.fit()

    def set_mode(self, mode, targets=()):
        self.mode = mode
        self.targets = targets
        self.choice = self.hover = None
        self.distance = 0
        self.setCursor(Qt.OpenHandCursor)
        self.update()

    def factor(self):
        return self.zoom * min((self.width() - 48) / self.page[0], (self.height() - 50) / self.page[1])

    def rect_for_sheet(self):
        w, h = [v * self.factor() for v in self.page]
        return QRectF(
            (self.width() - w) / 2 + self.pan.x(), (self.height() - h) / 2 + self.pan.y(), w, h
        )

    def screen(self, x, y):
        left, b, r, t = self.frame["box"]
        rect = self.rect_for_sheet()
        return QPointF(
            rect.left() + (x - left) * rect.width() / (r - left),
            rect.top() + (t - y) * rect.height() / (t - b),
        )

    def draw_rect(self, r):
        x, y, X, Y = text_box(r)
        return QRectF(self.screen(x, Y), self.screen(X, y)).normalized()

    def draw_line(self, r, amount=0):
        p, q = wall_line(r)
        dx, dy = (0, amount) if r["direction"] == "水平" else (amount, 0)
        return self.screen(p[0] + dx, p[1] + dy), self.screen(q[0] + dx, q[1] + dy)

    def fit(self):
        self.zoom = 1.0
        self.pan = QPointF()
        self.changed()

    def changed(self):
        self.revision += 1
        self.full = None
        self.zoomed.emit(self.zoom)
        if self.paper is not None:
            r = self.rect_for_sheet()
            mx, my = (
                max(0, (r.width() - self.width()) / 2 + 30),
                max(0, (r.height() - self.height()) / 2 + 30),
            )
            self.pan = QPointF(max(-mx, min(mx, self.pan.x())), max(-my, min(my, self.pan.y())))
            self.timer.start()
        self.update()

    def zoom_by(self, step, center=None):
        if self.paper is None:
            return
        old = self.zoom
        self.zoom = max(1.0, min(90.0, old * step))
        if self.zoom <= 1:
            self.fit()
            return
        if center is None:
            center = QPointF(self.rect().center())
        rel = center - QPointF(self.rect().center())
        self.pan = rel - (rel - self.pan) * (self.zoom / old)
        self.changed()

    def locate(self, r):
        self.choice = r
        self.hover = None
        self.fit()
        if not r:
            return
        if r.get("direction"):
            v = QRectF(*self.draw_line(r)).normalized()
            limit = 36
            width = 0.51
        else:
            v = self.draw_rect(r)
            limit = 60
            width = 0.31
        self.zoom = max(
            1.0,
            min(
                limit,
                self.width() * width / max(1.0, v.width()),
                self.height() * 0.60 / max(1.0, v.height()),
            ),
        )
        self.pan = (QPointF(self.rect().center()) - v.center()) * self.zoom
        self.changed()

    def refine(self):
        if self.paper is None or self.zoom < 1.35:
            return
        r = self.rect_for_sheet()
        crop = r.intersected(QRectF(self.rect())).translated(-r.topLeft())
        if crop.isEmpty():
            return
        k = self.factor()
        self.detail.emit(
            (self.revision, tuple(v / k for v in crop.getCoords()), k * 1.4 * self.devicePixelRatioF())
        )

    def sharper(self, rev, result):
        if rev == self.revision:
            self.full = result[:2]
            self.update()

    def resizeEvent(self, event):
        self.changed()
        super().resizeEvent(event)

    def hit(self, pos):
        if not self.targets:
            return None
        best = 12.0
        nearest = None
        for r in self.targets:
            if self.mode == "wall":
                a, b = self.draw_line(r)
                dist = math.hypot(
                    max(a.x() - pos.x(), pos.x() - b.x(), 0), max(b.y() - pos.y(), pos.y() - a.y(), 0)
                )
            else:
                rect = self.draw_rect(r)
                dist = math.hypot(
                    max(rect.left() - pos.x(), pos.x() - rect.right(), 0),
                    max(rect.top() - pos.y(), pos.y() - rect.bottom(), 0),
                )
                dist += min(3.0, (rect.center() - pos).manhattanLength() / 40.0)
            if dist < best:
                nearest = r
                best = dist
        return nearest

    def wheelEvent(self, event):
        self.zoom_by(1.3 ** (event.angleDelta().y() / 120), event.position())
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag = (event.position(), self.pan)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag:
            self.pan = self.drag[1] + event.position() - self.drag[0]
            self.changed()
        else:
            self.hover = self.hit(event.position())
            self.setCursor(Qt.PointingHandCursor if self.hover else Qt.OpenHandCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.LeftButton:
            click = (event.position() - self.drag[0]).manhattanLength() < 5
            self.drag = None
            self.setCursor(Qt.OpenHandCursor)
            if click:
                match = self.hit(event.position())
                if match:
                    self.selected.emit(match)

    def leaveEvent(self, event):
        self.hover = None
        self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_0:
            self.fit()
        elif event.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_by(1.4)
        elif event.key() == Qt.Key_Minus:
            self.zoom_by(1 / 1.4)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawTiledPixmap(self.rect(), self.dots)
        if self.paper is None:
            p.setPen(QColor("#4d6a78"))
            p.drawText(self.rect(), Qt.AlignCenter, "请打开一份图纸")
            p.end()
            return
        paper = self.rect_for_sheet()
        for i in [6, 3, 1]:
            p.fillRect(paper.adjusted(-i, -i / 2, i, i * 1.3), QColor(25, 49, 56, 9))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(paper, self.paper)
        if self.full:
            img, box = self.full
            left, top, w, h = [v * self.factor() for v in box]
            p.drawImage(QRectF(left + paper.left(), top + paper.top(), w, h), img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setClipRect(paper)
        if self.mode == "wall":
            p.setPen(QPen(QColor(0, 125, 125, 140), 4, Qt.SolidLine, Qt.RoundCap))
            for r in self.targets:
                p.drawLine(*self.draw_line(r))
        for obj, color in [(self.hover, "#e97515"), (self.choice, "#047075")]:
            if not obj:
                continue
            col = QColor(color)
            if "direction" in obj:
                a, b = self.draw_line(obj)
                p.setPen(QPen(col, 6, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(a, b)
                if obj is self.choice and self.distance:
                    c, d = self.draw_line(obj, self.distance)
                    orange = QColor("#d86213")
                    p.setPen(QPen(orange, 4, Qt.DashLine, Qt.RoundCap))
                    p.drawLine(c, d)
            else:
                rect = self.draw_rect(obj).adjusted(-4, -3, 4, 3)
                p.setPen(QPen(col, 2))
                col.setAlpha(33)
                p.setBrush(col)
                p.drawRoundedRect(rect, 3, 3)
        p.end()
