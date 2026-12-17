# Tool list

✅ = on in the **Standard** preset. ⚠ = can modify the scene (shows the approval card).

## Built in

| Tool | Category | Standard | Description |
| --- | --- | --- | --- |
| `execute_script` ⚠ | Run code | ✅ | Run Python (`bpy`) in the open session. Returns a `result` dict and the list of scene changes. The `gn` helper module is preinstalled. |
| `get_objects_summary` | Inspect scene | ✅ | Tree of collections and objects, plus active object, mode, camera and selection. |
| `get_object_detail_summary` | Inspect scene | ✅ | Transforms, parent/children, modifiers, constraints, materials and mesh counts for one object. |
| `get_screenshot_of_window` | Vision | ✅ | Screenshot of the Blender window (128-2048 px, default 768). |
| `search_manual` | Docs | ✅ | Search Blender's user manual. |
| `read_doc_page` | Docs | ✅ | Read a page found by a search, in chunks. |
| `search_api_docs` | Docs for scripting | | Search the Python API reference. |
| `remember` | Memory | ✅ | Save a project note. |

## From an MCP server

When [Use MCP Server](./mcp-server) is on and connected, the server's tools are added under their own categories
(Inspect file, Navigate UI, Other...). Read-only scene, vision and docs tools are on in Standard; the rest only in Full
(or Read-only, if they only read). You can also switch them on one by one. Two kinds are left out:
the server's `execute_blender_code*` tools (scripts run through `execute_script`; see **Run Scripts With**) and tools
the add-on already provides, such as the server's manual search.
