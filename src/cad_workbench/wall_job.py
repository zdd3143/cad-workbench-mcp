"""Project-local wall catalog, preview and verified, non-destructive CAD output."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from html import escape
from pathlib import Path

from kiwisolver import UnsatisfiableConstraint

from .cad_records import compare_to_control, read
from .dwg_edit import reference, roundtrip, write_json
from .sheets import dxf_for
from .wall_links import Model
from .wall_move import Move, require
from .wall_verify import measure
from .workspace import DWG_VERSIONS, OUT, WORK, digest, file_check, fresh


def inventory(src, parent=OUT, progress=print):
    src = file_check(Path(src))
    sha = digest(src)
    progress("建立墙线空间索引，核对洞口两侧短边和门窗块…")
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        m = Model(read(dxf_for(src, Path(temp))))
    rows = [m.summary(r) for r in m.runs]
    accepted = {h for r in rows for h in r["openings"]}
    unresolved = {
        e.h: m.unresolved.get(e.h, "不能确认两侧连续墙线") for e in m.opens if e.h not in accepted
    }
    require(digest(src) == sha, "源图在识别期间已变更")
    result = dict(
        source=src.name,
        sha256=sha,
        mm=m.mm,
        wall_lines=len(m.walls),
        recognized_blocks=len(m.opens),
        doors=sum(r["doors"] for r in rows),
        windows=sum(r["windows"] for r in rows),
        runs=rows,
        unresolved=unresolved,
    )
    if parent is not None:
        job = fresh("wall-inventory", parent)
        write_json(job / "构件清单.json", result)
        import csv

        with (job / "候选墙段.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "图框",
                    "墙线",
                    "墙方向",
                    "墙厚",
                    "长度",
                    "门",
                    "窗",
                    "门窗编号",
                    "块句柄",
                    "法向中心坐标",
                    "起点坐标",
                    "终点坐标",
                ]
            )
            for r in rows:
                w.writerow(
                    [
                        r["frame"],
                        r["wall"],
                        r["direction"],
                        r["thickness"],
                        r["length"],
                        r["doors"],
                        r["windows"],
                        " / ".join(s.lstrip("=+-@\r\n\t") for s in r["tags"]),
                        ", ".join(r["openings"]),
                        r["center"],
                        r["start"],
                        r["end"],
                    ]
                )
        return job / "候选墙段.csv"
    return result


def fingerprint(report):
    return hashlib.sha256(
        json.dumps(report, ensure_ascii=False, sort_keys=True).encode("utf8")
    ).hexdigest()


def page(job, audit):
    r = audit["run"]
    status = "已验证修改副本" if audit.get("validation") else "改图预演，未生成修改图"

    def row(*cells):
        return "<tr>" + "".join("<td>" + escape(str(s)) + "</td>" for s in cells) + "</tr>"

    def table(head, body):
        return "<table><thead>" + row(*head) + "</thead><tbody>" + "".join(body) + "</tbody></table>"

    items = [
        f"<h2>{escape(audit['source'])}</h2><h1>{status}</h1>",
        f"<p>图框 {r['frame']}　墙线 {r['wall']}　{r['direction']}墙　厚 {r['thickness']:g} mm　沿 {audit['axis']} 方向移动 {audit['offset']:+g} mm</p>",
        f"<p>共 {len(audit['changes'])} 条记录，含标注显示块的内部图元。修改稿仅供校核。</p>",
    ]
    if "validation" in audit:
        v = audit["validation"]
        items.append(
            f"<p>回读 {v['checked_handles']:,} 条记录，计划外差异 {v['unexpected']} 条。已核对洞口、门窗编号、填充边界及标注显示值。</p>"
        )
    items.append(
        "<h2>修改范围</h2><p>" + "　".join(f"{k} {v}" for k, v in audit["classes"].items()) + "</p>"
    )
    items.append(
        table(
            ["门窗", "块句柄", "编号", "洞口宽度 / mm", "洞口边线"],
            [
                row(
                    o["kind"],
                    o["handle"],
                    " ".join(a["label"] for a in o["attrs"]),
                    o["width"],
                    " / ".join(o["jambs"]),
                )
                for o in audit["openings"]
            ],
        )
    )
    items.append(
        table(
            ["填充", "图案", "边界句柄", "各环面积 / mm²"],
            [
                row(
                    o["handle"],
                    o["pattern"],
                    " / ".join(o["areas"]),
                    " / ".join(f"{s:.2f}" for s in o["areas"].values()),
                )
                for o in audit["hatches"]
            ],
        )
    )
    items.append(
        table(
            ["标注", "原实测 / mm", "新实测 / mm", "显示值", "标注块"],
            [
                row(o["handle"], f"{o['old']:.3f}", f"{o['new']:.3f}", o["display"], o["block"])
                for o in audit["dimensions"]
            ],
        )
    )
    items.append(
        "<h2>待人工核对</h2><p>轴网和未确认关联的对象保留原位。请复核尺寸与标高、家具、相邻构件和其他视图。此操作不建立永久约束。</p>"
    )
    if audit["pending"]:
        items.append(table(["保留对象", "原因"], [row(*p) for p in audit["pending"]]))
    items.append(
        "<details><summary>展开全部修改句柄</summary>"
        + table(
            ["句柄", "实体", "图层", "类别", "关联对象"],
            [row(o["handle"], o["kind"], o["layer"], o["role"], o["host"]) for o in audit["changes"]],
        )
        + "</details>"
    )
    (job / "联动核对.html").write_text(
        """<!doctype html><html lang="zh"><meta charset="UTF-8"><title>墙体联动核对</title>
