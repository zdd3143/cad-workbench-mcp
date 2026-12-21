"""Local drawing data for the guided workbench. Run CAD and PDF work on one worker."""

from __future__ import annotations

import json
import math
import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .workspace import OUT, WORK, digest, file_check, fresh


def sources():
    return []


def load(p):
    return json.loads(p.read_text("utf8"))


def deliver(path, folder, source, action):
    """Expose a short, readable name while keeping the original and audit together."""
    folder.mkdir(exist_ok=True, parents=True)
    name = source.stem
    if source.parent == folder:
        name = name.split(" · ")[0]
    stamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    stem = f"{name[:36]} · {action} · {stamp}"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp) / "copy.tmp"
        shutil.copyfile(path, staged)
        if digest(path) != digest(staged):
            raise OSError("复制结果与核对记录不一致")
        for number in range(1, 1001):
            label = stem if number == 1 else f"{stem} ({number})"
            out = folder / (label + path.suffix)
            if out.exists():
                continue
            try:
                staged.rename(out)
            except FileExistsError:
                continue
            return out
    raise OSError("同名文件过多")


def name_of(row, index):
    title = " ".join(row.get("title", "").split())
    if not title:
        title = "图纸"
    return f"第 {index + 1} 张　{title}"


def label_for_text(r, frame):
    name = {
        "PUB_TITLE": "右下角图签",
        "WINDOW_TEXT": "门窗编号",
        "DOOR_FIRE_TEXT": "门编号",
        "Room_text": "房间名",
        "图名": "图名",
        "PUB_TEXT": "图中文字",
    }.get(r["layer"], "图中文字")
    if not frame:
        return name
    x, y, X, Y = frame["box"]
    u = (r["x"] - x) / (X - x)
    v = (r["y"] - y) / (Y - y)
    if r["layer"] == "PUB_TITLE":
        return "右下角图签" if u > 0.65 and v < 0.35 else "图签"
    return (
        name
        + " · "
        + ("左" if u < 0.35 else "右" if u > 0.65 else "中")
        + ("上" if v > 0.65 else "下" if v < 0.35 else "部")
    )


