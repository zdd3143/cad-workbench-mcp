"""Conservative title preflight for horizontal TEXT. This is not a layout solver."""

import math
from bisect import bisect_left, bisect_right
from functools import lru_cache


@lru_cache(maxsize=1)
def preview_font():
    from ezdxf.fonts import fonts

    return fonts.make_font("simhei.ttf", cap_height=1)


def advance(text):
    font = preview_font()
    return font.text_width(text) / font.text_width("国")


def width_for(row, op):
    width = row.get("width", 1.0)
    if not op.get("fit_width"):
        return width
    if op["fit_width"] is not True or row["kind"] != "TEXT" or row["align"] in (3, 5):
        raise ValueError("自动收窄只适用于普通单行文字，请分开制订计划")
    if any(x in op["new"] + op["old"] for x in ("%%", "\\", "%<")):
        raise ValueError("含特殊符号的文字请单独核对行宽")
    old, new = advance(op["old"]), advance(op["new"])
    if new <= old:
        return width
    ratio = old / new
    if ratio < 0.60 or width * ratio < 0.40:
        raise ValueError(f"{op['handle']} 收窄后可能难以辨认，请缩短文字或另外安排位置")
    return round(width * ratio, 8)


def risks(rows, ops):
    """Compare the expected extension to nearby insertion points on the same line."""
    sorted_rows = sorted(rows, key=lambda r: r["y"])
    ys = [r["y"] for r in sorted_rows]
    lookup = {r["handle"]: r for r in rows}
    warnings = {}
    for op in ops:
        if op["action"] != "text" or op["handle"] not in lookup:
            continue
        r = lookup[op["handle"]]
        if r["kind"] != "TEXT":
            continue
        final_width = width_for(r, op)
        if r["align"] or not math.isclose(r["rotation"] % 360, 0, abs_tol=1e-7):
            continue
        h = r["height"]
        old = h * 1.10 * r["width"] * advance(op["old"])
        new = h * 1.10 * final_width * advance(op["new"])
        if new - old < max(0.001, 0.01 * h):
            continue
        start = bisect_left(ys, r["y"] - 0.6 * h)
        stop = bisect_right(ys, r["y"] + 0.6 * h)
        for near in sorted_rows[start:stop]:
            dx = near["x"] - r["x"]
            if near["text"].strip() and max(0.8 * old, 0.25 * h) < dx < new + 0.1 * h:
                warnings[op["handle"]] = (
                    f"{op['handle']} 加长后可能压住右侧 {near['handle']}「{near['text'][:24]}」"
                )
                break
    return warnings