<style>body{font:15px/1.7 'Microsoft YaHei UI',sans-serif;max-width:1000px;margin:34px auto;padding:0 23px;color:#153949}
h1{font-size:23px;color:#096454}h2{font-size:17px}table{width:100%;border-collapse:collapse;margin-bottom:24px}
td{padding:7px 12px;border-bottom:1px solid #dce5e6}thead{background:#e4f3ee}summary{cursor:pointer}</style>"""
        + "\n".join(items)
        + "</html>",
        "utf8",
    )


def execute(
    src,
    frame,
    seed,
    amount,
    details=False,
    apply=False,
    parent=OUT,
    progress=print,
    expected_sha=None,
    expected_plan=None,
):
    src = file_check(Path(src))
    sha = digest(src)
    require(not expected_sha or expected_sha == sha, "源图已变化，请重新识别")
    year = None
    if src.suffix.lower() == ".dwg":
        with src.open("rb") as f:
            tag = f.read(6).decode()
        year = next((y for y, v in DWG_VERSIONS.items() if v == tag), None)
        require(year, "DWG 版本不支持")
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        temp = Path(tmp)
        progress("构建墙段、门窗、填充边界和尺寸的关联关系…")
        original = dxf_for(src, temp)
        try:
            editor = Move(Model(read(original)), frame.upper(), seed.upper(), amount, details)
            report = editor.build()
        except UnsatisfiableConstraint as exc:
            raise ValueError("位移超出图框或违反连接约束") from exc
        report.update(source=src.name, sha256=sha, seed=seed.upper(), year=year)
        signature = fingerprint(report)
        require(not expected_plan or signature == expected_plan, "预演结果已变化，请重新核对")
        report["plan_id"] = signature
        progress(
            f"命中 {len(report['openings'])} 个门窗、{len(report['hatches'])} 个填充、{len(report['dimensions'])} 道尺寸。"
        )
        if apply:
            staged = temp / "wall.dxf"
            editor.write(staged)
            del editor
            progress("生成修改副本，并与同版本未改图对照件逐条比对…")
            if year:
                control = reference(original, year, temp / "ref")
                drawing, actual = roundtrip(staged, year, temp / "result")
            else:
                control = original
                drawing = actual = staged
            report["validation"] = compare_to_control(
                original, staged, control, actual, report["changes"]
            )
            progress("重新识别墙厚、洞口、门窗属性、填充拓扑和标注显示块…")
            report["measurement"] = measure(original, actual, report)
            report["output_sha256"] = digest(drawing)
        require(digest(src) == sha, "运行期间源图已变化")
        job = fresh("wall-edit" if apply else "wall-preview", parent)
        if apply:
            report["output"] = (
                "移墙_" + report["run"]["frame"] + "_" + report["run"]["wall"] + src.suffix.lower()
            )
            tmpout = job / "pending.tmp"
            shutil.copyfile(drawing, tmpout)
            require(digest(tmpout) == report["output_sha256"], "发布文件不完整")
        write_json(job / ("verification.json" if apply else "preview.json"), report)
        page(job, report)
        if apply:
            tmpout.rename(job / report["output"])
        return job / "联动核对.html"