class Drawing:
    def __init__(self, src, notify):
        self.src = file_check(Path(src))
        self.sha = digest(self.src)
        self.saved = None
        self.model = None
        self.free = False
        self.texts = None
        self.walls = None
        self.page_id = -1
        self.sheet = None
        self.display = None
        self.first = 0
        self.directory = None
        self.prepare_new(notify)

    def check(self):
        if digest(self.src) != self.sha:
            raise ValueError("这份图纸已经在别处改过。请重新打开图纸再操作。")

    def prepare_new(self, notify):
        import ezdxf
        from ezdxf import bbox

        from .sheets import Sheet, dxf_for, find_sheets, get_handles

        notify("正在读取新图纸，第一次打开大图会花一些时间…")
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            doc = ezdxf.readfile(dxf_for(self.src, Path(tmp)))
        self.check()
        if any(
            e.dxftype() == "INSERT" and e.dxf.name.lower().startswith("yct-") for e in doc.modelspace()
        ):
            sheets = find_sheets(doc)
        else:
            bounds = bbox.extents(doc.modelspace(), fast=True)
            if not bounds.has_data:
                raise ValueError("图中还没有可显示的内容。请检查模型空间。")
            x, y = bounds.extmin.x, bounds.extmin.y
            X, Y = bounds.extmax.x, bounds.extmax.y
            w, h = (420, 297) if X - x >= Y - y else (297, 420)
            k = max((X - x) / (w - 20), (Y - y) / (h - 20), 0.0001)
            require_finite = (x, y, X, Y, k)
            if not all(math.isfinite(z) for z in require_finite):
                raise ValueError("图纸的可见范围异常。")
            midx, midy = (x + X) / 2, (y + Y) / 2
            frame = (midx - w * k / 2, midy - h * k / 2, midx + w * k / 2, midy + h * k / 2)
            sheets = [Sheet("_model", w, h, k, frame, "整张图纸（适合 A3 纸面）")]
            self.free = True
        notify("正在整理每张图上的内容…")
        self.frames = [asdict(s) for s in sheets]
        self.sheets = sheets
        self.groups = get_handles(doc.modelspace(), sheets)
        self.model = doc
        self.directory = tempfile.TemporaryDirectory(dir=WORK)

    def pdf(self, i, notify):
        import pymupdf as pdf

        from .sheets import check_page, plot_frame

        r = self.frames[i]
        p = Path(self.directory.name) / f"sheet-{i}.pdf"
        if not p.is_file():
            notify(f"正在绘制第 {i + 1} 张图…")
            data, _, _ = plot_frame(self.model, self.sheets[i], self.groups[i])
            with pdf.open(stream=data, filetype="pdf") as doc:
                check_page(doc[0], self.sheets[i])
            p.write_bytes(data)
            r["preview_sha256"] = digest(p)
        if digest(p) != r["preview_sha256"]:
            raise RuntimeError("临时预览已变化，请重新打开图纸。")
        return p

    def image(self, i, notify, clip=None, scale=None):
        import pymupdf as pdf
        from PySide6.QtGui import QImage

        if self.page_id != i:
            self.check()
            path = self.pdf(i, notify)
            with pdf.open(path) as document:
                display = document[0].get_displaylist()
            self.display = display
            self.page_id = i
        page = self.display.rect
        scale = scale or 2320 / max(page.width, page.height)
        rect = pdf.Rect(clip) if clip else page
        scale = min(scale, 48.0, 3600 / max(rect.width, rect.height, 1))
        pix = self.display.get_pixmap(
            matrix=pdf.Matrix(scale, scale), clip=rect, colorspace=pdf.csGRAY, alpha=False
        )
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_Grayscale8).copy()
        return (
            img,
            (pix.x / scale, pix.y / scale, pix.width / scale, pix.height / scale),
            (page.width, page.height),
        )

    def text_catalog(self, notify):
        from .edit_catalog import catalog

        self.check()
        if self.texts is None:
            self.texts = catalog(self.src, progress=notify)
        if self.texts["sha256"] != self.sha:
            raise ValueError("文件已变化，请重新打开图纸。")
        return self.texts

    def wall_catalog(self, notify):
        from .wall_job import inventory

        self.check()
        if self.walls is None:
            self.walls = inventory(self.src, parent=None, progress=notify)
        if self.walls["sha256"] != self.sha:
            raise ValueError("文件已变化，请重新打开图纸。")
        return self.walls

    def text_plan(self, row, old, new):
        from .edit_catalog import plan_rows
        from .text_fit import risks, width_for

        plan = plan_rows(self.texts, [row], old, new)
        warning = risks(self.texts["rows"], plan["changes"])
        hint = ""
        if warning:
            plan = plan_rows(self.texts, [row], old, new, fit_width=True)
            width = width_for(row, plan["changes"][0])
            hint = f"为避免压住相邻文字，将把字宽缩到原来的 {width / row['width']:.0%}。请在出图时检查排版。"
        return plan, hint

    def save_text(self, plan, notify, parent=OUT):
        from .dwg_edit import edit

        return edit(self.src, plan["changes"], plan["sha256"], parent=parent, progress=notify)

    def move(self, spec, notify, plan_id=None, parent=OUT):
        from .wall_job import execute

        p = execute(
            self.src,
            **spec,
            apply=bool(plan_id),
            parent=parent,
            progress=notify,
            expected_sha=self.sha,
            expected_plan=plan_id,
        )
        if plan_id:
            return p.parent / load(p.with_name("verification.json"))["output"]
        return load(p.with_name("preview.json"))

    def publish(self, indices, notify, parent=OUT):
        import pymupdf as pdf

        self.check()
        if not indices:
            raise ValueError("请先勾选要打印的图纸。")
        if not self.free and self.model.units not in (0, 4):
            raise ValueError("请先确认图纸使用毫米单位，再按原比例出图。")
        with pdf.open() as result:
            toc = []
            for j, i in enumerate(indices, 1):
                notify(f"正在整理第 {j} 张，共 {len(indices)} 张…")
                with pdf.open(self.pdf(i, notify)) as part:
                    result.insert_pdf(part)
                toc.append([1, name_of(self.frames[i], i), j])
            result.set_toc(toc)
            self.check()
            job = fresh("print", parent)
            dest = job / "打印用图纸.pdf"
            tmp = job / "building.pdf"
            result.save(tmp, garbage=3, deflate=True)
        with pdf.open(tmp) as doc:
            if len(doc) != len(indices):
                raise RuntimeError("合并后的页数不对，请重试。")
        self.check()
        tmp.rename(dest)
        return dest
