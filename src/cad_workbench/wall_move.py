"""Compute and validate the edit set for one detected straight wall in model space."""

from __future__ import annotations

import math
from collections import Counter

import kiwisolver as kiwi
from shapely import Polygon

from .cad_patch import encode
from .cad_records import entity, fields, records
from .wall_links import TOL, Item, inside, near, opening_kind, point


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def offset(tags, code, amount, index=None):
    pos = [i for i, (k, v) in enumerate(tags) if k == code]
    if index is not None:
        require(index < len(pos), "坐标索引缺失")
        pos = [pos[index]]
    require(pos, "找不到字段 " + str(code))
    for i in pos:
        tags[i] = (code, format(float(tags[i][1]) + amount, ".17g").encode())


def replace(tags, code, value):
    pos = [i for i, (k, v) in enumerate(tags) if k == code]
    require(len(pos) == 1, "预期唯一的字段 " + str(code))
    tags[pos[0]] = (code, value)


def vertices(tags):
    return list(
        zip([float(v) for k, v in tags if k == 10], [float(v) for k, v in tags if k == 20], strict=True)
    )


def poly_paths(obj):
    shapes = []
    for loop in obj.paths:
        edges = getattr(loop, "edges", [])
        require(
            edges and all(e.__class__.__name__ == "LineEdge" for e in edges),
            "仅处理直线边界的关联填充 " + obj.dxf.handle,
        )
        require(
            all(e.end.distance(f.start) < 0.01 for e, f in zip(edges, edges[1:] + edges[:1])),
            "填充轮廓不闭合",
        )
        poly = Polygon([tuple(edge.start) for edge in edges])
        require(poly.is_valid and poly.area > 1, "填充轮廓无效")
        require(len(loop.source_boundary_objects) == 1, "每个填充环需有一条明确的多段线边界")
        shapes.append((loop.source_boundary_objects[0], poly))
    return shapes


def check_fill(model, e):
    obj = entity(model.data[e.i : e.j])
    require(obj.dxf.associative == 1, "填充为非关联对象 " + e.h)
    result = poly_paths(obj)
    for h, shape in result:
        bound = model.items.get(h)
        require(bound and bound.t == "LWPOLYLINE", "填充关联边界缺失 " + e.h)
        tags = model.tags(bound)
        require(
            int(dict(tags)[70]) & 1 and not any(k == 42 and float(v) for k, v in tags),
            "需要无弧段的闭合边界 " + h,
        )
        require((330, e.h.encode()) in tags, "边界缺少到填充的反向引用 " + h)
        require(Polygon(vertices(tags)).hausdorff_distance(shape) < 0.01, "填充与边界不吻合 " + h)
    return result


