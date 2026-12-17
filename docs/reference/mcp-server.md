# Optional MCP server

Blender Chat works without any server. Optionally it can connect to an
[MCP](https://modelcontextprotocol.io) server over **Streamable HTTP** and offer that server's tools to the model.
The intended one is the **Blender Lab MCP server**, which adds tools such as file summaries, documentation search,
UI navigation and renders.

## Setup

1. Install the Blender MCP add-on in Blender and enable it (it listens on port 9876).
2. Start the server over HTTP:

   ```sh
   uv run blender-mcp --transport http
   ```

   On Windows, if the server was installed by Claude Desktop's Blender extension, the repository's
   `start-blender-mcp.cmd` starts it with that environment, no `uv` needed.
3. In Blender, enable **Edit > Preferences > System > Network > Allow Online Access**.
4. In the Chat panel, **Tools > Use MCP Server** on, **MCP URL** `http://127.0.0.1:8000/`, then click refresh.
   The status should read "MCP connected: N tools".

## Running scripts on the server

**Tools > Run Scripts With** chooses where `execute_script` runs:

- **This add-on (main thread)** (default): directly inside Blender, with scene-change tracking and the undo step.
- **MCP server**: sent to the server's `execute_blender_code` tool.

This only applies while Use MCP Server is on. Turning MCP off makes scripts run in the add-on.

## How the CLI reaches Blender's tools

With a **Login (CLI)** connection, the `codex` or `claude` CLI is a separate program. Blender Chat gives it the Blender
tools through a small local MCP server of its own (127.0.0.1, random port, secret path) so that the approval card and
main-thread execution stay inside Blender. You don't need to set anything up for this.
