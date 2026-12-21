"""Plot validated Yichutu model-space frames in physical millimetres."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .workspace import DWG_VERSIONS, convert

PT = 72 / 25.4


@dataclass
class Sheet:
    handle: str
    width: float
    height: float
    scale: float
    box: tuple[float, float, float, float]
    title: str = ""

    def label(self, i):
        return f"{i:03d}  {self.title or '图框'}  [{self.handle}]  {self.width:g}×{self.height:g}  1∶{self.scale:g}"


def dxf_for(src, temp):
    if src.suffix.lower() == ".dxf":
        return src
    with src.open("rb") as f:
        version = f.read(6).decode("ascii")
    year = next((year for year, tag in DWG_VERSIONS.items() if tag == version), "2018")
    return convert(src, "dxf", max(year, "2010"), temp)


def find_sheets(doc):
    frames = []
    titles = []
    for e in doc.modelspace():
        if e.dxftype() == "TEXT" and "图" in e.dxf.text and 2 < len(e.dxf.text) <= 36:
            t = e.dxf.text.strip().replace("%%U", "").replace("%%u", "")
            if re.search(
                r"(平面图|剖面图|立面图|布置图|详图|[施配]工图|目录|说明|配筋图|大样图|示意图|系统图|图$)",
                t,
            ):
                titles.append((e.dxf.height, t, e.dxf.insert.x, e.dxf.insert.y))
        if e.dxftype() != "INSERT" or not e.dxf.name.lower().startswith("yct-"):
            continue
        parts = e.dxf.name.split("-")
        w, h, dx, dy, k = map(float, parts[1:6])
        polys = [q for q in e.block() if q.dxftype() == "LWPOLYLINE" and q.closed and len(q) == 4]
        if (
            len(polys) != 1
            or min(w, h, k) <= 0
            or max(w, h) > 5000
            or abs(w * k - dx) > 0.01
            or abs(h * k - dy) > 0.01
        ):
            raise ValueError(f"{e.dxf.handle} 纸张尺寸、比例或图框异常")
        pts = list(e.matrix44().transform_vertices(polys[0].vertices_in_wcs()))
        x, y = min(p.x for p in pts), min(p.y for p in pts)
        if math.isclose(e.dxf.rotation % 180, 90, abs_tol=1e-6):
            w, h, dx, dy = h, w, dy, dx
        expected = {(0, 0), (0, round(dy, 2)), (round(dx, 2), 0), (round(dx, 2), round(dy, 2))}
        if {(round(p.x - x, 2), round(p.y - y, 2)) for p in pts} != expected:
            raise ValueError(f"{e.dxf.handle} 实际图框与块名标记不符，停止出图")
        frames.append(Sheet(e.dxf.handle, w, h, k, (x, y, x + dx, y + dy)))
    if not frames:
        raise ValueError("未发现可核验的 yct 图框。可用窗口预览查看其他图纸。")
    for f in frames:
        x, y, X, Y = f.box
        names = [s for h, s, u, v in sorted(titles, reverse=True) if x < u < X and y < v < Y]
        f.title = "、".join(list(dict.fromkeys(names))[:2])[:55]
    return frames


def get_handles(model, frames):
    from ezdxf import bbox
    from ezdxf.math import BoundingBox2d

    rects = [BoundingBox2d([f.box[:2], f.box[2:]]) for f in frames]
    grouped = [set() for _ in rects]
    for e in model:
        if e.dxftype() in ("XLINE", "RAY", "OLE2FRAME"):
            continue
        if e.dxftype() == "INSERT" and e.dxf.name.lower().startswith("yct-"):
            continue
        ext = bbox.extents([e], fast=True)
        if not ext.has_data:
            continue
        for rect, group in zip(rects, grouped):
            if rect.has_overlap(ext):
                group.add(e.dxf.handle)
    return grouped


def plot_frame(doc, frame, handles):
    import pymupdf
    from ezdxf.addons.drawing import Frontend, RenderContext, layout
    from ezdxf.addons.drawing.config import (
        BackgroundPolicy,
        ColorPolicy,
        Configuration,
        HatchPolicy,
        ImagePolicy,
        LinePolicy,
        TextPolicy,
    )
    from ezdxf.math import Matrix44, Vec2

    from .model_preview import BatchPDF, BatchRenderer

    x, y, X, Y = frame.box
    rec = BatchPDF()
    cfg = Configuration(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.BLACK,
        text_policy=TextPolicy.FILLING,
        line_policy=LinePolicy.ACCURATE,
        hatch_policy=HatchPolicy.NORMAL,
        image_policy=ImagePolicy.IGNORE,
        lineweight_scaling=1,
    )
    ctx = RenderContext(doc, export_mode=True)
    Frontend(ctx, rec, config=cfg).draw_layout(
        doc.modelspace(), filter_func=lambda e: e.dxf.handle in handles
    )
    pl = rec.player()
    pl.crop_rect(Vec2(x, y), Vec2(X, Y), frame.scale * 0.015)
    if not pl.records:
        raise ValueError(f"{frame.handle} 出图区域为空")
    # Transform model units directly to points. Keep fractional MediaBox sizes.
    ratio = PT / frame.scale
    pl.transform(Matrix44.chain(Matrix44.translate(-x, -Y, 0), Matrix44.scale(ratio, -ratio, 1)))
    w, h = frame.width * PT, frame.height * PT
    sink = BatchRenderer(
        layout.Page(frame.width, frame.height),
        layout.Settings(output_layers=False, output_coordinate_space=round(max(w, h))),
    )
    sink.page.set_mediabox(pymupdf.Rect(0, 0, w, h))
    sink.content_shape = sink.page.new_shape()
    try:
        pl.replay(sink)
        embedded = []
        return sink.doc.tobytes(garbage=3, deflate=True), len(pl.records), embedded
    finally:
        sink.doc.close()


def check_page(page, frame):
    import pymupdf

    if max(abs(page.rect.width / PT - frame.width), abs(page.rect.height / PT - frame.height)) > 0.01:
        raise RuntimeError(frame.handle + " 纸张误差超出 0.01 mm")
    pix = page.get_pixmap(matrix=pymupdf.Matrix(0.30, 0.30), colorspace=pymupdf.csGRAY)
    if not page.get_contents() or min(pix.samples) > 242:
        raise RuntimeError(frame.handle + " 页面无可见内容")
