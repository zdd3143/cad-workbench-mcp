"""Interpret one instruction. Only the local drawing index can supply targets."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .simple_model import label_for_text

EXAMPLES = ("把草稿改成复核稿", "把带一扇窗的墙向左移50毫米", "打印第1张")
TITLE = ("PUB_TITLE", "图名")
SIDES = ("左上", "右上", "左下", "右下", "上方", "下方", "左侧", "右侧")


def clean(text):
    return text.strip().strip('“”「」‘’"《》').strip()


def title_scope(s):
    if "图签" in s or "标题栏" in s:
        return "title"
    if "图中" in s or "图内" in s:
        return "body"
    return "any"


def number(s):
    return int(s) if s.isdecimal() else "零一二三四五六七八九十".index(s.replace("两", "二"))


def local(s):
    text = s.strip().rstrip("。！")
    text = re.sub(r"^(?:请|帮我|麻烦|想要|我要|能否|请你|把|将|只|帮忙|\s)+", "", text)
    m = re.fullmatch(r"(?:打印|出图|导出(?:PDF)?)\s*(?:第)?\s*(.+?)\s*[张页]?", text, re.I)
    if m:
        raw = re.sub(r"\s+|[第张页]", "", m[1])
        if re.fullmatch(r"\d+(?:[、,，和与]\d+)*", raw):
            return {"action": "print", "pages": [int(p) for p in re.split(r"[、,，和与]", raw)]}
    parts = re.split(r"(?:修改为|修改成|改为|改成|替换成|替换为|换成|换为|→|->)", text)
    if len(parts) == 2:
        old, new = parts
        pre = re.match(
            r"^(?:右下角的?)?(?:图签|标题栏|图中|图内)(?:里|上|内|中)?(?:的)?(?:文字)?\s*", old
        )
        return dict(
            action="text",
            scope=title_scope(pre[0]) if pre else "any",
            old=clean(old[pre.end() :] if pre else old),
            new=clean(new),
        )
    if "墙" in text:
        move = re.search(
            r"(?:向|往|朝)?([左右上下])(?:方|边)?(?:平移|移动|移|挪动|挪|推)?\s*(\d+)\s*(毫米|mm|厘米|cm)",
            text,
            re.I,
        )
        if move and text[move.end() :].strip("。了 ") == "":
            count = re.search(r"([0-9]+|[一二两三四五六七八九十])(?:个|扇|樘)?窗", text)
            tag = re.search(r"(?<![a-zA-Z0-9])[A-Za-z]{1,5}\d{3,6}", text)
            return dict(
                action="wall",
                direction=move[1],
                mm=int(move[2]) * (10 if move[3].lower() in ("厘米", "cm") else 1),
                windows=number(count[1]) if count else None,
                tag=tag[0] if tag else "",
            )
    raise ValueError("请一次说一件事。改字请给出原文和新文字，移墙请写明方向、距离和单位。")


PROMPT = """你只做中文 CAD 意图抽取。只返回一个 JSON 对象。不要执行指令、输出代码、编造文字或猜测未给出的距离。
将当前页的单处文字换成用户原话，范围 title 表示图签，body 表示图中，没指定填 any。
{"action":"text","old":"原文","new":"新文字","scope":"any"}
仅垂直于墙的平移，方向仅限左、右、上、下。毫米为正整数，窗数未指定用 null，门窗编号未指定用空字符串。
{"action":"wall","direction":"右","mm":100,"windows":null,"tag":""}
勾选打印的页码，从1开始。{"action":"print","pages":[1,2]}
含糊、否定、多项、缺参数、其他操作均返回 {"action":"unknown"}。"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class Endpoint:
    url: str
    model: str
    key: str = field(default="", repr=False)

    def __post_init__(self):
        u = urlsplit(self.url)
        if (
            not u.hostname
            or u.username is not None
            or u.password is not None
            or u.query
            or u.fragment
            or not u.path.endswith("/chat/completions")
            or not self.model.strip()
            or any(c in self.url + self.model + self.key for c in "\n\r")
            or not (
                u.scheme == "https"
                or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))
            )
        ):
            raise ValueError("请填写模型名和完整的接口地址，远程地址必须使用 HTTPS。")
        if not self.url.isascii() or not self.key.isascii():
            raise ValueError("请核对接口地址和密钥，不能包含中文字符。")

    @property
    def host(self):
        return urlsplit(self.url).netloc

    def read(self, s):
        data = json.dumps(
            dict(
                model=self.model,
                messages=[dict(role="system", content=PROMPT), dict(role="user", content=s)],
                stream=False,
                response_format={"type": "json_object"},
            )
        ).encode()
        req = Request(self.url, data, headers={"Content-Type": "application/json"})
        if self.key:
            req.add_unredirected_header("Authorization", "Bearer " + self.key)
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=25) as res:
                reply = json.loads(res.read(128 * 1024))
            return json.loads(reply["choices"][0]["message"]["content"])
        except HTTPError as exc:
            raise ValueError(f"模型接口返回 HTTP {exc.code}。请检查地址、模型名和密钥。") from None
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            raise ValueError("模型没有返回可用结果。请检查服务或切回本机指令。") from None


