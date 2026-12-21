"""Local staging area and optional DWG conversion."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

# Temporary indices, conversion intermediates and plans stay local to this process.
_session = tempfile.TemporaryDirectory(prefix="cad-workbench-")
WORK = Path(_session.name)
ROOT = Path.cwd()
OUT = Path.home() / "CAD-Workbench"
CONVERTER = os.environ.get("CAD_ODA_CONVERTER")
DWG_VERSIONS = {
    "2004": "AC1018",
    "2007": "AC1021",
    "2010": "AC1024",
    "2013": "AC1027",
    "2018": "AC1032",
}


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fresh(label: str, parent: Path = OUT) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    return Path(
        tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-") + label + "-", dir=parent)
    )


def file_check(src: Path) -> Path:
    src = src.resolve(strict=True)
    if not src.is_file() or src.suffix.lower() not in {".dwg", ".dxf"}:
        raise ValueError("请选择 DWG 或 DXF 文件")
    return src


def convert(src: Path, fmt: str, year: str = "2018", parent: Path = OUT) -> Path:
    """Use separate source/destination folders. Never expose sibling DWGs to a wildcard."""
    src = file_check(src)
    if fmt not in ("dxf", "dwg") or year not in DWG_VERSIONS:
        raise ValueError("不支持的转换格式")
    if fmt == "dxf" and year == "2004":
        raise ValueError("中文 DXF 请用 2007 或更高版本")
    source_hash = digest(src)
    job = fresh(fmt, parent)
    if not CONVERTER or not Path(CONVERTER).is_absolute() or not Path(CONVERTER).is_file():
        raise ValueError(
            "DWG requires CAD_ODA_CONVERTER set to an absolute path to ODA File Converter."
        )
    with tempfile.TemporaryDirectory(dir=WORK) as td:
        inp, out = Path(td) / "input", Path(td) / "output"
        inp.mkdir()
        out.mkdir()
        staged = inp / ("drawing" + src.suffix.lower())
        shutil.copyfile(src, staged)
        if digest(staged) != source_hash:
            raise RuntimeError("输入图纸正在更改")
        exe = Path(CONVERTER)
        startup = {}
        if os.name == "nt":
            startup["startupinfo"] = subprocess.STARTUPINFO(
                dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE
            )
        run = subprocess.run(
            [
                str(CONVERTER),
                str(inp),
                str(out),
                "ACAD" + year,
                fmt.upper(),
                "0",
                "0",
                "*" + staged.suffix,
            ],
            cwd=exe.parent,
            capture_output=True,
            timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            **startup,
        )
        files = list(out.glob("*." + fmt))
        logs = [p for p in out.rglob("*") if p.is_file() and p not in files]
        for n, p in enumerate(logs):
            shutil.copyfile(p, job / f"oda-{n}.log")
        if run.returncode or len(files) != 1 or files[0].stat().st_size < 256:
            raise RuntimeError(f"ODA 转换失败，退出码 {run.returncode}。请检查图纸和 {job} 下的日志。")
        with files[0].open("rb") as f:
            data = f.read(2048)
            f.seek(-128, 2)
            tail = f.read()
        version = DWG_VERSIONS[year].encode()
        if fmt == "dwg" and not data.startswith(version):
            raise RuntimeError("生成的 DWG 文件版本与指定版本不一致")
        if fmt == "dxf" and (
            version not in data or b"SECTION" not in data or not tail.rstrip().endswith(b"EOF")
        ):
            raise RuntimeError("DXF 文件不完整或版本不一致")
        if digest(src) != source_hash:
            raise RuntimeError("源图已变化，请重新操作")
        dst = job / (src.stem + "." + fmt)
        shutil.copyfile(files[0], dst)
    return dst
