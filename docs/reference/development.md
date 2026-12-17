# Development and tests

The add-on is the `blender_chat/` folder in the [repository](https://github.com/chrizpro/blender-chat).

## Layout

| Path | Purpose |
| --- | --- |
| `blender_chat/ui.py` | Panels, operators, the message box |
| `blender_chat/chat_state.py` | Conversation state and the agent loop |
| `blender_chat/prefs.py` | Preferences and settings snapshot for worker threads |
| `blender_chat/sessions.py`, `session_glue.py` | Per-.blend session storage |
| `blender_chat/scene_context.py` | Scene context and before/after fingerprints |
| `blender_chat/providers/` | Claude and OpenAI APIs, the `claude` / `codex` CLIs, login and usage |
| `blender_chat/tools/` | Built-in tools, docs search, `gn` helper, MCP client and the local MCP bridge |
| `blender_chat/models.json` | Model catalog |
| `docs/` | This site (VitePress) |

## Building the zip

Blender's extension builder makes the zip (with `blender_manifest.toml` at its root):

```sh
blender --command extension build --source-dir blender_chat --output-dir dist
```

or zip the *contents* of `blender_chat/` by hand. Install it with **Install from Disk...**.

## Tests

```sh
python -I tests/test_offline.py
```

Offline tests with a stubbed `bpy`: provider parsing, the MCP client, the agent loop, scene-change tracking,
recap and summary, retry and the Codex catalog.

The `tests/*_bpy.py` scripts check the real Blender paths with the `bpy` wheel: every setting (`settings_bpy.py`),
sessions across a Blender restart with live Codex turns (`session_bpy.py`), the MCP switch (`mcp_switch_bpy.py`) and
more. The live ones use your Codex login.

## Working on these docs

```sh
cd docs
npm install
npm run dev      # http://localhost:5173/blender-chat/
npm run build    # output in docs/.vitepress/dist
```

Pushing changes under `docs/` to `develop` publishes the site through GitHub Actions.

## License

GPL-3.0-or-later. Parts of the tool design follow the Blender Lab MCP add-on (GPL-3.0-or-later).
