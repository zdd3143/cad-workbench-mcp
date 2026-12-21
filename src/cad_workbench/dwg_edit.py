"""Guarded DWG and UTF-8 DXF edits, backed by ezdxf entities and verified ODA round trips."""

from __future__ import annotations

import json
import math
import shutil
import tempfile
import time
from copy import deepcopy
from html import escape
from pathlib import Path

from .cad_patch import make_patch as patch
from .cad_records import compare_to_control
from .sheets import dxf_for
from .workspace import DWG_VERSIONS, OUT, WORK, convert, digest, file_check, fresh


def new_objects(data, ops, begin, end):
    """Append model-space LINE/CIRCLE records without reserializing existing entities."""
    marker = b"\n  0\n"
    tables = data[: data.index(marker + b"ENDTAB\n" + b"  0\nENDSEC", 0, begin)]

    def records(kind):
        for record in tables.split(marker + kind + b"\n")[1:]:
            fields = record.split(marker, 1)[0].split(b"\n")
            yield {int(k): v for k, v in zip(fields[::2], fields[1::2])}

    owner = next(r[5] for r in records(b"BLOCK_RECORD") if r[2].lower() == b"*model_space")
    layers = {r[2].decode("utf8"): r for r in records(b"LAYER")}
    seed_tag = b"$HANDSEED\n  5\n"
    pos = data.index(seed_tag, 0, begin) + len(seed_tag)
    stop = data.index(b"\n", pos)
    seed = int(data[pos:stop], 16)

    def number(val):
        n = float(val)
        if not math.isfinite(n):
            raise ValueError("坐标和半径必须是有限数")
        return format(n, ".17g")

    def point(k, xy):
        if not isinstance(xy, list) or len(xy) != 2:
            raise ValueError("坐标格式应为 [X,Y]")
        return [(k, number(xy[0])), (k + 10, number(xy[1])), (k + 20, "0.0")]

    added = []
    for op in ops:
        layer = op["layer"]
        if layer not in layers or int(layers[layer].get(70, b"0")) & 4:
            raise ValueError(f"图层不存在或已锁定 {layer}")
        name = {"line": "LINE", "circle": "CIRCLE"}[op["action"]]
        handle = f"{seed:X}"
        if data.find(b"\n  5\n" + handle.encode() + b"\n", stop) >= 0:
            raise ValueError(f"新对象句柄发生冲突 {handle}")
        tags = [(0, name), (5, handle), (330, owner.decode("ascii")), (100, "AcDbEntity"), (8, layer)]
        if name == "LINE":
            p, q = op["start"], op["end"]
            tags += [(100, "AcDbLine"), *point(10, p), *point(11, q)]
            if math.dist(list(map(float, p)), list(map(float, q))) == 0:
                raise ValueError("新线段长度不能为零")
        else:
            if float(op["radius"]) <= 0:
                raise ValueError("圆半径必须大于零")
            tags += [(100, "AcDbCircle"), *point(10, op["center"]), (40, number(op["radius"]))]
        added.extend(f"\n{k:3d}\n{v}".encode("utf8") for k, v in tags)
        op["created_handle"] = handle
        seed += 1
    return [(pos, stop, f"{seed:X}".encode()), (end, end, b"".join(added))]


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def roundtrip(dx, year, stage):
    dwg = convert(dx, "dwg", year, stage)
    back = convert(dwg, "dxf", max("2010", year), stage)
    if list(stage.rglob("oda-*.log")):
        raise RuntimeError("ODA 返回转换日志，已停止交付。请先单独转换检查")
    return dwg, back


def reference(dx, year, stage):
    return roundtrip(dx, year, stage)[1]