class Move:
    def __init__(self, model, frame, seed, amount, details=False):
        self.m = model
        self.run = model.select(frame, seed)
        self.a = self.run["axis"]
        self.n = 1 - self.a
        self.code = 10 + 10 * self.n
        self.lo, self.hi = self.run["low"], self.run["high"]
        self.start, self.end = self.run["start"], self.run["end"]
        self.amount = float(amount)
        self.detail = details
        self.edits = {}
        self.dims = []
        self.hatches = []
        self.openings = []
        self.pending = []
        self.solver = kiwi.Solver()
        self.delta = kiwi.Variable("墙体法向位移")
        self.limits = []
        require(math.isfinite(self.amount) and abs(self.amount) >= 0.01, "请输入有效的非零毫米偏移")
        self.solver.addConstraint(self.delta == self.amount)
        bounds = model.frames[frame]
        self.solver.addConstraint(self.delta >= bounds[self.n] - self.lo)
        self.solver.addConstraint(self.delta <= bounds[self.n + 2] - self.hi)
        # Derive the finish offsets from the returns at the actual jambs.
        self.flo, self.fhi = self.lo, self.hi
        ends = [model.items[h].p[self.a] for h in self.run["jambs"]]
        for e in model.items.values():
            if e.t != "LINE" or e.layer != "SURFACE" or not near(e.p[self.a], e.q[self.a]):
                continue
            if not any(near(e.p[self.a], x) for x in ends):
                continue
            u, v = sorted([e.p[self.n], e.q[self.n]])
            if near(u, self.hi) and 0 < v - self.hi < 300:
                self.fhi = max(self.fhi, v)
            if near(v, self.lo) and 0 < self.lo - u < 300:
                self.flo = min(self.flo, u)

    def inside(self, p, finish=False):
        tol = max(self.lo - self.flo, self.fhi - self.hi) + 2 if finish else TOL
        return inside(p[self.a], self.start, self.end, tol) and inside(
            p[self.n], self.flo if finish else self.lo, self.fhi if finish else self.hi
        )

    def add(self, e, tags, role, host="", **info):
        if e.h in self.edits:
            require(tags == self.edits[e.h][1], "同一对象出现两种相互冲突的位移 " + e.h)
            return
        require(e.layer not in self.m.locked, "图层已锁定 " + e.layer)
        d = dict(tags)
        require(
            not (
                360 in d
                or 101 in d
                or any(
                    abs(float(d.get(i, val)) - val) > 1e-8 for i, val in [(210, 0), (220, 0), (230, 1)]
                )
            ),
            "不支持复合对象或特殊坐标系 " + e.h,
        )
        self.edits[e.h] = (
            e,
            tags,
            dict(handle=e.h, kind=e.t, layer=e.layer, action="wall", role=role, host=host, **info),
        )

    def constrain_span(self, h, p, q, dp, dq):
        # Signed projected length must keep its orientation. A crossing or collapse is infeasible.
        length = q[self.n] - p[self.n]
        if dp != dq and abs(length) > 0.01:
            sign = 1 if length > 0 else -1
            expr = sign * (length + (int(dq) - int(dp)) * self.delta)
            try:
                self.solver.addConstraint(expr >= min(1.0, abs(length)))
            except kiwi.UnsatisfiableConstraint as err:
                raise ValueError("移动将折返或压扁相接边 " + h) from err
            self.limits.append((h, expr))

    def line(self, e, bits, role, host=""):
        tags = self.m.tags(e)
        if not any(bits):
            return
        if not all(bits):
            self.constrain_span(e.h, e.p, e.q, *bits)
        for i, b in enumerate(bits):
            if b:
                offset(tags, self.code + i, self.amount)
        self.add(e, tags, role, host, ends=[i for i, b in enumerate(bits) if b])

    def walls(self):
        a, n = self.a, self.n
        for e in self.m.items.values():
            if e.t != "LINE" or e.layer not in ("WALL", "SURFACE"):
                continue
            flags = [self.inside(p, e.layer == "SURFACE") for p in (e.p, e.q)]
            if not any(flags):
                if (
                    e.layer == "WALL"
                    and near(e.p[n], e.q[n])
                    and max(e.p[a], e.q[a]) >= self.start
                    and min(e.p[a], e.q[a]) <= self.end
                ):
                    y = e.p[n]
                    if y > self.hi + TOL:
                        require(self.hi + self.amount < y - TOL, "将碰到另一段墙 " + e.h)
                    if y < self.lo - TOL:
                        require(self.lo + self.amount > y + TOL, "将碰到另一段墙 " + e.h)
                continue
            if not all(flags):
                require(near(e.p[a], e.q[a]), "墙端连接斜线或未识别的连续墙 " + e.h)
            self.line(
                e,
                flags,
                ("相接墙端" if e.layer == "WALL" else "相接面层")
                if not all(flags)
                else ("墙线" if e.layer == "WALL" else "面层"),
            )
        for h in self.run["faces"] + self.run["jambs"]:
            require(h in self.edits, "存在未联动墙线 " + h)
        for e in self.m.opens:
            if e.h not in self.run["openings"] and self.inside(e.p):
                raise ValueError("墙段内另有未配对的门窗 " + e.h)
        for h in self.run["openings"]:
            e = self.m.items[h]
            tags = self.m.tags(e)
            require(not any(k in (44, 45) and float(v) != 0 for k, v in tags), "不支持阵列块")
            offset(tags, self.code, self.amount)
            kind = opening_kind(e)
            self.add(e, tags, kind)
            atts = []
            for ah in self.m.attrs[h]:
                att = self.m.items[ah]
                tags = self.m.tags(att)
                d = dict(tags)
                offset(tags, self.code, self.amount)
                if self.code + 1 in d and (int(d.get(72, 0)) or int(d.get(74, 0))):
                    offset(tags, self.code + 1, self.amount)
                label = d[1].decode()
                self.add(att, tags, "门窗属性", h, text=label)
                atts.append(dict(handle=ah, label=label))
            require(not int(dict(self.m.tags(e)).get(66, 0)) or atts, "未识别到块属性 " + h)
            self.openings.append(
                dict(
                    handle=h,
                    kind=kind,
                    width=e.w,
                    insert=e.p,
                    name=e.name,
                    jambs=self.m.pairs[h][2],
                    attrs=atts,
                )
            )

    def fills(self):
        for e in self.m.items.values():
            if e.t != "HATCH":
                continue
            tags = self.m.tags(e)
            start = next(i for i, (k, v) in enumerate(tags) if k == 91) + 1
            stop = next(i for i, (k, v) in enumerate(tags) if k == 75)
            xy = vertices(tags[start:stop])
            if not xy or not any(self.inside(p) for p in xy):
                continue
            if e.layer.upper().replace("-", "_") != "PUB_HATCH":
                self.pending.append((e.h, "其他填充类型，需核对"))
                continue
            require(all(self.inside(p) for p in xy), "填充跨出墙段，不能整体平移 " + e.h)
            areas = {}
            for h, shape in check_fill(self.m, e):
                bound = self.m.items[h]
                btags = self.m.tags(bound)
                require(
                    [v.decode() for k, v in btags if k == 330][:-1] == [e.h], "边界存在其他引用 " + h
                )
                offset(btags, self.code, self.amount)
                self.add(bound, btags, "关联边界", e.h)
                areas[h] = shape.area
            part = tags[start:stop]
            for k in (self.code, self.code + 1):
                offset(part, k, self.amount)
            tags[start:stop] = part
            # The pattern's basis and the zero seed placeholder are not boundary vertices.
            tail = next(i for i, (k, v) in enumerate(tags) if k == 98)
            for i, (k, v) in enumerate(tags[tail:], tail):
                if k == self.code and abs(float(v)) > 0.0001:
                    tags[i] = (k, format(float(v) + self.amount, ".17g").encode())
            self.add(e, tags, "墙体填充", refs=list(areas))
            self.hatches.append(dict(handle=e.h, pattern=e.name, areas=areas))

    def dimensions(self):
        chosen = {}
        a, n = self.a, self.n
        for e in self.m.items.values():
            if e.t != "DIMENSION":
                continue
            bits = [self.inside(p) for p in (e.p, e.q)]
            if not any(bits):
                continue
            if e.layer != "PUB_DIM":
                self.pending.append((e.h, "非建筑尺寸，保持原位"))
                continue
            tags = self.m.tags(e)
            d = dict(tags)
            require(
                int(d[70]) in (33, 161)
                and d.get(1, b"") in (b"", b"<>")
                and 42 in d
                and e.name.startswith("*D")
                and self.m.dimrefs[e.name] == 1
                and 102 not in d,
                "存在手工覆盖、共享、外部关联或非对齐尺寸 " + e.h,
            )
            require(
                all(bits) or (near(e.p[a], e.q[a], 0.1) and int(d[70]) == 33),
                "无法安全重排斜向、手动定位或跨墙段的标注 " + e.h,
            )
            self.constrain_span(e.h, e.p, e.q, *bits)
            previous = math.dist(e.p, e.q)
            require(abs(float(d[42]) - previous) < 0.01, "原标注测量值与定义点不符 " + e.h)
            for i, b in enumerate(bits):
                if b:
                    offset(tags, self.code + 3 + i, self.amount)
            if bits[1]:
                offset(tags, self.code, self.amount)
            offset(tags, self.code + 1, self.amount * sum(bits) / 2)
            new = math.dist(point(dict(tags), 13), point(dict(tags), 14))
            if not all(bits):
                replace(tags, 42, format(new, ".17g").encode())
            self.add(e, tags, "尺寸标注", old=previous, new=new, ends=bits)
            row = dict(handle=e.h, block=e.name, old=previous, new=new, points=[e.p, e.q], shift=bits)
            chosen[e.name] = (e, row)
            self.dims.append(row)
        active = None
        for h, t, i, j in records(self.m.data, "BLOCKS"):
            if t == "BLOCK":
                active = chosen.get(dict(fields(self.m.data[i:j]))[2].decode())
            elif t == "ENDBLK":
                active = None
            elif active:
                dim, row = active
                tags = fields(self.m.data[i:j])
                d = dict(tags)
                e = Item(h, t, d[8].decode(), i, j, point(d, 10), point(d, 11), "", "")
                require(t in ("LINE", "POINT", "INSERT", "MTEXT"), "不支持的标注图形 " + h)
                bits = row["shift"]
                if t == "MTEXT":
                    require("text" not in row, "标注块含多个文字 " + h)
                    s = d[1].decode()
                    old_text = str(round(row["old"]))
                    require(s in (old_text, "\\A1;" + old_text), "标注精度或内容不匹配 " + h + " " + s)
                    row["text"] = h
                    row["display"] = str(round(row["new"]))
                    replace(tags, 1, (s[: -len(old_text)] + row["display"]).encode())
                    offset(tags, self.code, self.amount * sum(bits) / 2)
                else:
                    for index, p in enumerate((e.p, e.q) if t == "LINE" else (e.p,)):
                        if all(bits):
                            offset(tags, self.code + index, self.amount)
                        else:
                            distances = [abs(p[n] - v[n]) for v in (dim.p, dim.q)]
                            require(min(distances) < 0.1, "标注图元不在尺寸两端 " + h)
                            if bits[distances.index(min(distances))]:
                                offset(tags, self.code + index, self.amount)
                    if tags == fields(self.m.data[i:j]):
                        continue
                self.add(e, tags, "标注图形", dim.h)
        require(all("text" in d for d in self.dims), "缺失标注块或标注文字")

    def build(self):
        self.walls()
        self.fills()
        self.dimensions()
        self.attachments()
        self.solver.updateVariables()
        return dict(
            run=self.m.summary(self.run),
            axis="XY"[self.n],
            offset=self.amount,
            classes=dict(Counter(op["role"] for e, t, op in self.edits.values())),
            openings=self.openings,
            hatches=self.hatches,
            dimensions=self.dims,
            pending=self.pending,
            constraints=len(self.limits),
            details=self.detail,
            changes=[op for e, t, op in self.edits.values()],
        )

    def write(self, path):
        cursor = 0
        with path.open("xb") as f:
            for e, tags, _ in sorted(self.edits.values(), key=lambda x: x[0].i):
                require(e.i > cursor, "修改记录发生交叠")
                f.write(memoryview(self.m.data)[cursor : e.i])
                f.write(e.t.encode() + b"\n" + encode(tags))
                cursor = e.j
            f.write(memoryview(self.m.data)[cursor:])

    def attachments(self):
        from .wall_trim import attach

        attach(self)
