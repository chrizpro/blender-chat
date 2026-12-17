# Privacy and data

## What is sent to the model provider

Each message sends, to the provider you chose (OpenAI or Anthropic, through the CLI or the API):

- your message and any attached images,
- your project notes,
- a few lines of scene context (mode, active object, selection, recent changes),
- the conversation history or a recap, depending on [Session Memory](../guide/sessions#session-memory-modes),
- the results of tools the assistant calls (scene summaries, screenshots, script output, manual pages).

Your provider's own terms apply to that data.

## What is stored, and where

| Data | Where |
| --- | --- |
| Session id | A custom property (`blender_chat_session`) on a Scene in the `.blend`. Random, nothing else. |
| Transcript, project notes, CLI session ids, archive | `<Blender config>/blender_chat/sessions/` |
| API keys, CLI paths, settings | Your Blender user preferences |
| Temporary screenshots | Your system temp folder |

Because the `.blend` holds only the id, **sharing a .blend never shares your chat**. "Remember while Blender is open"
writes nothing to disk.

`<Blender config>` is for example `%APPDATA%\Blender Foundation\Blender\5.1\config` on Windows,
`~/Library/Application Support/Blender/5.1/config` on macOS and `~/.config/blender/5.1/config` on Linux.

## Network

- **Login (CLI)**: the CLI talks to its provider. The add-on also opens a local-only server on 127.0.0.1 so the CLI
  can call Blender's tools.
- **API key**: HTTPS to `api.anthropic.com` or `api.openai.com`.
- **MCP server**: whatever URL you configure (default `127.0.0.1:8000`).
