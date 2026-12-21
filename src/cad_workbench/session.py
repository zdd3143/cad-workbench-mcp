"""A single local drawing inbox. No path, script, or patch from a model is executed."""

from __future__ import annotations

import os
import secrets
import shutil
import stat
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import dwg_edit, edit_catalog, wall_job
from .simple_model import Drawing, load
from .workspace import CONVERTER, WORK, digest

PLAN_TTL = 900
MAX_PLANS = 32
MAX_BYTES = 128 * 1024 * 1024


def quiet(_):
    pass


class Refused(ValueError):
    """Static, client-safe error without machine paths or drawing contents."""


def require(ok, message):
    if not ok:
        raise Refused(message)


@dataclass
class Plan:
    drawing: str
    version: str
    kind: str
    data: dict
    expires: float


class Session:
    def __init__(self, root: Path, writable=False):
        self.root = root.resolve(strict=True)
        require(
            self.root.is_dir() and self.root.parent != self.root,
            "Choose a dedicated drawing directory.",
        )
        self.writable = writable
        self.plans: dict[str, Plan] = {}

    def source(self, name):
        require(
            bool(name)
            and not name.startswith(".")
            and not any(c in name for c in ("/", "\\", ":", "\0"))
            and name.lower().endswith((".dxf", ".dwg"))
            and not Path(name).is_reserved(),
            "Provide one visible DXF or DWG filename, without directories.",
        )
        p = self.root / name
        try:
            st = p.lstat()
        except OSError:
            raise Refused("Drawing unavailable.") from None
        require(
            stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1
            and not getattr(st, "st_file_attributes", 0)
            & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN)
            and p.resolve().parent == self.root
            and st.st_size <= MAX_BYTES,
            "Use a regular local file under 128 MiB, without links.",
        )
        return p

    def files(self, offset, limit):
        names = []
        for item in self.root.iterdir():
            try:
                self.source(item.name)
            except Refused:
                continue
            names.append(item.name)
        return dict(
            drawings=sorted(names)[offset : offset + limit],
            total=len(names),
            can_save=self.writable,
            dwg_converter_configured=bool(CONVERTER),
        )

    @contextmanager
    def snapshot(self, name, version=None):
        src = self.source(name)
        if src.suffix.lower() == ".dwg":
            require(
                CONVERTER and Path(CONVERTER).is_absolute() and Path(CONVERTER).is_file(),
                "DWG needs an operator-configured CAD_ODA_CONVERTER. Alternatively, supply DXF.",
            )
        with tempfile.TemporaryDirectory(dir=WORK) as temp:
            local = Path(temp) / ("input" + src.suffix.lower())
            before = src.lstat()
            fd = os.open(src, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "rb") as source, local.open("xb") as dest:
                require(
                    os.path.samestat(before, os.fstat(source.fileno())),
                    "Drawing changed while opening.",
                )
                shutil.copyfileobj(source, dest)
            sha = digest(local)
            require(version is None or sha == version, "Stale revision. Search and preview again.")
            yield local, sha
            require(digest(self.source(name)) == sha, "Drawing changed. Search and preview again.")

    def remember(self, name, sha, kind, data, summary):
        response = dict(operation=kind, drawing=name, summary=summary, can_save=self.writable)
        if self.writable:
            now = time.monotonic()
            self.plans = {k: v for k, v in self.plans.items() if v.expires > now}
            if len(self.plans) >= MAX_PLANS:
                self.plans.pop(next(iter(self.plans)))
            ticket = secrets.token_urlsafe(24)
            self.plans[ticket] = Plan(name, sha, kind, data, now + PLAN_TTL)
            response.update(plan_id=ticket, expires_in_seconds=PLAN_TTL)
        return response

    def texts(self, name, query, layer, offset, limit):
        require(query.strip(), "Enter a nonempty text fragment.")
        with self.snapshot(name) as (src, sha):
            data = edit_catalog.catalog(src)
            rows = [
                r
                for r in data["rows"]
                if query.casefold() in r["text"].casefold() and (not layer or layer == r["layer"])
            ]
            matches = [
                dict(
                    handle=r["handle"],
                    kind=r["kind"],
                    layer=r["layer"][:128],
                    text=r["text"][:500],
                    truncated=len(r["text"]) > 500,
                    frames=r["frames"][:8],
                    x=round(r["x"], 3),
                    y=round(r["y"], 3),
                )
                for r in rows[offset : offset + limit]
            ]
        return dict(version=sha, matches=matches, total=len(rows))

    def text_plan(self, name, version, handle, old, new, fit_width):
        require(
            0 < len(old) <= 500 and 0 < len(new) <= 500 and old != new,
            "Use different nonempty text up to 500 characters.",
        )
        with self.snapshot(name, version) as (src, sha):
            data = edit_catalog.catalog(src)
            row = next((r for r in data["rows"] if r["handle"] == handle.upper()), None)
            require(row and row["text"] == old, "Handle or full original text does not match.")
            plan = edit_catalog.plan_rows(data, [row], old, new, fit_width=fit_width)
            warnings = []
            dwg_edit.change(src, plan["changes"], sha, src.parent, True, warnings.append)
            require(
                not any("压住" in w for w in warnings),
                "Possible text overlap. Shorten the text or try fit_width.",
            )
        return self.remember(
            name,
            sha,
            "text",
            plan,
            dict(handle=row["handle"], layer=row["layer"], before=old, after=new, fit_width=fit_width),
        )

    def walls(self, name, frame, tag, offset, limit):
        with self.snapshot(name) as (src, sha):
            catalog = wall_job.inventory(src, parent=None, progress=quiet)
            rows = [
                r
                for r in catalog["runs"]
                if (not frame or r["frame"] == frame.upper()) and (not tag or tag in r["tags"])
            ]
            matches = [
                {
                    k: v
                    for k, v in r.items()
                    if k
                    in (
                        "wall",
                        "frame",
                        "direction",
                        "thickness",
                        "length",
                        "doors",
                        "windows",
                        "start",
                        "end",
                        "center",
                    )
                }
                | {"tags": [t[:80] for t in r["tags"][:12]]}
                for r in rows[offset : offset + limit]
            ]
        return dict(version=sha, millimetres=catalog["mm"], matches=matches, total=len(rows))

    def wall_plan(self, name, version, frame, wall, direction, mm, details):
        with self.snapshot(name, version) as (src, sha):
            args = dict(
                frame=frame.upper(),
                seed=wall.upper(),
                amount=mm if direction in ("up", "right") else -mm,
                details=details,
                progress=quiet,
                expected_sha=sha,
            )
            html = wall_job.execute(src, **args, parent=src.parent)
            report = load(html.with_name("preview.json"))
            r = report["run"]
            require(
                (r["direction"] == "竖直") == (direction in ("right", "left")),
                "Choose a direction perpendicular to the wall.",
            )
            args.update(expected_plan=report["plan_id"])
            summary = dict(
                frame=r["frame"],
                wall=r["wall"],
                direction=direction,
                mm=mm,
                details=details,
                doors=r["doors"],
                windows=r["windows"],
                hatches=len(report["hatches"]),
                dimension_count=len(report["dimensions"]),
                dimensions=[
                    {"before": round(x["old"]), "after": x["display"]}
                    for x in report["dimensions"][:40]
                ],
                retained_count=len(report["pending"]),
                retained=report["pending"][:20],
            )
        return self.remember(name, sha, "wall", args, summary)

    def pdf_plan(self, name, pages):
        require(
            1 <= len(pages) <= 50 and min(pages) > 0 and len(set(pages)) == len(pages),
            "Request 1 to 50 unique, one-based pages.",
        )
        with self.snapshot(name) as (src, sha):
            book = Drawing(src, quiet)
            require(max(pages) <= len(book.frames), "Page outside the drawing.")
            require(
                book.free or book.model.units == 4, "Confirm millimetre units before scaled output."
            )
            info = dict(
                pages=pages,
                total=len(book.frames),
                fit_to_a3=book.free,
                paper_mm=[[book.frames[i - 1]["width"], book.frames[i - 1]["height"]] for i in pages],
            )
        return self.remember(name, sha, "pdf", dict(pages=pages), info)

    def save(self, plan_id, confirm):
        require(
            self.writable and confirm is True, "Saving requires write mode and explicit confirmation."
        )
        plan = self.plans.pop(plan_id, None)
        require(
            plan and time.monotonic() < plan.expires,
            "Unknown, expired or already used plan. Preview again.",
        )
        with tempfile.TemporaryDirectory(dir=WORK) as stage:
            out = Path(stage)
            with self.snapshot(plan.drawing, plan.version) as (src, sha):
                if plan.kind == "text":
                    result = dwg_edit.edit(src, plan.data["changes"], sha, parent=out)
                elif plan.kind == "wall":
                    html = wall_job.execute(src, **plan.data, apply=True, parent=out)
                    result = html.parent / load(html.with_name("verification.json"))["output"]
                else:
                    result = Drawing(src, quiet).publish(
                        [i - 1 for i in plan.data["pages"]], quiet, out
                    )
                expected = digest(result)
                if plan.kind != "pdf":
                    audit = load(result.with_name("verification.json"))
                    require(
                        audit["validation"]["unexpected"] == 0 and expected == audit["output_sha256"],
                        "Read-back verification failed.",
                    )
            # A new directory per copy. Neither client nor drawing chooses an output path.
            folder = Path(tempfile.mkdtemp(prefix="cad-copy-", dir=self.root))
            target = folder / (plan.kind + result.suffix)
            temp = folder / "pending.tmp"
            with result.open("rb") as incoming, temp.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
            require(
                digest(temp) == expected and digest(self.source(plan.drawing)) == plan.version,
                "Source or copy changed before publication.",
            )
            temp.rename(target)
            return dict(
                output=target.relative_to(self.root).as_posix(), sha256=expected, operation=plan.kind
            )
