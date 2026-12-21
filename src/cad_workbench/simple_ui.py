"""Task-oriented local workbench. Heavy drawing operations share a single background worker."""

from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from .simple_canvas import Canvas
from .simple_model import Drawing, name_of, sources
from .simple_style import STYLE, TEAL, Choice, badge, button, divider, group, icon, line, task
from .simple_tasks import Tasks
from .workspace import OUT, ROOT


class Workbench(Tasks, QMainWindow):
    done = Signal(object)
    progress = Signal(str)
    refined = Signal(object)

    def __init__(self, parent_dir=OUT):
        super().__init__()
        self.setWindowTitle("CAD 工作台")
        self.setWindowIcon(icon("brand", TEAL))
        self.setStyleSheet(STYLE)
        self.setMinimumSize(825, 568)
        bounds = self.screen().availableGeometry()
        self.resize(min(1200, bounds.width() - 32), min(770, bounds.height() - 48))
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cad-local")
        self.busy = False
        self.closing = False
        self.output = parent_dir / "核对记录"
        self.library = parent_dir / "我的图纸"
        self.book = None
        self.index = -1
        self.mode = "home"
        self.files = sources()
        if self.library.is_dir():
            recent = [
                p
                for p in self.library.iterdir()
                if p.is_file() and p.suffix.lower() in (".dwg", ".dxf")
            ]
            self.files.extend(
                (p, p.stem) for p in sorted(recent, key=lambda p: p.stat().st_mtime, reverse=True)[:6]
            )
        container, main = group(True, "base", 0)
        self.setCentralWidget(container)
        head, h = group(False, "bar", 12, (18, 12, 18, 12))
        h.addWidget(badge("brand", "white", TEAL, 37))
        h.addWidget(line("CAD 工作台", "brand", False))
        h.addSpacing(14)
        self.source = Choice()
        self.source.setAccessibleName("当前图纸")
        self.source.setMinimumWidth(145)
        self.source.setMaximumWidth(330)
        self.source.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.source.setSizeAdjustPolicy(Choice.AdjustToMinimumContentsLengthWithIcon)
        for p, label in self.files:
            self.add_source(p, label)
        self.source.setCurrentIndex(-1)
        self.source.setPlaceholderText("选择最近的副本")
        self.source.activated.connect(lambda i: self.open_source(self.files[i][0]))
        h.addWidget(self.source, 3)
        self.open_btn = button("打开图纸", self.browse, "normal", "open")
        h.addWidget(self.open_btn)
        h.addStretch(1)
        main.addWidget(head)
        body, row = group(False, "group", 0)
        self.sidebar = QScrollArea()
        self.sidebar.setFixedWidth(342)
        self.sidebar.setWidgetResizable(True)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        row.addWidget(self.sidebar)
        sep = QWidget()
        sep.setFixedWidth(1)
        sep.setStyleSheet("background:#d3dee4")
        row.addWidget(sep)
        viewer, v = group(True, "base", 0)
        self.bar, bar = group(False, "bar", 5, (12, 9, 12, 9))
        self.canvas = Canvas()
        self.prev = button("", lambda: self.switch(self.index - 1), "tool", "left", "上一张")
        self.next_btn = button("", lambda: self.switch(self.index + 1), "tool", "right", "下一张")
        self.pages = Choice()
        self.pages.setAccessibleName("选择图纸页")
        self.pages.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.pages.setSizeAdjustPolicy(Choice.AdjustToMinimumContentsLengthWithIcon)
        self.pages.setMaxVisibleItems(14)
        self.pages.setMinimumWidth(100)
        self.pages.activated.connect(self.switch)
        bar.addWidget(self.prev)
        bar.addWidget(self.pages, 1)
        bar.addWidget(self.next_btn)
        bar.addSpacing(6)
        self.zoom_label = line("100%", "sub", False)
        self.zoom_label.setFixedWidth(54)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        bar.addWidget(button("", lambda: self.canvas.zoom_by(1 / 1.5), "tool", "minus", "缩小"))
        bar.addWidget(self.zoom_label)
        bar.addWidget(button("", lambda: self.canvas.zoom_by(1.5), "tool", "plus", "放大"))
        bar.addWidget(button("整张", self.canvas.fit, "flat", "fit", "显示整张图"))
        v.addWidget(self.bar)
        v.addWidget(self.canvas, 1)
        self.canvas.zoomed.connect(lambda z: self.zoom_label.setText(f"{round(z * 100)}%"))
        self.canvas.detail.connect(self.refine)
        self.canvas.selected.connect(self.pick)
        foot, ft = group(False, "rail", 9, (15, 10, 15, 10))
        self.msg = line("", "sub", False)
        self.msg.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.counter = line("", "sub", False)
        ft.addWidget(self.msg, 1)
        ft.addWidget(self.counter)
        self.loader = QProgressBar()
        self.loader.setFixedHeight(4)
        self.loader.setTextVisible(False)
        self.loader.setRange(0, 0)
        self.loader.hide()
        v.addWidget(self.loader)
        v.addWidget(foot)
        row.addWidget(viewer, 1)
        main.addWidget(body, 1)
        self.canvas.setEnabled(False)
        self.progress.connect(self.working)
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.tick)
        self.done.connect(self.finished)
        self.refined.connect(lambda pair: self.canvas.sharper(*pair))
        QShortcut(QKeySequence.Open, self, activated=self.browse)
        QShortcut(
            QKeySequence("Escape"),
            self,
            activated=lambda: self.home() if self.book and not self.busy else None,
        )
        self.home()

    def status(self, msg):
        self.msg.setText(msg)
        self.msg.setToolTip(msg)

    def tick(self):
        if self.busy:
            self.counter.setText(f"已用 {int(time.monotonic() - self.began)} 秒")

    def working(self, message):
        if not self.busy:
            return
        for prefix, plain in [
            ("建立墙线", "正在找出带门窗的直墙…"),
            ("构建墙段", "正在检查墙边的门窗、填充和尺寸…"),
            ("命中", "正在核对会跟着移动的内容…"),
            ("重新识别", "正在重新打开副本，检查移动结果…"),
            ("读取图纸并", "正在核对要改的文字…"),
            ("准备未改图", "正在对照原图…"),
            ("保存新", "正在保存并重新打开副本…"),
            ("逐条核对", "正在检查有没有误改其他内容…"),
            ("正在读取模型", "正在查找图上的文字…"),
            ("生成修改副本", "正在保存副本并对照原图…"),
        ]:
            if message.startswith(prefix):
                message = plain
                break
        if message.startswith("已核对源图，正在合并"):
            message = message.split("  ")[0] + " 页…"
        self.status(message)

    def add_source(self, p, label):
        self.source.addItem(label)
        self.source.setItemData(self.source.count() - 1, str(p), Qt.ToolTipRole)

    def enable(self):
        exists = bool(self.book)
        self.sidebar.setEnabled(not self.busy)
        self.canvas.setEnabled(exists and not self.busy)
        self.source.setEnabled(not self.busy and bool(self.files))
        self.open_btn.setEnabled(not self.busy)
        self.bar.setEnabled(exists and not self.busy)
        change = exists and self.mode not in ("review", "saved")
        self.prev.setEnabled(change and self.index > 0)
        self.next_btn.setEnabled(change and self.index < len(self.book.frames) - 1)
        self.pages.setEnabled(change)
        self.loader.setVisible(self.busy)
        if not self.busy:
            self.counter.setText(f"{self.index + 1} / {len(self.book.frames)} 张" if exists else "")

    def start(self, title, job, callback):
        if self.busy:
            return
        self.busy = True
        self.began = time.monotonic()
        self.counter.clear()
        self.clock.start()
        self.status(title)
        self.enable()
        self.error.hide()

        def worker():
            try:
                result = job(self.progress.emit)
            except Exception as exc:
                self.done.emit((None, None, exc))
            else:
                self.done.emit((callback, result, None))

        self.pool.submit(worker)

    def finished(self, response):
        callback, result, error = response
        self.busy = False
        self.clock.stop()
        self.enable()
        if error:
            self.pages.setCurrentIndex(self.index)
            self.source.setCurrentIndex(
                next((i for i, (p, _) in enumerate(self.files) if self.book and p == self.book.src), -1)
            )
            self.alert(error)
            return
        self.status("滚轮缩放 · 拖动查看 · 点「整张」还原")
        try:
            callback(result)
        except Exception as exc:
            self.alert(exc)

    def alert(self, exc):
        raw = str(exc)
        explain = raw
        messages = [
            (("源图", "已变", "指纹"), "图纸可能有更新。请重新打开图纸再操作。"),
            (("锁定",), "要改的内容已锁定，请在原软件中检查图层。"),
            (
                ("碰到另一段墙", "连接约束", "压扁", "超出图框"),
                "移到这里会影响相邻的墙或超出图纸。请试试更短的距离或相反方向。",
            ),
            (("收窄", "邻字", "压住"), "新文字太长，可能和旁边的内容重叠。请试着缩短文字。"),
            (("跨格式", "MTEXT", "自动收窄只"), "这段文字的排版较复杂，请搜索其中连续的几个字再改。"),
            (("ODA", "转换失败"), "图纸转换未完成。请检查文件能否打开，或在原软件中检查版本。"),
        ]
        for keys, msg in messages:
            if any(k in raw for k in keys):
                explain = msg
                break
        else:
            if self.mode == "wall":
                explain = "这段墙的连接关系无法安全调整，请换一段绿色的墙试试。"
        self.error.setText(explain)
        self.error.setToolTip(raw)
        self.error.show()
        self.status("操作未完成，原图仍然保留。")
        self.sidebar.verticalScrollBar().setValue(0)

    def refine(self, args):
        rev, clip, scale = args
        book, i = self.book, self.index
        if not book or self.busy or self.closing:
            return

        def worker():
            if self.closing or rev != self.canvas.revision or self.busy:
                return
            try:
                result = book.image(i, lambda _: None, clip, scale)
            except Exception:
                return
            if not self.closing:
                self.refined.emit((rev, result))

        self.pool.submit(worker)

    def browse(self):
        if self.busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, "打开图纸", str(ROOT), "CAD 图纸 (*.dwg *.dxf)")
        if path:
            self.open_source(Path(path))

    def open_path(self, p):
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))):
                raise OSError("无法打开文件")
        except OSError as e:
            self.alert(e)

    def my_files(self):
        try:
            self.library.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.alert(e)
            return
        self.open_path(self.library)

    def open_source(self, path, same_sheet=None):
        def prepare(notify):
            book = Drawing(path, notify)
            i = next((i for i, r in enumerate(book.frames) if r["handle"] == same_sheet), book.first)
            return book, i, book.image(i, notify)

        def opened(data):
            book, i, img = data
            self.book = book
            if not any(p == book.src for p, _ in self.files):
                self.files.append((book.src, book.src.name))
                self.add_source(book.src, book.src.name)
            self.source.setCurrentIndex(next(k for k, (p, _) in enumerate(self.files) if p == book.src))
            self.source.setToolTip(str(book.src))
            self.pages.clear()
            for n, r in enumerate(book.frames):
                name = name_of(r, n)
                self.pages.addItem(name)
                self.pages.setItemData(n, name, Qt.ToolTipRole)
            self.show_page(i, img)
            self.home()

        self.start("正在打开图纸…", prepare, opened)

    def show_page(self, i, img):
        self.index = i
        self.pages.setCurrentIndex(i)
        self.pages.setToolTip(self.pages.itemText(i))
        self.canvas.show_sheet(img, self.book.frames[i])
        self.enable()

    def switch(self, i):
        if self.busy or not self.book or not 0 <= i < len(self.book.frames) or i == self.index:
            return

        def opened(img):
            self.show_page(i, img)
            if self.mode == "text":
                self.text_page()
            elif self.mode == "wall":
                self.wall_page()
            elif self.mode == "print":
                self.print_rows.setCurrentRow(i)
            else:
                self.home()

        self.start(f"正在打开第 {i + 1} 张图…", lambda notify: self.book.image(i, notify), opened)

    def panel(self, mode, title):
        self.mode = mode
        self.canvas.set_mode("")
        old = self.sidebar.takeWidget()
        if old:
            old.deleteLater()
        pane, layout = group(True, "side", 12, (20, 21, 20, 18))
        self.sidebar.setWidget(pane)
        self.layout_left = layout
        if mode != "home":
            layout.addWidget(button("返回首页", self.home, "flat", "back"), 0, Qt.AlignLeft)
        layout.addWidget(line(title, "title"))
        self.error = line("", "bad")
        self.error.hide()
        layout.addWidget(self.error)
        self.enable()
        return layout

    def home(self):
        layout = self.panel("home", "想做什么？")
        self.canvas.fit()
        self.status("滚轮缩放 · 拖动查看 · 点「整张」还原")
        if not self.book:
            layout.addWidget(line("先打开一份 DWG 或 DXF 图纸。", "sub"))
            layout.addWidget(button("选择图纸", self.browse, "primary", "open"))
        else:
            layout.addWidget(line("点图名换页，滚动鼠标放大图纸。", "sub"))
            layout.addSpacing(5)
            layout.addWidget(
                task("edit", "改文字", "改图名、房间名或门窗编号", self.start_text, TEAL, "#dff3ef")
            )
            layout.addWidget(
                task(
                    "wall", "移动墙体", "在图上选墙，门窗一起移", self.start_wall, "#2562a1", "#e4effb"
                )
            )
            layout.addWidget(
                task(
                    "print",
                    "打印图纸",
                    "勾选要打印的页，生成 PDF",
                    self.print_page,
                    "#93531a",
                    "#fff0da",
                )
            )
            if self.book.free:
                layout.addWidget(line("没有识别到分张图纸，当前显示整幅图。", "sub"))
        layout.addStretch(1)
        layout.addWidget(button("打开我的图纸", self.my_files, "flat", "open"), 0, Qt.AlignLeft)
        layout.addWidget(divider())
        row, bar = group()
        icon_view = QLabel()
        icon_view.setPixmap(icon("shield", TEAL).pixmap(18, 18))
        bar.addWidget(icon_view)
        bar.addWidget(line("每次修改都另存副本，保留原图。", "good"), 1)
        layout.addWidget(row)

    def closeEvent(self, event):
        if self.busy:
            self.status("正在处理图纸，请等本次操作完成后再关闭。")
            event.ignore()
            return
        self.closing = True
        self.canvas.timer.stop()
        self.pool.shutdown(wait=True, cancel_futures=True)
        event.accept()


def launch():
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = Workbench()
    window.show()
    app.exec()
