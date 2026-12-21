"""Edit selected ezdxf entities, splicing only the intended tags into the source stream."""

from __future__ import annotations

import math
import re
from collections import defaultdict

from ezdxf.lldxf.tagwriter import TagCollector
from ezdxf.tools.text import split_mtext_string

from .cad_records import TEXTS, entity, fields, read, records


def encode(items):
    return b"\n".join(f"{k:3d}\n".encode() + v for k, v in items)


def set_one(items, code, value, *, insert=False):
    ids = [i for i, (k, _) in enumerate(items) if k == code]
    if not ids and insert:
        j = next(i for i, (k, _) in enumerate(items) if k == 8) + 1
        # ODA emits AcDbEntity properties as layer, linetype, color, lineweight.
        while j < len(items) and (items[j][0] == 6 or (code == 370 and items[j][0] == 62)):
            j += 1
        items.insert(j, (code, value))
    elif len(ids) == 1:
        items[ids[0]] = (code, value)
    else:
        raise ValueError(f"记录字段 {code} 不唯一或不存在")


def text_edit(obj, tags, op):
    t = obj.dxftype()
    d = obj.dxf
    if t not in TEXTS or d.text != op["old"]:
        raise ValueError(f"{d.handle} 文字类型或原文不匹配，已停止")
    if t == "ATTRIB" and obj.has_embedded_mtext_entity:
        raise ValueError("复合块属性须在原宿主编辑")
    s = op["new"]
    if not isinstance(s, str) or not s.strip() or d.text == s or any(c in s for c in "\r\n\0"):
        raise ValueError("请输入有变化的文字，禁止直接嵌入换行或空字符")
    if "%<" in d.text or "%<" in s or any(k in (360, 101) for k, _ in tags):
        raise ValueError(f"{d.handle} 为字段或复合对象，未修改")
    if t == "MTEXT":

        def formatting(text):
            return re.findall(r"\\(?:[fFCHWQTcApSq][^;]*;|.)|[{}]", text)

        if formatting(s) != formatting(d.text):
            raise ValueError("多行文字样式代码会改变，已停止。请仅替换可见文字")
        obj.text = s
        chunks = split_mtext_string(obj.text, 250)
        ids = [i for i, (k, _) in enumerate(tags) if k in (1, 3)]
        if not ids or ids != list(range(ids[0], ids[-1] + 1)):
            raise ValueError("不支持此多行文字数据结构")
        tags[ids[0] : ids[-1] + 1] = [
            (3 if i < len(chunks) - 1 else 1, val.encode()) for i, val in enumerate(chunks)
        ]
    else:
        if len(s.encode()) > 255 or any(ord(c) < 32 for c in s):
            raise ValueError("单行文字最大 255 个 UTF-8 字节，请勿包含控制字符")
        d.text = s
        if d.text != s:
            raise ValueError("文字会被截断或改写")
        set_one(tags, 1, s.encode("utf8"))
    return op["old"], s


def geom_edit(obj, tags, op):
    t = obj.dxftype()
    d = obj.dxf
    if op.get("type") != t or any(k in (102, 1001, 360, 210, 220, 230) for k, _ in tags):
        raise ValueError(f"{d.handle} 类型不符，或存在关联数据、专业扩展数据或特殊坐标系")
    if op["action"] == "move":
        mapping = {
            "LINE": {10, 20, 11, 21},
            "LWPOLYLINE": {10, 20},
            "CIRCLE": {10, 20},
            "ARC": {10, 20},
            "POINT": {10, 20},
            "TEXT": {10, 20, 11, 21},
            "MTEXT": {10, 20},
        }
        if t not in mapping:
            raise ValueError("当前对象类型不支持独立平移")
        dx, dy = float(op["dx"]), float(op["dy"])
        if not all(map(math.isfinite, (dx, dy))) or not (dx or dy):
            raise ValueError("偏移量须为非零有限向量")
        obj.translate(dx, dy, 0)
        codes = mapping[t]
    elif op["action"] == "endpoint" and t == "LINE":
        name = op.get("end", "end")
        if name not in ("start", "end"):
            raise ValueError("端点应为 start 或 end")
        pt = getattr(d, name)
        x, y = map(float, op["xy"])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("端点不是有效坐标")
        setattr(d, name, (x, y, pt.z))
        if d.start.distance(d.end) < 1e-7:
            raise ValueError("修改会生成零长度直线")
        codes = {10, 20} if name == "start" else {11, 21}
    elif op["action"] == "radius" and t == "CIRCLE":
        r = float(op["radius"])
        if not math.isfinite(r) or r <= 0:
            raise ValueError("圆半径须大于零")
        d.radius = r
        codes = {40}
    else:
        raise ValueError("几何操作与实体不匹配")
    vals = defaultdict(list)
    for code, value in TagCollector.dxftags(obj):
        if code in codes:
            vals[code].append(float(value))
    old = []
    new = []
    pos = defaultdict(int)
    for i, (k, v) in enumerate(tags):
        if k not in codes:
            continue
        if pos[k] >= len(vals[k]):
            raise ValueError("坐标数量不符")
        n = vals[k][pos[k]]
        pos[k] += 1
        old.append(float(v))
        new.append(n)
        if not math.isfinite(n):
            raise ValueError("计算结果超出范围")
        if n != float(v):
            tags[i] = (k, format(n, ".17g").encode())
    if new == old or any(pos[k] != len(vals[k]) for k in codes if pos[k]):
        raise ValueError("几何未变化或顶点数量不符")
    return old, new


