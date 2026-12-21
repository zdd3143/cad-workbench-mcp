"""Short, single-operation workflows for the everyday workbench."""

from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDoubleSpinBox, QLineEdit, QListWidget, QListWidgetItem

from .simple_model import deliver, label_for_text, name_of
from .simple_style import Choice, button, group, line


def note(layout, title, value, tag="callout"):
    box, inner = group(True, tag, 5, (12, 11, 12, 11))
    inner.addWidget(line(title, "sub"))
    inner.addWidget(line(value, "form"))
    layout.addWidget(box)


def entries(name):
    w = QListWidget()
    w.setAccessibleName(name)
    w.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    w.setTextElideMode(Qt.ElideRight)
    return w


def compact(s, n=16):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n] + "…"


def openings(r):
    return "、".join(f"{r[k]} 扇{label}" for k, label in (("doors", "门"), ("windows", "窗")) if r[k])


def pending_summary(pending):
    def category(reason):
        for prefix, plain in [
            ("家具", "家具"),
            ("Room_text", "房间名"),
            ("看线", "轮廓线"),
            ("其他填充", "其他填充"),
            ("非建筑尺寸", "其他尺寸"),
        ]:
            if reason.startswith(prefix):
                return plain
        return "其他图形"

    counts = Counter(category(s) for h, s in pending)
    names = "、".join(f"{n} 处{k}" for k, n in counts.items())
    return names + "留在原位，请检查是否需要另调。"


