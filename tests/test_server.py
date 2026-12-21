"""All objects are generated in pytest's temporary directory. No project files or model calls."""

import asyncio
import sys

import ezdxf
import pymupdf
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from cad_workbench.session import Refused, Session
from cad_workbench.workspace import digest


@pytest.fixture
def labels(tmp_path):
    path = tmp_path / "labels.dxf"
    doc = ezdxf.new("R2010", units=4)
    doc.layers.add("FROZEN_EDIT").lock()
    m = doc.modelspace()
    m.add_line((0, 0), (60, 0))
    for y in (10, 20):
        m.add_text("Draft", height=2).set_placement((1, y))
    m.add_text("Static", dxfattribs={"layer": "FROZEN_EDIT"}).set_placement((0, 30))
    doc.saveas(path)
    return path


def test_stdio(labels):
    async def run():
        original = digest(labels)
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", "-m", "cad_workbench", "--root", str(labels.parent), "--allow-save"],
        )
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
            await client.initialize()
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert len(tools) == 7 and not tools["save_copy"].annotations.readOnlyHint

            async def invoke(name, **args):
                response = await client.call_tool(name, args)
                assert not response.isError, response.content
                return response.structuredContent

            assert (await invoke("list_drawings"))["drawings"] == [labels.name]
            found = await invoke("find_text", drawing=labels.name, query="Draft")
            assert found["total"] == 2
            first = found["matches"][0]
            preview = await invoke(
                "preview_text",
                drawing=labels.name,
                version=found["version"],
                handle=first["handle"],
                old="Draft",
                new="Ready",
            )
            assert preview["summary"]["after"] == "Ready"
            assert not list(labels.parent.glob("cad-copy-*"))
            ticket = preview["plan_id"]
            for v in (False, "true"):
                result = await client.call_tool("save_copy", dict(plan_id=ticket, confirm=v))
                assert result.isError
            saved = await invoke("save_copy", plan_id=ticket, confirm=True)
            output = labels.parent / saved["output"]
            assert output.is_file() and output != labels and digest(output) == saved["sha256"]
            assert [e.dxf.text for e in ezdxf.readfile(output).modelspace().query("TEXT")] == [
                "Ready",
                "Draft",
                "Static",
            ]
            assert (await client.call_tool("save_copy", dict(plan_id=ticket, confirm=True))).isError
            rejected = await client.call_tool("find_text", dict(drawing="../labels.dxf", query="Draft"))
            assert rejected.isError and str(labels.parent) not in str(rejected.content)
            assert digest(labels) == original

    asyncio.run(run())


def test_preview_only(labels):
    from cad_workbench.server import create_server

    server = create_server(labels.parent)
    assert "save_copy" not in {t.name for t in asyncio.run(server.list_tools())}
    s = Session(labels.parent)
    assert "plan_id" not in s.pdf_plan(labels.name, [1])
    with pytest.raises(Refused):
        s.save("unknown", True)


def test_revision_and_replay(labels):
    s = Session(labels.parent, True)
    result = s.texts(labels.name, "Draft", "", 0, 1)
    handle = result["matches"][0]["handle"]
    plan = s.text_plan(labels.name, result["version"], handle, "Draft", "Proof", False)
    labels.write_bytes(labels.read_bytes() + b"\n")
    with pytest.raises(Refused, match="Stale"):
        s.save(plan["plan_id"], True)
    with pytest.raises(Refused, match="Stale"):
        s.text_plan(labels.name, result["version"], handle, "Draft", "Other", False)
    assert not list(labels.parent.glob("cad-copy-*"))


def test_locks_and_expiry(labels):
    s = Session(labels.parent, True)
    result = s.texts(labels.name, "Static", "", 0, 1)
    with pytest.raises(ValueError, match="锁定"):
        s.text_plan(
            labels.name, result["version"], result["matches"][0]["handle"], "Static", "Free", False
        )
    ticket = s.pdf_plan(labels.name, [1])["plan_id"]
    s.plans[ticket].expires = 0
    with pytest.raises(Refused, match="expired"):
        s.save(ticket, True)


def test_confinement(labels):
    s = Session(labels.parent, True)
    for name in (
        "../outside.dxf",
        "nested/file.dxf",
        r"..\hidden.dwg",
        "C:bad.dxf",
        ".hidden.dxf",
        "notes.md",
        str(labels.resolve()),
        "NUL:unsafe.dxf",
        "file.dxf:stream.dxf",
    ):
        with pytest.raises(Refused):
            s.source(name)
    target = labels.with_name("alias.dxf")
    target.hardlink_to(labels)
    with pytest.raises(Refused):
        s.source(target.name)
    target.unlink()
    try:
        target.symlink_to(labels)
    except OSError:
        return
    with pytest.raises(Refused):
        s.source(target.name)


def test_pdf(labels):
    s = Session(labels.parent, True)
    for pages in ([], [0], [2], [1, 1]):
        with pytest.raises(Refused):
            s.pdf_plan(labels.name, pages)
    p = s.pdf_plan(labels.name, [1])
    assert p["summary"]["fit_to_a3"]
    pdf = labels.parent / s.save(p["plan_id"], True)["output"]
    with pymupdf.open(pdf) as doc:
        assert len(doc) == 1 and doc[0].get_contents()


def test_synthetic_wall(tmp_path):
    # A topological unit test: two interrupted parallel edges, two jambs and a unit block.
    path = tmp_path / "unit.dxf"
    doc = ezdxf.new("R2010", units=4)
    for name in ("WALL", "WINDOW"):
        doc.layers.add(name)
    m = doc.modelspace()
    frame = doc.blocks.new("YCT-100-100-10000-10000-100")
    frame.add_lwpolyline([(0, 0), (10000, 0), (10000, 10000), (0, 10000)], close=True)
    m.add_blockref(frame.name, (0, 0))
    for y in (1000, 1200):
        for x0, x1 in ((500, 1500), (2500, 4000)):
            m.add_line((x0, y), (x1, y), dxfattribs={"layer": "WALL"})
    for x in (1500, 2500):
        m.add_line((x, 1000), (x, 1200), dxfattribs={"layer": "WALL"})
    symbol = doc.blocks.new("$WINLIB2D$UNIT")
    symbol.add_line((-0.5, 0), (0.5, 0))
    window = m.add_blockref(symbol.name, (2000, 1100), dxfattribs={"layer": "WINDOW", "xscale": 1000})
    doc.saveas(path)
    s = Session(tmp_path, True)
    result = s.walls(path.name, "", "", 0, 5)
    assert result["total"] == 1
    row = result["matches"][0]
    args = (path.name, result["version"], row["frame"], row["wall"])
    with pytest.raises(Refused):
        s.wall_plan(*args, "left", 50, False)
    plan = s.wall_plan(*args, "up", 50, False)
    assert plan["summary"]["windows"] == 1
    out = s.save(plan["plan_id"], True)
    check = ezdxf.readfile(tmp_path / out["output"])
    assert check.entitydb[window.dxf.handle].dxf.insert.y == 1150
    assert digest(path) == result["version"]