def props_edit(obj, tags, op, layers):
    d = obj.dxf
    values = op.get("set", {})
    if not values or set(values) - {"layer", "color", "lineweight"}:
        raise ValueError("仅支持 layer、color 和 lineweight")
    old = {}
    for name, v in values.items():
        old[name] = getattr(d, name)
        if name == "layer":
            if v not in layers or layers[v]:
                raise ValueError("目标图层不存在或已锁定")
            code = 8
        elif name == "color":
            if type(v) is not int or not 1 <= v <= 256 or any(k == 420 for k, _ in tags):
                raise ValueError("仅支持普通索引色 1 到 256，真彩色对象请单独处理")
            code = 62
        else:
            if type(v) is not int:
                raise ValueError("线宽使用百分之一毫米的整数值")
            code = 370
        setattr(d, name, v)
        if getattr(d, name) != v:
            raise ValueError("不支持的 CAD 属性值")
        if v in (-1, 256) and code in (62, 370):
            tags[:] = [(k, val) for k, val in tags if k != code]
        else:
            value = f"{v:6d}".encode() if code in (62, 370) else v.encode()
            set_one(tags, code, value, insert=True)
    if old == values:
        raise ValueError("属性没有变化")
    return old, values


def make_patch(plan, src, dst):
    from .dwg_edit import new_objects

    if not isinstance(plan, list) or not plan:
        raise ValueError("需要至少一个改图操作")
    data = read(src)
    layers = {}
    for _, t, i, j in records(data, "TABLES"):
        if t == "LAYER":
            a = dict(fields(data[i:j]))
            layers[a[2].decode()] = bool(int(a[70]) & 4)
    wanted = {}
    additions = []
    edits = []
    report = []
    for op in plan:
        if op["action"] in ("line", "circle"):
            additions.append(op)
            continue
        h = op["handle"].strip().upper()
        if not re.fullmatch("[0-9A-F]{1,16}", h) or h in wanted:
            raise ValueError("请提供不重复的有效句柄")
        op["handle"] = h
        wanted[h] = op
    warnings = {}
    if any(op["action"] == "text" for op in wanted.values()):
        from .edit_catalog import build
        from .text_fit import risks

        warnings = risks(build(data), wanted.values())
    for h, t, i, j in records(data, "ENTITIES"):
        if h not in wanted:
            continue
        op = wanted.pop(h)
        record = data[i:j]
        obj = entity(record)
        d = obj.dxf
        if d.paperspace or layers.get(d.layer, True):
            raise ValueError(f"{h} 位于布局或锁定图层")
        if op.get("layer", d.layer) != d.layer or op.get("kind", t) != t:
            raise ValueError(f"{h} 图层或类型不符")
        tags = fields(record)
        action = op["action"]
        original_layer = d.layer
        if action == "text":
            old, new = text_edit(obj, tags, op)
            if op.get("fit_width"):
                from .edit_catalog import text_row
                from .text_fit import width_for

                width = width_for(text_row(obj), op)
                if width != d.width:
                    old = dict(text=old, width=d.width)
                    new = dict(text=new, width=width)
                    d.width = width
                    if not any(k == 41 for k, v in tags):
                        pos = next(i for i, (k, v) in enumerate(tags) if k == 1) + 1
                        tags.insert(pos, (41, str(width).encode()))
                    else:
                        set_one(tags, 41, str(width).encode())
        elif action in ("move", "endpoint", "radius"):
            old, new = geom_edit(obj, tags, op)
        elif action == "properties":
            old, new = props_edit(obj, tags, op, layers)
        else:
            raise ValueError("未知操作 " + action)
        edits.append((i, j, t.encode() + b"\n" + encode(tags)))
        report.append(dict(handle=h, kind=t, layer=original_layer, action=action, old=old, new=new))
        if h in warnings:
            report[-1]["warning"] = warnings[h]
    if wanted:
        raise ValueError(f"以下句柄不属于模型空间 {list(wanted)[:8]}")
    if additions:
        # Allocate handles with the same minimal-change writer as the original workbench.
        from .cad_records import extents

        start, end = extents(data, "ENTITIES")
        edits.extend(new_objects(data, additions, start, end))
        for op in additions:
            report.append(
                dict(
                    handle=op["created_handle"],
                    kind=op["action"].upper(),
                    layer=op["layer"],
                    action=op["action"],
                    old=None,
                    new=op,
                )
            )
    with dst.open("xb") as out:
        cursor = 0
        for start, stop, value in sorted(edits):
            if start < cursor:
                raise ValueError("改图记录相互覆盖")
            out.write(memoryview(data)[cursor:start])
            out.write(value)
            cursor = stop
        out.write(memoryview(data)[cursor:])
    return report
