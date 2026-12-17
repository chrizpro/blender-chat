# Troubleshooting

## "Codex CLI not found" / "Claude CLI not found"

Blender cannot find the program on your `PATH`. Check that `codex` (or `claude`) runs in a terminal, then click
**Set its path...** and point the **codex CLI** / **claude CLI** preference at the executable. On Windows, npm installs
it as `%APPDATA%\npm\codex.cmd`.

## "Not logged in (or login expired)"

Click **Log in** and finish signing in in your browser; the message is resent automatically. Or run `codex login`
(or `claude auth login`) in a terminal and click the refresh button.

## Nothing happens with an API key

- **Edit > Preferences > System > Network > Allow Online Access** must be on.
- Check the key in **Advanced > API Keys...**, or the `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` environment variable
  (set before Blender starts).

## The first message is slow

The CLI takes several seconds to start, and Codex adds its own instructions to each request. A typical Codex turn
takes around 15-30 seconds. Lower **Effort** for faster answers.

## The assistant changed the wrong object

Scene context uses the **active object and selection** at the moment you send. Select what you mean, then send. If it
still guesses wrong, name the object: "make *Cube.001* red".

## A script failed

The error goes back to the assistant, which usually fixes and retries it. If it keeps failing, ask it to explain the
error, or open the script with **Open in Text Editor** and run it yourself.

## "Docs not found"

The manual tools need Blender's docs on disk. Install the Blender MCP extension (which ships them) or set
**Tools > Docs Folder** to a folder containing `manual/` and `api/`.

## "MCP not reachable"

The MCP server isn't running at the URL shown, or **Allow Online Access** is off. Start the server
([Optional MCP server](../reference/mcp-server)), then click the refresh button, or turn **Use MCP Server** off if you
don't need it.

## The chat disappeared after reopening a file

- Was **Session Memory** set to **Remember per .blend** when you saved? Other modes don't resume.
- Unsaved files are temporary. Save before closing.
- **Save As** creates a copy of the chat for the new file; the old file keeps its own.

## Still stuck?

[Open an issue](https://github.com/chrizpro/blender-chat/issues) with your Blender version, provider, connection and
the message from the panel or Blender's system console (**Window > Toggle System Console** on Windows).