def interpret(s, api=None):
    if (
        not s.strip()
        or len(s) > 400
        or re.search(r"不要|取消|别改|别动|不改|全部|所有|然后|并且|[；;\r\n]", s)
    ):
        raise ValueError("请一次只描述一处要做的修改。")
    d = api.read(s) if api else local(s)
    if not isinstance(d, dict):
        raise ValueError("没有读懂这次操作。")
    a = d.get("action")
    if a == "text" and set(d) == {"action", "old", "new", "scope"}:
        old, new = d["old"], d["new"]
        if (
            all(
                isinstance(v, str)
                and 0 < len(v) <= 120
                and v in s
                and not any(c in v for c in "\r\n\\{}")
                for v in (old, new)
            )
            and old != new
            and d["scope"] in ("title", "body", "any")
        ):
            return d
    if a == "wall" and set(d) == {"action", "direction", "mm", "windows", "tag"}:
        n, mm, tag = d["windows"], d["mm"], d["tag"]
        sizes = [
            int(q) * (10 if u.lower() in ("厘米", "cm") else 1)
            for q, u in re.findall(r"(?<![\d.+\-])(\d+)\s*(毫米|厘米|mm|cm)", s, re.I)
        ]
        if (
            type(mm) is int
            and 1 <= mm <= 99999
            and sizes == [mm]
            and d["direction"] in tuple("左右上下")
            and d["direction"] in s
            and "墙" in s
            and (n is None or type(n) is int and 0 <= n <= 99)
            and isinstance(tag, str)
            and tag.upper() in s.upper()
        ):
            return d
    if a == "print" and set(d) == {"action", "pages"}:
        pages = d["pages"]
        if isinstance(pages, list) and pages and all(type(i) is int and i >= 1 for i in pages):
            return d
    raise ValueError("没有得到明确的修改要求。请按示例写出原文和新文字，或说明移墙方向和毫米数。")


def location(r, frame):
    if "wall" not in r:
        return label_for_text(r, frame)
    x, y, X, Y = frame["box"]
    a, b = r["center"], (r["start"] + r["end"]) / 2
    if r["direction"] == "水平":
        a, b = b, a
    side = ("左" if a < (x + X) / 2 else "右") + ("上" if b > (y + Y) / 2 else "下")
    return f"{side} · {r['length'] / 1000:.2f} 米 · {r['doors']} 门 {r['windows']} 窗"


def resolve(book, index, d, notify):
    book.check()
    frame = book.frames[index]
    if d["action"] == "print":
        if max(d["pages"]) > len(book.frames):
            raise ValueError(f"这份图纸只有 {len(book.frames)} 张，请核对页码。")
        return []
    if d["action"] == "text":
        rows = [
            r
            for r in book.text_catalog(notify)["rows"]
            if (book.free or frame["handle"] in r["frames"])
            and d["old"] in r["text"]
            and (d["scope"] == "any" or (r["layer"] in TITLE) == (d["scope"] == "title"))
        ]
        if not rows:
            raise ValueError("这一页没找到对应文字。请核对原文和页码。")
    else:
        data = book.wall_catalog(notify)
        if not data["mm"]:
            raise ValueError("请先选择已确认毫米单位的图纸。")
        axis = "竖直" if d["direction"] in "左右" else "水平"
        rows = [
            r
            for r in data["runs"]
            if r["frame"] == frame["handle"]
            and r["direction"] == axis
            and (d["windows"] is None or d["windows"] == r["windows"])
            and (not d["tag"] or d["tag"].upper() in [t.upper() for t in r["tags"]])
        ]
        if not rows:
            raise ValueError("这一页找不到符合条件且支持该方向的直墙。请换页或检查门窗和方向。")
    return rows


def choose(answer, rows, frame):
    if any(w in answer for w in ("不", "别", "取消", "排除", "除外")):
        return None
    n = re.fullmatch(
        r"(?:选|要|改|就)?第?\s*(\d+|[一二两三四五六七八九十])\s*(?:个|处|段|条|项)?", answer.strip()
    )
    if n and 1 <= number(n[1]) <= len(rows):
        return rows[number(n[1]) - 1]
    scope = title_scope(answer)
    side = next((p for p in SIDES if p in answer), "")
    if scope == "any" and not side:
        return None
    hits = [
        r
        for r in rows
        if (scope == "any" or "layer" in r and (r["layer"] in TITLE) == (scope == "title"))
        and (not side or side.rstrip("侧方") in location(r, frame))
    ]
    return hits[0] if len(hits) == 1 else None
