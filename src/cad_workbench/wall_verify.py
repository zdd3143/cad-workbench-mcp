"""Independently measure re-exported CAD objects and the dimension graphics they reference."""

from __future__ import annotations

import math

from shapely.affinity import translate

from .cad_records import entity, fields, read, records
from .wall_links import Model, point
from .wall_move import check_fill, require


def measure(source, actual, report, strict=True):
    old = Model(read(source))
    new = Model(read(actual))
    n = "XY".index(report["axis"])
    delta = report["offset"]
    dx, dy = (delta, 0) if n == 0 else (0, delta)

    def error(p, q, follow=True):
        return math.dist((p[0] + dx, p[1] + dy) if follow else p, q)

    spec = report["run"]
    rows = []

    def result(category, h, ok, **facts):
        rows.append(dict(category=category, handle=h, ok=bool(ok), **facts))
        if strict:
            require(ok, "独立回读校验失败 " + category + " " + h)

    for op in report["changes"]:
        if op["layer"] != "WALL":
            continue
        h = op["handle"]
        e, f = old.items[h], new.items[h]
        er = max(error(p, q, i in op["ends"]) for i, (p, q) in enumerate(zip([e.p, e.q], [f.p, f.q])))
        result("墙线及相接端点", h, er < 0.001, max_error=er)
    for entry in report["openings"]:
        h = entry["handle"]
        e, f = old.items[h], new.items[h]
        er = error(e.p, f.p)
        ok = h in new.pairs and new.pairs[h][2] == old.pairs[h][2] and er < 0.001 and e.name == f.name
        ok = (
            ok
            and abs(e.w - f.w) < 0.001
            and abs(e.rot - f.rot) < 0.00001
            and old.attrs[h] == new.attrs[h]
        )
        result(
            entry["kind"],
            h,
            ok,
            position_error=er,
            width=f.w,
            paired_with_jambs=h in new.pairs and new.pairs[h][2] == old.pairs[h][2],
        )
        for a in entry["attrs"]:
            h = a["handle"]
            e, f = old.items[h], new.items[h]
            er = error(e.p, f.p)
            result(
                "门窗属性",
                h,
                er < 0.001 and e.owner == f.owner and dict(old.tags(e))[1] == dict(new.tags(f))[1],
                label=a["label"],
                position_error=er,
            )
    for fill in report["hatches"]:
        h = fill["handle"]
        left = dict(check_fill(old, old.items[h]))
        right = dict(check_fill(new, new.items[h]))
        err = max(
            translate(shape, xoff=dx, yoff=dy).hausdorff_distance(right[k]) for k, shape in left.items()
        )
        before = sum(p.area for p in left.values())
        after = sum(p.area for p in right.values())
        result(
            "填充及边界",
            h,
            err < 0.001
            and abs(before - after) < 0.01
            and left.keys() == right.keys()
            and new.items[h].name == fill["pattern"],
            rings=len(left),
            before_mm2=before,
            after_mm2=after,
            max_boundary_error=err,
            reactors_ok=True,
        )
    relevant = {d["block"] for d in report["dimensions"]}
    graphic = {}
    active = None
    for h, t, i, j in records(new.data, "BLOCKS"):
        if t == "BLOCK":
            name = dict(fields(new.data[i:j]))[2].decode()
            active = name if name in relevant else None
            if active:
                graphic[name] = dict(points=[], text=[], ticks=[])
        elif t == "ENDBLK":
            active = None
        elif active:
            d = dict(fields(new.data[i:j]))
            if t == "POINT":
                graphic[active]["points"].append(point(d, 10))
            if t == "INSERT":
                graphic[active]["ticks"].append(point(d, 10))
            if t == "MTEXT":
                graphic[active]["text"].append((d[1].decode().split(";")[-1], point(d, 10)))
    for dim in report["dimensions"]:
        h = dim["handle"]
        e, f = old.items[h], new.items[h]
        obj = entity(new.data[f.i : f.j])
        v = obj.get_measurement()
        d = dict(new.tags(f))
        shown = graphic[f.name]["text"]
        ends = max(error(p, q, b) for p, q, b in zip([e.p, e.q], [f.p, f.q], dim["shift"]))
        g = graphic[f.name]
        # Dimension display must have the same three definition points as the semantic object.
        ok = all(any(math.dist(pt, q) < 0.01 for q in g["points"]) for pt in (f.p, f.q, point(d, 10)))
        ok = (
            ok
            and len(shown) == 1
            and math.dist(shown[0][1], point(d, 11)) < 0.01
            and len(g["ticks"]) == 2
        )
        ok = ok and abs(math.dist(*g["ticks"]) - v) < 0.01 and shown[0][0] == str(round(dim["new"]))
        ok = ok and abs(v - dim["new"]) < 0.001 and abs(float(d[42]) - v) < 0.001 and ends < 0.001
        result(
            "尺寸标注",
            h,
            ok,
            old=dim["old"],
            expected=dim["new"],
            measured=v,
            text=shown[0][0],
            block=f.name,
            anchor_error=ends,
        )
    if strict:
        after = new.select(spec["frame"], spec["wall"])
        require(
            set(after["openings"]) == set(spec["openings"])
            and set(after["faces"]) == set(spec["faces"])
            and abs(after["high"] - after["low"] - spec["thickness"]) < 0.02,
            "回读后墙段的门窗、墙边或墙厚不匹配",
        )
    counts = {}
    for item in rows:
        num = counts.setdefault(item["category"], dict(passed=0, total=0))
        num["total"] += 1
        num["passed"] += int(item["ok"])
    return dict(counts=counts, all_passed=all(r["ok"] for r in rows), readings=rows)
