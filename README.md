# CAD Workbench MCP

[简体中文](README.zh-CN.md) · [Connect a client](docs/clients.md) · [Tools](docs/tools.md) · [Privacy](SECURITY.md)

Ask your coding assistant to find a label, move a wall with its openings, or prepare a PDF. CAD Workbench runs a local [Model Context Protocol](https://modelcontextprotocol.io/) server. It searches your drawing, previews a specific change, and can write a verified copy if you enable saving. There is also a Chinese desktop app for visual review.

**Try this with a drawing you own**

> Find every label containing “Draft”. Show the layer and position of each match. Ask me which one to change to “Reviewed”. Preview that edit and wait for my approval.

The model chooses tools. The local CAD engine checks the selected object, the original text, layer locks and the source revision. If you change the drawing between preview and save, the old plan is rejected.

## Start with a dedicated folder

Install Python 3.12 or newer. In a checkout of this repository, create an environment and install the package. No model key is needed by the MCP server.

```sh
python -m venv .venv
# macOS / Linux
.venv/bin/python -m pip install .
# Windows PowerShell
.\.venv\Scripts\python.exe -m pip install .
```

Create an empty folder **outside the checkout**. Put a working copy of a trusted drawing in it. Use absolute paths to the installed interpreter and that folder. For example, in PowerShell run the following from the checkout after creating the folder.

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$inbox = (Resolve-Path ..\cad-inbox).Path
codex mcp add cad-workbench -- $python -I -m cad_workbench --root $inbox
codex mcp get cad-workbench
```

Start a new client session and ask it to list drawings. Only files directly inside the inbox are eligible. The default configuration exposes search and preview tools. To enable output, append `--allow-save` to the **server arguments** when configuring the client. Use client-side approval for `save_copy`. See [other clients and write mode](docs/clients.md).

## What works

| Task | Scope |
| --- | --- |
| Search and replace text | Model-space TEXT, supported MTEXT and ATTRIB. One exact handle and full original string per change. |
| Move a straight wall | Paired wall faces, supported opening blocks and jambs in a recognized millimetre frame. Reports affected openings, supported associative hatches and dimensions, plus items left in place. |
| Prepare a PDF | Select numbered YCT model-space frames or fit an unframed model to A3. No physical print jobs. |
| Verify a copy | Compare CAD records, check a DWG conversion against a control round trip, and remeasure supported wall edits. PDF output is checked for page count and visible content. |

Use standard ASCII DXF from R2007 onward for the edit engine. DWG on Windows requires a **separately installed** [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter). Set `CAD_ODA_CONVERTER` to the absolute executable path in the server environment. No drawings, fonts, CAD executables or API keys are bundled.

This is a 2D drafting tool. Wall recognition depends on specific layer and block conventions. It does not infer structural intent, update other views, or guarantee that adjacent objects remain clear. Check geometry, annotations, font substitutions and print scales in your CAD application before use.

## Optional desktop tools

Install `python -m pip install ".[desktop]"` inside the activated environment. Run `cad-workbench` for a visual workflow or `cad-workbench-chat` for a Chinese instruction box. Use **打开图纸** to select your own drawing. Desktop output goes to `~/CAD-Workbench`. Local instructions work offline. The optional model dialog sends the instruction text to the endpoint you choose for that session. The MCP server never uses this dialog or its credentials.

## Privacy and development

The server uses stdio. Tool results can include filenames, matched text and coordinates. Your client may send them to its model provider. Use an isolated inbox, trusted files, and a client whose data policies fit the project. [Read the boundaries](SECURITY.md) before enabling writes.

See [contributing and tests](CONTRIBUTING.md). Tests create temporary primitives from scratch. The project uses [ezdxf](https://github.com/mozman/ezdxf), [Shapely](https://github.com/shapely/shapely), [NetworkX](https://github.com/networkx/networkx), [Kiwi](https://github.com/nucleic/kiwi), [PyMuPDF](https://github.com/pymupdf/PyMuPDF) and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

Released under [AGPL-3.0-only](LICENSE). Dependencies and independently installed software retain their own licenses.
