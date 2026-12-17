# Safety

The assistant runs real Python inside your Blender session. Blender Chat adds guard rails, but **it is not a sandbox**.
Save your work and keep backups as you would with any script.

## Approve / Reject

With **Advanced > Ask Before Running** on (the default), any tool that can modify the scene shows a card first:

> **Run execute_script?**
> *(the first lines of the script, with Open in Text Editor for the rest)*
> **Run** · **Reject**

Read-only tools (summaries, docs, notes) run without asking. Turning Ask Before Running off makes the assistant faster
but lets it change the scene without confirmation.

## Undo

Each script run is one undo step, so <kbd>Ctrl</kbd>+<kbd>Z</kbd> reverts it.

## Blocked operations

Generated scripts cannot call:

- `wm.quit_blender`: quits Blender
- `wm.read_factory_settings`: resets preferences and the startup file
- `wm.read_factory_userpref`, `wm.read_userpref`: reset or reload preferences
- `sys.exit()`

## What the assistant can see

Only what tools return and what you send: your messages, attached images, project notes, and a few lines of scene
context (mode, active object, selection, recent changes). The built-in tools only read the open scene and the local Blender docs, but a
script **can** read or write files, which is another reason to read the approval card. Tools from an
[MCP server](../reference/mcp-server) can do whatever that server offers. See [Privacy and data](../reference/privacy).

## Read-only mode

Pick the **Read-only** or **Chat only** tool preset, or switch off `execute_script`, and the assistant cannot change
anything.
