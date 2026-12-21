"""Strict drawing checks on ODA/ezdxf UTF-8 tag streams, including block definitions."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

MARK = b"\n  0\n"
ID = re.compile(rb"^([A-Z0-9_]+)\n(?:  5|105)\n([0-9A-Fa-f]+)\n")
TEXTS = {"TEXT", "MTEXT", "ATTRIB"}
SECTIONS = ("ENTITIES", "BLOCKS", "TABLES")


def read(path):
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    if b"  2\nENTITIES\n" not in data or not data.rstrip().endswith(b"EOF"):
        raise ValueError("需要 ODA 或 ezdxf 的标准 ASCII DXF 文件")
    if not re.search(rb"\$ACADVER\n  1\nAC10(?:21|24|27|32)\n", data[:5000]):
        raise ValueError("DXF 请先转为 2007 或更新的 UTF-8 格式")
    return data


def extents(data, section):
    start = data.index(b"  0\nSECTION\n  2\n" + section.encode() + b"\n") + len(section) + 16
    return start, data.index(MARK + b"ENDSEC\n", start)


def records(data, section):
    start, end = extents(data, section)
    start = data.index(MARK, start - 2, end + 5)
    while start < end:
        stop = data.index(MARK, start + len(MARK), end + len(MARK))
        part = start + len(MARK)
        match = ID.match(data[part : min(part + 95, stop)] + b"\n")
        if match:
            yield match[2].decode().upper(), match[1].decode(), part, stop
        elif not data.startswith((b"TABLE\n", b"ENDTAB", b"CLASS\n", b"SEQEND\n"), part):
            raise ValueError(f"{section} 中存在无法可靠定位的对象，偏移 {part}")
        start = stop


def entity(record):
    from ezdxf.entities import factory
    from ezdxf.lldxf.extendedtags import ExtendedTags

    return factory.load(ExtendedTags.from_text("  0\n" + record.decode("utf8") + "\n"))


def fields(record):
    values = record.split(b"\n")[1:]
    if len(values) % 2:
        raise ValueError("DXF 代码和值数量不符")
    return [(int(k), v) for k, v in zip(values[::2], values[1::2])]


def header(data, key):
    pos = data.find(b"\n$" + key.encode() + b"\n", 0, 200000)
    return data[pos : pos + 160].split(b"\n", 4)[3].strip() if 0 <= pos < 200000 else b""


def indexes(data):
    found = {}
    for section in SECTIONS:
        for h, t, start, end in records(data, section):
            if h in found:
                raise ValueError(f"图内出现重复句柄 {h}")
            found[h] = (section, t, start, end)
    return found


def raw(data, index, h):
    _, _, i, j = index[h]
    return data[i:j]


def numeric(k):
    return 10 <= k <= 59 or 110 <= k <= 149 or 210 <= k <= 239 or 460 <= k <= 469 or 1010 <= k <= 1059


def equivalent(a, b, typ):
    if a == b:
        return True
    left, right = fields(a), fields(b)

    def norm(seq):
        for k, v in seq:
            if k == 370 and v.strip() == b"-1" and typ not in ("LAYER", "DIMSTYLE"):
                continue
            if (
                typ in TEXTS
                and k in (41, 50, 51)
                and typ != "MTEXT"
                and abs(float(v) - int(k == 41)) < 1e-9
            ):
                continue
            yield k, v

    if len(left) != len(right):
        left, right = list(norm(left)), list(norm(right))
    if len(left) != len(right):
        return False
    for (k, v), (t, w) in zip(left, right):
        if k != t:
            return False
        if v != w and not (numeric(k) and math.isclose(float(v), float(w), abs_tol=1e-6, rel_tol=0)):
            return False
    return True


def compare_paths(expected, actual, calibration=False):
    a, b = read(expected), read(actual)
    ai, bi = indexes(a), indexes(b)
    if ai.keys() != bi.keys():
        raise RuntimeError(
            f"图纸对象清单发生变化，缺少 {len(ai.keys() - bi.keys())}，新增 {len(bi.keys() - ai.keys())}"
        )
    differences = []
    for h, (sec, t, i, j) in ai.items():
        if bi[h][:2] != (sec, t) or not equivalent(a[i:j], raw(b, bi, h), t):
            differences.append(h)
    if differences:
        raise RuntimeError(f"发现 {len(differences)} 个未预期差异，示例 {differences[:5]}")
    for key, cal in [("INSUNITS", b"4"), ("MEASUREMENT", b"1")]:
        if header(b, key) != (cal if calibration else header(a, key)):
            raise RuntimeError("单位设置与预期不符")
    return dict(
        checked_handles=len(ai), sections=dict(Counter(s for s, *_ in ai.values())), unexpected=0
    )


def compare_to_control(source, staged, control, actual, changes):
    """An untouched conversion isolates ODA format noise. Compare every unaffected record."""
    a = read(source)
    ai = indexes(a)
    before = {op["handle"]: op for op in changes if "handle" in op}
    added = {op["created_handle"] for op in changes if "created_handle" in op}
    targets = set(before) | added
    if len(targets) != len(changes) or not set(before) <= ai.keys():
        raise RuntimeError("编辑计划的句柄不唯一或已失效")
    for key in ("INSUNITS", "MEASUREMENT"):
        if not header(a, key):
            raise RuntimeError("单位头字段缺失 " + key)
    staged_data = read(staged)
    si = indexes(staged_data)
    if si.keys() != ai.keys() | added:
        raise RuntimeError("临时图中的对象清单与计划不符")
    touched = {
        h for h, (s, t, i, j) in ai.items() if si[h][:2] != (s, t) or a[i:j] != raw(staged_data, si, h)
    }
    if touched != before.keys():
        raise RuntimeError(f"写入前后变化范围与计划不符 {sorted(touched ^ before.keys())[:5]}")
    expected = {h: raw(staged_data, si, h) for h in targets}
    del staged_data, si
    ref = read(control)
    ri = indexes(ref)
    if ri.keys() != ai.keys():
        raise RuntimeError("未编辑的格式往返已增减对象，停止交付")
    conversion = Counter()
    other = []
    for h, (s, t, i, j) in ai.items():
        if ri[h][:2] != (s, t):
            raise RuntimeError("原版往返改变了对象类型 " + h)
        old, back = a[i:j], raw(ref, ri, h)
        if old == back:
            continue
        if equivalent(old, back, t):
            conversion["numeric_or_default"] += 1
            continue
        # Report metadata which can be regenerated by DWG 2004. Never ignore
        # a changed graphic in the edited output relative to the control.
        allowed = {"BLOCK_RECORD": {280, 281}, "DIMSTYLE": {49}, "WIPEOUT": {310}}.get(t, set())
        if allowed and [p for p in fields(old) if p[0] not in allowed] == [
            p for p in fields(back) if p[0] not in allowed
        ]:
            conversion[t] += 1
        else:
            other.append((h, t))
    if other:
        raise RuntimeError(f"未编辑的格式往返有 {len(other)} 处待核对变化，停止交付 {other[:5]}")
    units = {key: header(a, key) for key in ("INSUNITS", "MEASUREMENT", "ACADVER")}
    del a
    b = read(actual)
    bi = indexes(b)
    if bi.keys() != ri.keys() | added:
        raise RuntimeError("回读的对象清单与计划不符")
    for key, v in units.items():
        if v != header(b, key) or v != header(ref, key):
            raise RuntimeError("回读后的图纸单位或版本发生变化")
    unplanned = []
    for h, (sec, t, start, stop) in bi.items():
        if h in targets:
            continue
        if ri[h][:2] != (sec, t) or not equivalent(raw(ref, ri, h), b[start:stop], t):
            unplanned.append((h, t))
    if unplanned:
        raise RuntimeError(f"回读有 {len(unplanned)} 处计划外变化，未发布 DWG {unplanned[:6]}")
    for h in targets:
        after = raw(b, bi, h)
        _, typ, *_ = bi[h]
        if h in before and bi[h][:2] != ai[h][:2]:
            raise RuntimeError("目标的类型或所属区段改变 " + h)
        if not equivalent(expected[h], after, typ):
            # Aligned TEXT and ATTRIB legitimately recalculate their insertion
            # point after the width of the text changes. Check the alignment
            # anchor and every other field, including the text value itself.
            def stable(rec):
                return [(k, v) for k, v in fields(rec) if k not in (10, 20, 30)]

            def align_anchor(rec):
                v = dict(fields(rec))
                return (
                    11 in v
                    and 21 in v
                    and (
                        int(v.get(72, b"0")) in (1, 2, 4)
                        or int(v.get(74 if typ == "ATTRIB" else 73, b"0")) != 0
                    )
                )

            if not (
                typ in ("TEXT", "ATTRIB")
                and h in before
                and before[h]["action"] == "text"
                and align_anchor(expected[h])
                and stable(expected[h]) == stable(after)
            ):
                raise RuntimeError(f"目标 {h} 的回读数据与预期不一致，停止交付")
    return dict(
        checked_handles=len(bi),
        sections=dict(Counter(x[0] for x in bi.values())),
        observed_changes=sorted(targets),
        unexpected=0,
        conversion_only=dict(conversion),
        units=int(units["INSUNITS"]),
        metric=int(units["MEASUREMENT"]),
    )
