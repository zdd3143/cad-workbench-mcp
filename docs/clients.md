# Connect an MCP client

Install the package first. Use absolute paths on the machine running the stdio server. Create a dedicated folder outside the checkout, then add only trusted working copies. Never commit your local settings.

## Codex

Use the following entry in a trusted project's `.codex/config.toml`. The `codex mcp add` command is an alternative for user-level registration. Use one method per server name. This example enables saving and prompts for the write tool.

```toml
[mcp_servers.cad-workbench]
command = "/opt/cad-venv/bin/python"
args = ["-I", "-m", "cad_workbench", "--root", "/srv/cad-inbox", "--allow-save"]
startup_timeout_sec = 45
tool_timeout_sec = 360

[mcp_servers.cad-workbench.tools.save_copy]
approval_mode = "prompt"
```

Windows examples for the interpreter and drawing directory are `C:/cad-venv/Scripts/python.exe` and `C:/cad-inbox`. For DWG, install ODA File Converter separately and add its actual path.

```toml
[mcp_servers.cad-workbench.env]
CAD_ODA_CONVERTER = "C:/cad-tools/ODAFileConverter.exe"
```

Run `codex mcp get cad-workbench` from the project, then start a fresh session. Remove `--allow-save` for preview-only access. [Codex MCP guide](https://developers.openai.com/codex/mcp/)

## Claude Code

```sh
claude mcp add --transport stdio cad-workbench -- /opt/cad-venv/bin/python -I -m cad_workbench --root /srv/cad-inbox
claude mcp get cad-workbench
```

The command above is preview-only. Configure approvals in the client before adding `--allow-save`. [Claude Code MCP guide](https://code.claude.com/docs/en/mcp)

## Cursor-compatible JSON clients

Use the application's local MCP settings. Clients using `mcpServers` accept this form. [Configuration guide](https://cursor.com/docs/context/mcp)

```json
{
  "mcpServers": {
    "cad-workbench": {
      "command": "/opt/cad-venv/bin/python",
      "args": ["-I", "-m", "cad_workbench", "--root", "/srv/cad-inbox"]
    }
  }
}
```

## Visual Studio Code

Use the [VS Code MCP configuration](https://code.visualstudio.com/docs/copilot/reference/mcp-configuration) format in local MCP settings.

```json
{
  "servers": {
    "cad-workbench": {
      "type": "stdio",
      "command": "/opt/cad-venv/bin/python",
      "args": ["-I", "-m", "cad_workbench", "--root", "/srv/cad-inbox"]
    }
  }
}
```

Ask the client to call `list_drawings`. Preview-only servers return `can_save: false`. An empty file list is normal for a new folder. Large DWG round trips can take minutes. Extend the client's tool timeout when needed. A server restart discards pending plans.