def change_page(path, audit):
    def cell(v):
        if isinstance(v, (list, dict)):
            v = json.dumps(v, ensure_ascii=False)
        return "<td>" + escape(str(v if v is not None else "—")) + "</td>"

    body = "".join(
        "<tr>"
        + "".join(cell(op[k]) for k in ("handle", "kind", "layer", "action", "old", "new"))
        + "</tr>"
        for op in audit["details"]
    )
    verified = audit.get("validation")
    msg = "预演完成，尚未输出修改图。确认内容后使用本目录的 plan.json。"
    if verified:
        msg = f"回读核对 {verified['checked_handles']:,} 条记录。相对未编辑对照，计划外差异 {verified['unexpected']} 处。"
    hint = escape(json.dumps((verified or {}).get("conversion_only", {}), ensure_ascii=False))
    warning = "".join(
        "<p style='color:#973c1d'>" + escape(r["warning"]) + "。请收窄或缩短文字后再执行。</p>"
        for r in audit["details"]
        if "warning" in r
    )
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>改图核对</title>
<style>body{{max-width:1200px;margin:38px auto;padding:0 24px;font:15px/1.65 "Microsoft YaHei UI",sans-serif;color:#16384b}}
h1{{font-size:23px}}b{{color:#106c60}}table{{width:100%;border-collapse:collapse}}
td,th{{text-align:left;padding:9px;border-bottom:1px solid #d5e2e6;max-width:340px;overflow-wrap:anywhere;white-space:pre-wrap}}
th{{background:#e7f5f0}}small{{color:#486375}}code{{overflow-wrap:anywhere}}</style>
<h1>{escape(audit["source"])}　·　改图核对</h1><p><b>{msg}</b>　共 {len(audit["details"])} 个对象</p>
{warning}<table><thead><tr><th>句柄</th><th>类型</th><th>原图层</th><th>操作</th><th>原值</th><th>新值</th></tr></thead><tbody>{body}</tbody></table>
<p>对照转换的差异统计 <code>{hint}</code></p><small>已检查的范围包括实体、块定义与表记录。专业插件内部数据、显示排版和尺寸联动另行复核。</small>
<p>源图 SHA-256　<code>{audit["sha256"]}</code></p></html>"""
    path.write_text(page, encoding="utf8")


def change(src, ops, expected_sha=None, parent=OUT, preview=False, progress=lambda text: None):
    start = time.perf_counter()
    src = file_check(Path(src))
    sha = digest(src)
    if expected_sha is not None and sha != str(expected_sha).lower():
        raise ValueError("源图指纹已变，请从最新文件重新生成改图计划")
    if not isinstance(ops, list) or not ops or any(not isinstance(x, dict) for x in ops):
        raise ValueError("改图计划需要包含 changes 对象列表")
    if not expected_sha and any(op.get("action") != "text" for op in ops):
        raise ValueError("几何或属性计划需指定原图 sha256")
    ops = deepcopy(ops)
    plan = dict(source=src.name, sha256=sha, changes=deepcopy(ops))
    year = None
    if src.suffix.lower() == ".dwg":
        with src.open("rb") as f:
            ver = f.read(6).decode("ascii")
        year = next((year for year, tag in DWG_VERSIONS.items() if tag == ver), None)
        if not year:
            raise ValueError("只支持 DWG 2004 至 2018 格式")
    progress("读取图纸并核对原文、图层与对象类型…")
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        folder = Path(temp)
        original = dxf_for(src, folder)
        modified = folder / "change.dxf"
        try:
            details = patch(ops, original, modified)
        except (KeyError, TypeError, IndexError, AttributeError) as e:
            raise ValueError(f"计划或图元缺少字段，已停止 {e}") from e
        audit = dict(**plan, year=year, details=details)
        warnings = [r["warning"] for r in details if "warning" in r]
        if warnings:
            message = "，".join(warnings[:3]) + "。请缩短文字，或启用单行文字行宽适配（--fit-width）。"
            if not preview:
                raise ValueError(message)
            progress(message)
        if not preview:
            if year:
                progress("准备未改图的对照件，核对转换差异…")
                baseline = reference(original, year, folder / "control")
                progress("保存新 DWG 并由 ODA 回读…")
                output, back = roundtrip(modified, year, folder / "candidate")
            else:
                baseline = original
                output = back = modified
            progress("逐条核对实体、块定义、属性、图层表和计划范围…")
            validation = compare_to_control(original, modified, baseline, back, ops)
            audit.update(validation=validation, output_sha256=digest(output))
        if digest(src) != sha:
            raise RuntimeError("源图已改变，未发布结果")
        job = fresh("plan" if preview else "edit-" + src.suffix[1:].lower(), parent)
        audit.update(seconds=round(time.perf_counter() - start, 3))
        result = job / "plan.json"
        write_json(result, plan)
        if not preview:
            result = job / (src.stem + "_修改" + src.suffix.lower())
            audit["output"] = result.name
            part = job / "pending.tmp"
            shutil.copyfile(output, part)
            if digest(part) != audit["output_sha256"]:
                raise RuntimeError("复制后的输出文件出现变化")
            write_json(job / "verification.json", audit)
        change_page(job / "改图核对.html", audit)
        if not preview:
            part.rename(result)
        return result


def preview_plan(src, plan, parent=OUT):
    return change(src, plan["changes"], plan["sha256"], parent, True, progress=print)


def edit(src, ops, expected_sha=None, parent=OUT, progress=lambda text: None):
    return change(src, ops, expected_sha, parent, False, progress)