class Tasks:
    @property
    def frame(self):
        return self.book.frames[self.index]

    def pick(self, r):
        if self.busy:
            return
        if self.mode == "text":
            self.choose_text(r)
        elif self.mode == "wall":
            self.choose_wall(r)

    def start_text(self):
        self.start("正在找出图中的文字…", self.book.text_catalog, lambda _: self.text_page())

    def text_page(self):
        layout = self.panel("text", "改文字")
        layout.addWidget(line("点右侧图上的字，或在这一张里搜索。", "sub"))
        self.text_options = [
            r
            for r in self.book.texts["rows"]
            if r["text"].strip() and (self.book.free or self.frame["handle"] in r["frames"])
        ]
        self.canvas.set_mode("text", self.text_options)
        self.find_text = QLineEdit()
        self.find_text.setClearButtonEnabled(True)
        self.find_text.setAccessibleName("查找本页文字")
        self.find_text.setPlaceholderText("输入要找的文字")
        layout.addWidget(self.find_text)
        self.found = line("", "sub")
        layout.addWidget(self.found)
        self.text_hits = entries("匹配的文字，选择一处定位")
        self.text_hits.setMinimumHeight(88)
        self.text_hits.setMaximumHeight(202)
        layout.addWidget(self.text_hits, 1)
        self.edit_area, fields = group(True, "group", 7)
        self.old_label = line("", "form")
        fields.addWidget(self.old_label)
        fields.addWidget(line("改成", "form"))
        self.new_text = QLineEdit()
        self.new_text.setAccessibleName("修改后的文字")
        fields.addWidget(self.new_text)
        layout.addWidget(self.edit_area)
        layout.addStretch(1)
        self.text_preview = button("查看改动", self.review_text, "primary", "right")
        layout.addWidget(self.text_preview)
        self.find_text.textChanged.connect(self.find_matches)
        self.text_hits.currentItemChanged.connect(
            lambda item, _: self.choose_text(item.data(Qt.UserRole)) if item else None
        )
        self.new_text.textChanged.connect(self.text_ready)
        self.new_text.returnPressed.connect(self.text_preview.click)
        self.find_matches()
        self.find_text.setFocus()

    def find_matches(self):
        q = self.find_text.text().strip().casefold()
        self.text_row = None
        self.edit_area.hide()
        self.error.hide()
        self.text_preview.setEnabled(False)
        self.canvas.choice = None
        self.canvas.update()
        self.text_hits.clear()
        if q:
            rows = [r for r in self.text_options if q in r["text"].casefold()]
            rows.sort(key=lambda r: len(r["text"]))
            count = len(rows)
            hint = (
                f"找到 {count} 处，点一处查看位置"
                if count
                else "本页没找到。试试少输几个字，或换一张图。"
            )
            if count > 120:
                hint = f"共 {count} 处，显示前 120 处。可再输几个字。"
        else:
            rows = [
                r
                for r in self.text_options
                if r["layer"] in ("PUB_TITLE", "图名", "Room_text")
                and len(r["text"]) <= 20
                and ("图" in r["text"] or r["layer"] == "Room_text")
            ]
            rows = (rows or self.text_options)[:5]
            hint = "试试点选下面的文字" if rows else "这一张没有可单独修改的文字。"
        self.found.setText(hint)
        self.text_hits.setVisible(bool(rows))
        for r in rows[:120]:
            label = label_for_text(r, self.frame)
            item = QListWidgetItem(compact(r["text"], 11) + "   ·   " + label)
            item.setToolTip(r["text"] + "\n" + label)
            item.setData(Qt.UserRole, r)
            self.text_hits.addItem(item)

    def choose_text(self, r):
        self.error.hide()
        self.text_row = r
        self.canvas.locate(r)
        self.text_hits.blockSignals(True)
        match = next(
            (
                i
                for i in range(self.text_hits.count())
                if self.text_hits.item(i).data(Qt.UserRole)["handle"] == r["handle"]
            ),
            -1,
        )
        self.text_hits.setCurrentRow(match)
        self.text_hits.blockSignals(False)
        q = self.find_text.text().strip()
        self.old = q if q and q in r["text"] else r["text"]
        self.old_label.setText(label_for_text(r, self.frame) + "　" + compact(self.old, 28))
        self.old_label.setToolTip(r["text"])
        self.edit_area.show()
        self.new_text.setText(self.old)
        self.new_text.selectAll()
        self.new_text.setFocus()
        self.text_ready()
        self.sidebar.ensureWidgetVisible(self.text_preview)

    def text_ready(self):
        self.text_preview.setEnabled(
            bool(self.text_row and self.new_text.text().strip() and self.new_text.text() != self.old)
        )

    def review_text(self):
        r, old, new = self.text_row, self.old, self.new_text.text()
        try:
            plan, hint = self.book.text_plan(r, old, new)
        except Exception as exc:
            self.alert(exc)
            return
        q = self.find_text.text()

        def back():
            self.text_page()
            self.find_text.setText(q)
            self.choose_text(r)
            self.new_text.setText(new)

        layout = self.panel("review", "确认文字")
        self.canvas.locate(r)
        layout.addWidget(line(f"只改第 {self.index + 1} 张中框出的这段文字。", "sub"))
        note(layout, "修改前", r["text"], "muted")
        note(layout, "修改后", r["text"].replace(old, new))
        if r["text"].count(old) > 1:
            layout.addWidget(line(f"这段文字中有 {r['text'].count(old)} 个匹配，都会改掉。", "warn"))
        if hint:
            layout.addWidget(line(hint, "warn"))
        self.confirm(
            layout, back, "改字", lambda notify: self.book.save_text(plan, notify, self.output)
        )

    def confirm(self, layout, back, action, save):
        layout.addStretch(1)
        layout.addWidget(line("副本将存到「我的图纸」，保留原图。", "good"))
        layout.addWidget(
            button(
                "确认并保存副本",
                lambda: self.save_job(f"第{self.index + 1}张{action}", save),
                "primary",
                "ok",
            )
        )
        layout.addWidget(button("返回调整", back))

    def start_wall(self):
        self.start("正在查找带门窗的墙…", self.book.wall_catalog, lambda _: self.wall_page())

    def wall_page(self):
        layout = self.panel("wall", "移动墙体")
        data = self.book.walls
        walls = [r for r in data["runs"] if r["frame"] == self.frame["handle"]]
        self.wall = None
        if not data["mm"] or not walls:
            reason = (
                "这份图的毫米单位还未确认，请先核对单位。"
                if not data["mm"]
                else "这一张没有识别出可移动的直墙。"
            )
            layout.addWidget(line(reason, "sub"))
            handles = {r["frame"] for r in data["runs"]}
            i = next((i for i, r in enumerate(self.book.frames) if r["handle"] in handles), None)
            if i is not None and data["mm"]:
                layout.addWidget(
                    button(f"查看第 {i + 1} 张的墙", lambda: self.switch(i), "normal", "right")
                )
            layout.addStretch(1)
            return
        self.canvas.set_mode("wall", walls)
        layout.addWidget(line("点图中一段绿色的墙。滚轮放大后更容易选准。", "sub"))
        example = max(walls, key=lambda r: (r["doors"] + r["windows"], r["length"]))
        self.wall_demo = button("试选一段墙", lambda: self.choose_wall(example), "normal", "mouse")
        layout.addWidget(self.wall_demo)
        self.wall_fields, fields = group(True, "group", 10)
        self.wall_summary = line("", "form")
        fields.addWidget(self.wall_summary)
        fields.addWidget(line("往哪边移，移动多少毫米？", "sub"))
        row, bar = group()
        self.direction = Choice()
        self.direction.setAccessibleName("移动方向")
        self.distance = QDoubleSpinBox()
        self.distance.setAccessibleName("移动距离，单位毫米")
        self.distance.setRange(1, 99999)
        self.distance.setDecimals(0)
        self.distance.setSingleStep(10)
        self.distance.setValue(100)
        self.distance.setSuffix(" 毫米")
        bar.addWidget(self.direction, 2)
        bar.addWidget(self.distance, 3)
        fields.addWidget(row)
        fields.addWidget(line("绿色实线是原位置，橙色虚线是预计位置。", "sub"))
        self.direction.currentIndexChanged.connect(self.position_wall)
        self.distance.valueChanged.connect(self.position_wall)
        self.wall_fields.hide()
        layout.addWidget(self.wall_fields)
        layout.addStretch(1)
        layout.addWidget(line("仅支持识别出的带门窗直墙。保存前会检查相邻墙和门窗。", "sub"))
        self.wall_preview = button("查看会影响什么", self.preview_wall, "primary", "right")
        self.wall_preview.setEnabled(False)
        layout.addWidget(self.wall_preview)

    def choose_wall(self, r):
        self.wall = r
        self.error.hide()
        self.canvas.locate(r)
        self.wall_fields.show()
        self.wall_demo.hide()
        self.wall_preview.setEnabled(True)
        self.wall_summary.setText(
            f"已选{r['direction']}墙，长 {r['length'] / 1000:g} 米\n"
            + openings(r)
            + "　"
            + "、".join(dict.fromkeys(r["tags"]))
        )
        self.direction.clear()
        if r["direction"] == "水平":
            self.direction.addItem("向下", -1)
            self.direction.addItem("向上", 1)
        else:
            self.direction.addItem("向右", 1)
            self.direction.addItem("向左", -1)
        self.position_wall()

    def position_wall(self):
        self.canvas.distance = (self.direction.currentData() or 0) * self.distance.value()
        self.canvas.update()

    def preview_wall(self):
        r = self.wall
        spec = dict(frame=r["frame"], seed=r["wall"], amount=self.canvas.distance, details=True)
        title = f"{self.direction.currentText()}移 {self.distance.value():g} 毫米"
        self.start(
            "正在检查门窗、填充和尺寸…",
            lambda notify: self.book.move(spec, notify, parent=self.output),
            lambda report: self.review_wall(r, spec, title, report),
        )

    def review_wall(self, r, spec, title, report):
        def back():
            self.wall_page()
            self.choose_wall(r)
            self.direction.setCurrentIndex(self.direction.findData(1 if spec["amount"] > 0 else -1))
            self.distance.setValue(abs(spec["amount"]))

        layout = self.panel("review", "确认移墙")
        self.canvas.locate(r)
        self.canvas.distance = spec["amount"]
        layout.addWidget(line(f"第 {self.index + 1} 张　{title}", "number"))
        dims = report["dimensions"]
        changes = [
            f"{round(x['old'])} → {x['display']}" for x in dims if str(round(x["old"])) != x["display"]
        ]
        items = [
            f"{openings(r)}，{len(report['hatches'])} 处填充",
            f"{len(dims)} 道尺寸，其中 {len(changes)} 道数值改变",
        ]
        note(layout, "一起调整的内容", "\n".join(items))
        if changes:
            note(
                layout,
                "图上标注（毫米）",
                "\n".join(f"{s}   （{n} 处）" if n > 1 else s for s, n in Counter(changes).items()),
                "muted",
            )
        layout.addWidget(line("相邻墙端和相关轮廓也会调整。橙色虚线表示墙的新位置。", "sub"))
        if report["pending"]:
            layout.addWidget(line(pending_summary(report["pending"]), "warn"))
        self.confirm(
            layout,
            back,
            "墙" + title.replace(" ", ""),
            lambda notify: self.book.move(spec, notify, report["plan_id"], self.output),
        )

    def print_page(self):
        layout = self.panel("print", "打印图纸")
        layout.addWidget(line("勾选要打印的页。点图名可在右侧预览。", "sub"))
        if self.book.free:
            layout.addWidget(line("整幅图会缩放到 A3 纸面，不能用来按比例量尺寸。", "warn"))
        self.print_rows = entries("勾选要打印的图纸")
        self.print_rows.setMinimumHeight(140)
        for i, r in enumerate(self.book.frames):
            name = name_of(r, i)
            item = QListWidgetItem(name)
            item.setToolTip(name)
            item.setCheckState(Qt.Checked if i == self.index else Qt.Unchecked)
            self.print_rows.addItem(item)
        row, bar = group()
        bar.addWidget(button("全选", lambda: self.check_pages(Qt.Checked), "flat"))
        bar.addWidget(button("清空", lambda: self.check_pages(Qt.Unchecked), "flat"))
        bar.addStretch(1)
        layout.addWidget(row)
        layout.addWidget(self.print_rows, 1)
        self.print_rows.setCurrentRow(self.index)
        self.print_rows.scrollToItem(
            self.print_rows.currentItem(), QListWidget.ScrollHint.PositionAtCenter
        )
        self.print_rows.itemClicked.connect(lambda item: self.switch(self.print_rows.row(item)))
        self.print_rows.itemChanged.connect(self.count_print)
        layout.addWidget(line("先生成一个 PDF，打开后再选打印机。", "sub"))
        self.print_btn = button("", self.publish, "primary", "paper")
        layout.addWidget(self.print_btn)
        self.count_print()

    def check_pages(self, state):
        self.print_rows.blockSignals(True)
        for i in range(self.print_rows.count()):
            self.print_rows.item(i).setCheckState(state)
        self.print_rows.blockSignals(False)
        self.count_print()

    def count_print(self):
        self.indices = [
            i
            for i in range(self.print_rows.count())
            if self.print_rows.item(i).checkState() == Qt.Checked
        ]
        self.print_btn.setText(
            f"生成 PDF（共 {len(self.indices)} 页）" if self.indices else "请先勾选图纸"
        )
        self.print_btn.setEnabled(bool(self.indices))

    def publish(self):
        pages = self.indices.copy()
        action = f"第{pages[0] + 1}张" if len(pages) == 1 else f"打印共{len(pages)}页"
        self.save_job(
            action, lambda notify: self.book.publish(pages, notify, self.output), "正在生成打印文件…"
        )

    def save_job(self, action, save, message="正在保存并核对副本…"):
        source = self.book.src

        def worker(notify):
            path = save(notify)
            try:
                return path, deliver(path, self.library, source, action)
            except OSError:
                return path, path

        self.start(message, worker, self.saved)

    def saved(self, paths):
        self.audit_path, path = paths
        self.result = path
        pdf = path.suffix.lower() == ".pdf"
        layout = self.panel("saved", "打印文件已生成" if pdf else "已保存副本")
        if path != self.audit_path:
            note(layout, "我的图纸", path.name)
        else:
            layout.addWidget(
                line("无法复制到「我的图纸」，已保存在核对记录中。请点下方按钮查看。", "warn")
            )
            note(layout, "保存的文件", path.name)
        if pdf:
            layout.addWidget(line(f"共 {len(self.indices)} 页。打开 PDF 后按 Ctrl + P 选择打印机。"))
            layout.addWidget(button("打开 PDF", lambda: self.open_path(path), "primary", "print"))
        else:
            self.files.append((path, path.stem))
            self.add_source(path, path.stem)
            layout.addWidget(
                line("原图没变。右侧仍显示原图，打开副本就能看修改结果，也可以接着修改或打印。")
            )
            layout.addWidget(
                button(
                    "打开修改后的图",
                    lambda: self.open_source(path, self.frame["handle"]),
                    "primary",
                    "open",
                )
            )
        layout.addWidget(
            button("打开所在文件夹", lambda: self.open_path(path.parent), "normal", "open")
        )
        layout.addStretch(1)
        self.status("已生成打印文件" if pdf else "副本已保存 · 右侧为原图")
