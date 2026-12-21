"""Optional conversational entry. Reuse the normal preview and confirmation flows."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPushButton, QVBoxLayout

from .chat_plan import EXAMPLES, Endpoint, choose, interpret, location, resolve
from .simple_style import button, divider, group, line
from .simple_tasks import entries, note
from .simple_ui import Workbench


class Trial(Workbench):
    api = None
    pending = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setWindowTitle("CAD 工作台  ·  对话试用")
        self.canvas.zoomed.connect(self.arrange, Qt.QueuedConnection)

    def panel(self, mode, title):
        for mark, _ in getattr(self, "marks", ()):
            mark.hide()
            mark.deleteLater()
        self.marks = []
        return super().panel(mode, title)

    def arrange(self):
        taken = []
        for mark, r in self.marks:
            if "wall" in r:
                a, b = self.canvas.draw_line(r)
                center = (a + b) / 2
            else:
                center = self.canvas.draw_rect(r).center()
            mark.move(round(center.x() - 13), round(center.y() - 13))
            box = mark.geometry()
            visible = self.canvas.rect().intersects(box) and not any(
                box.intersects(other) for other in taken
            )
            mark.setVisible(visible)
            if visible:
                taken.append(box)

    def settings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("选择对话方式")
        dlg.setMinimumWidth(455)
        grid = QVBoxLayout(dlg)
        grid.setContentsMargins(20, 18, 20, 18)
        grid.setSpacing(10)
        grid.addWidget(line("模型接口", "title"))
        grid.addWidget(
            line(
                "启用后，输入的改图指令会发送到下方地址，可能产生费用。图纸、截图和候选清单留在本机。",
                "warn",
            )
        )

        def field(name, value="", hint=""):
            grid.addWidget(line(name, "form"))
            edit = QLineEdit(value)
            edit.setPlaceholderText(hint)
            edit.setAccessibleName(name)
            grid.addWidget(edit)
            return edit

        url = field(
            "接口地址", self.api.url if self.api else "http://127.0.0.1:11434/v1/chat/completions"
        )
        model = field("模型名", self.api.model if self.api else "", "填服务中可用的模型名")
        key = field("API 密钥（仅本次打开有效）", "", "本机服务可留空，切换设置需重新输入")
        key.setEchoMode(QLineEdit.Password)
        message = line("", "bad")
        message.hide()
        grid.addWidget(message)

        def select(enable):
            try:
                api = (
                    Endpoint(url.text().strip(), model.text().strip(), key.text().strip())
                    if enable
                    else None
                )
            except ValueError as exc:
                message.setText(str(exc))
                message.show()
                return
            self.api = api
            dlg.accept()

        grid.addWidget(button("本次使用模型", lambda: select(True), "primary"))
        grid.addWidget(button("使用本机指令，不联网", lambda: select(False)))
        accepted = dlg.exec()
        key.clear()
        dlg.deleteLater()
        if accepted:
            self.home()

    def home(self):
        self.pending = None
        if not self.book:
            super().home()
            return
        layout = self.panel("home", "对话改图")
        self.canvas.fit()
        self.status("滚轮缩放 · 拖动查看 · 点「整张」还原")
        layout.addWidget(line(f"现在看的是第 {self.index + 1} 张。改字和移墙只在这一张里找。", "sub"))
        layout.addWidget(line("你想改哪里？", "form"))
        self.prompt(layout, False)
        layout.addWidget(divider())
        layout.addWidget(line("点一个例子，改几个字就能试。", "sub"))
        for text in EXAMPLES:
            layout.addWidget(button(text, lambda t=text: self.fill(t)))
        layout.addStretch(1)
        layout.addWidget(line("确认后才会另存副本。打印先勾选页码。", "good"))
        self.footer(layout)

    def footer(self, layout):
        layout.addWidget(divider())
        if self.api:
            layout.addWidget(line("新指令将发送至 " + self.api.host, "warn"))
        row, box = group()
        box.addWidget(line("模型已启用" if self.api else "本机指令 · 离线", "sub"), 1)
        box.addWidget(button("模型设置", self.settings, "flat", "more"))
        layout.addWidget(row)

    def prompt(self, layout, choosing):
        self.ask = QLineEdit()
        self.ask.setMaxLength(400)
        self.ask.setAccessibleName("输入修改要求")
        self.ask.setPlaceholderText("回复位置或序号" if choosing else "例如，把草稿改成复核稿")
        self.ask.setClearButtonEnabled(True)
        layout.addWidget(self.ask)
        send = button(
            "继续预览" if choosing else "发送给模型并预览" if self.api else "查看预览",
            self.submit,
            "primary",
            "right",
        )
        self.ask.returnPressed.connect(send.click)
        self.ask.textChanged.connect(lambda text: send.setEnabled(bool(text.strip())))
        send.setEnabled(False)
        layout.addWidget(send)
        self.ask.setFocus()

    def fill(self, text):
        self.ask.setText(text)
        self.ask.setFocus()
        self.ask.setCursorPosition(len(text))

    def submit(self):
        if self.busy:
            return
        s = self.ask.text().strip()
        if self.pending:
            d, rows = self.pending
            picked = choose(s, rows, self.frame)
            if picked:
                self.suggest(d, picked)
            else:
                self.alert("无法确定是哪一处。可以点列表中的一行，或回复对应的序号。")
            return
        book, index, api = self.book, self.index, self.api

        def worker(notify):
            d = interpret(s, api)
            return d, resolve(book, index, d, notify)

        self.start(
            "正在等模型回复…" if api else "正在本机查找…", worker, lambda pair: self.match(s, *pair)
        )

    def match(self, s, d, rows):
        if d["action"] == "print":
            self.print_page()
            self.check_pages(Qt.Unchecked)
            for n in d["pages"]:
                self.print_rows.item(n - 1).setCheckState(Qt.Checked)
            self.print_rows.scrollToItem(self.print_rows.item(d["pages"][0] - 1))
            return
        if len(rows) == 1:
            self.suggest(d, rows[0])
            return
        layout = self.panel("clarify", "你指的是哪一处？")
        self.pending = d, rows
        note(layout, "你的要求", s, "muted")
        self.canvas.set_mode(d["action"], rows)
        layout.addWidget(line(f"找到 {len(rows)} 处。点列表或图纸，也可以回复位置或序号。", "sub"))
        self.options = entries("选择具体位置")
        self.options.setMinimumHeight(90)
        for i, r in enumerate(rows, 1):
            self.options.addItem(f"{i}    " + location(r, self.frame))
            if len(rows) <= 20:
                mark = QPushButton(str(i), self.canvas)
                mark.setToolTip(location(r, self.frame))
                mark.setCursor(Qt.PointingHandCursor)
                mark.setStyleSheet(
                    "QPushButton{padding:0;min-height:22px;max-height:22px;min-width:22px;"
                    "max-width:22px;border:2px solid white;border-radius:13px;background:#006e66;color:white;"
                    "font-size:13px;font-weight:700}QPushButton:hover{background:#ad4b0d}"
                )
                mark.setFixedSize(26, 26)
                mark.clicked.connect(lambda checked=False, row=r: self.suggest(d, row))
                self.marks.append((mark, r))
        self.arrange()
        self.options.itemClicked.connect(lambda item: self.suggest(d, rows[self.options.row(item)]))
        self.options.itemActivated.connect(lambda item: self.suggest(d, rows[self.options.row(item)]))
        layout.addWidget(self.options, 1)
        self.prompt(layout, True)
        layout.addWidget(line("这一步在本机选择，不发送给模型。", "good"))

    def pick(self, r):
        if self.busy:
            return
        if self.mode == "clarify" and self.pending:
            d, rows = self.pending
            if r in rows:
                self.suggest(d, r)
        else:
            super().pick(r)

    def suggest(self, d, r):
        if self.busy or self.mode not in ("home", "clarify"):
            return
        self.pending = None
        if d["action"] == "text":
            self.text_page()
            self.find_text.setText(d["old"])
            self.choose_text(r)
            self.new_text.setText(d["new"])
            self.review_text()
        else:
            self.wall_page()
            self.choose_wall(r)
            sign = 1 if d["direction"] in ("右", "上") else -1
            self.direction.setCurrentIndex(self.direction.findData(sign))
            self.distance.setValue(d["mm"])
            self.preview_wall()


def launch():
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    trial = Trial()
    trial.show()
    app.exec()
