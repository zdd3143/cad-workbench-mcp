"""Text catalog for local DWG/DXF. Fuzzy search never authorizes a replacement."""

from __future__ import annotations

import tempfile
from pathlib import Path

from rapidfuzz import fuzz, process

from .cad_records import TEXTS, entity, read, records
from .sheets import dxf_for
from .workspace import WORK, digest, file_check


def text_row(e):
    d = e.dxf
    typ = e.dxftype()
    raw = d.text
    value = e.plain_text() if typ == "MTEXT" else raw
    return dict(
        handle=d.handle,
        kind=typ,
        layer=d.layer,
        tag=d.tag if typ == "ATTRIB" else "",
        owner=d.get("owner", ""),
        text=value,
        raw=raw,
        x=d.insert.x,
        y=d.insert.y,
        style=d.style,
        height=d.char_height if typ == "MTEXT" else d.height,
        width=d.width if typ != "MTEXT" else 1.0,
        rotation=d.rotation if typ != "MTEXT" else e.get_rotation(),
        align=d.halign if typ == "TEXT" else 0,
    )


def frames_for_insert(e):
    name = e.dxf.name.lower()
    if not name.startswith("yct-"):
        return None
    try:
        w, h = map(float, name.split("-")[3:5])
        if w <= 0 or h <= 0 or e.dxf.xscale != 1 or e.dxf.yscale != 1:
            return None
        from ezdxf.math import Vec3

        points = [
            Vec3(x, y, 0).rotate_deg(e.dxf.rotation) + e.dxf.insert
            for x, y in ((0, 0), (0, h), (w, 0), (w, h))
        ]
        return (
            min(p.x for p in points),
            min(p.y for p in points),
            max(p.x for p in points),
            max(p.y for p in points),
        )
    except (ValueError, IndexError):
        return None


def build(data):
    rows = []
    frame_boxes = {}
    for h, t, i, j in records(data, "ENTITIES"):
        if t not in TEXTS and t != "INSERT":
            continue
        obj = entity(data[i:j])
        if obj.dxf.paperspace:
            continue
        if t == "INSERT":
            box = frames_for_insert(obj)
            if box:
                frame_boxes[h] = box
        else:
            rows.append(text_row(obj))
    for row in rows:
        x, y = row["x"], row["y"]
        row["frames"] = [
            h for h, (left, b, r, t) in frame_boxes.items() if left <= x <= r and b <= y <= t
        ]
    return rows


def catalog(src, progress=lambda msg: None, refresh=False):
    src = file_check(Path(src))
    sha = digest(src)
    progress("正在读取模型中的单行文字、多行文字和块属性…")
    with tempfile.TemporaryDirectory(dir=WORK) as td:
        dx = dxf_for(src, Path(td))
        rows = build(read(dx))
    if digest(src) != sha:
        raise RuntimeError("建索引期间原图发生变化")
    data = dict(source=src.name, sha256=sha, rows=rows)
    return data


def search(rows, query, *, mode="contains", layer="", kind="", frame="", tag="", limit=100):
    candidates = [
        r
        for r in rows
        if (not layer or layer.casefold() == r["layer"].casefold())
        and (not kind or r["kind"] == kind)
        and (not frame or frame.upper() in r["frames"])
        and (not tag or tag.casefold() == r["tag"].casefold())
    ]
    if mode == "fuzzy":
        if not query.strip():
            raise ValueError("请输入要近似查找的文字")
        return [
            dict(candidates[i], score=round(score, 1))
            for _, score, i in process.extract(
                query, [r["text"] for r in candidates], scorer=fuzz.ratio, limit=limit, score_cutoff=55
            )
        ]
    if mode == "handle":
        return [r for r in candidates if r["handle"] == query.strip().upper()]
    if mode == "exact":
        return [r for r in candidates if r["text"] == query]
    return [r for r in candidates if query in r["text"]]


def replacement(row, old, new, whole=False):
    current = row["text"]
    if whole:
        old = current
    if not old or old not in current or not new.strip() or new == old:
        raise ValueError(f"{row['handle']} 没有匹配原文或新文字无变化")
    raw = row["raw"]
    if row["kind"] == "MTEXT" and raw != current:
        # Require a single, intact run. Do not substitute inside formatting codes.
        if raw.count(old) != 1 or current.count(old) != 1:
            raise ValueError(f"{row['handle']} 原文跨格式或不唯一，请选更精确的文字")
        from ezdxf.tools.text import plain_mtext

        changed = raw.replace(old, new)
        if plain_mtext(changed) != current.replace(old, new):
            raise ValueError(f"{row['handle']} 会改变 MTEXT 格式，已拒绝")
    else:
        changed = raw.replace(old, new)
    return dict(
        action="text", handle=row["handle"], kind=row["kind"], layer=row["layer"], old=raw, new=changed
    )


def plan_rows(data, rows, old, new, whole=False, fit_width=False):
    if not rows:
        raise ValueError("没有选中匹配对象")
    ops = [replacement(r, old, new, whole) for r in rows]
    if fit_width:
        from .text_fit import width_for

        for op, r in zip(ops, rows):
            op["fit_width"] = True
            width_for(r, op)
    return dict(source=data["source"], sha256=data["sha256"], changes=ops)
