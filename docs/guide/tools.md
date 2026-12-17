# Tools

Tools are what let the assistant do things in Blender. Open **Tools** in the Chat panel to see and toggle them.
The full list is in the [Tool list reference](../reference/tools).

## Presets

| Preset | What is on |
| --- | --- |
| **Chat only** | Nothing. The assistant can only talk. |
| **Read-only** | Tools that only read (scene summaries, docs, notes). No scripts, no screenshots. |
| **Standard** (default) | Read-only scene, vision, docs and memory tools, plus `execute_script`. |
| **Full** | Everything, including every tool from an MCP server. |

You can switch individual tools on and off after picking a preset. Tools marked ⚠ can modify the scene.

::: info Without execute_script the chat is read-only
If `execute_script` is off, the assistant cannot change anything. It will describe what to do instead.
:::

## Built-in tools

These run inside Blender, on its main thread:

- **`execute_script`**: run a Python (`bpy`) script. This is how almost every change is made. Shows the
  [approval card](./safety) first.
- **`get_objects_summary`**: collections and objects, active object, mode, camera and selection.
- **`get_object_detail_summary`**: transforms, parent and children, modifiers, constraints, materials and mesh counts for
  one object.
- **`get_screenshot_of_window`**: a screenshot of the Blender window (costs many tokens).
- **`remember`**: save a [project note](./sessions#project-notes).

## Documentation

- **`search_manual`** and **`read_doc_page`** search and read Blender's **user manual** locally: menus, shortcuts, how
  features work. With these on, how-to answers start with the menu path and shortcut and cite the manual page. When the
  manual has no exact click path, the assistant says so rather than guessing.
- **`search_api_docs`** searches the Python API reference. Useful for scripting help; off by default.

The docs are read from a local folder. Blender Chat finds the copy that ships with the Blender MCP extension
automatically. The Tools panel shows **Docs found** or **Docs not found**; if not found, point **Docs Folder** at a
folder containing Blender's `manual/` and `api/` docs.

## MCP server tools (optional)

Blender Chat can also pick up tools from an MCP server, such as the Blender Lab MCP server: file summaries,
navigation, renders and more. See [Optional MCP server](../reference/mcp-server).

- **Use MCP Server** on/off. Off removes its tools from the list immediately.
- **MCP URL** (default `http://127.0.0.1:8000/`) and a status line such as "MCP connected: 9 tools", with a refresh
  button.
- **Run Scripts With**: **This add-on** (default) or **MCP server**. Only applies while Use MCP Server is on.
