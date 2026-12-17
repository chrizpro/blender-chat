# Settings

Most settings live in the Chat panel. API keys and CLI paths are in the add-on's preferences
(**Edit > Preferences > Add-ons > Blender Chat**, or **Advanced > API Keys...**).

## Under the message box

| Setting | Default | Description |
| --- | --- | --- |
| **Model** | Latest (auto) for Codex | Which model answers. **Custom...** shows a field for any model ID. Stored by ID, so a catalog update never silently switches models. |
| **Effort** | Medium | Low, Medium, High, Extra High, Max, Ultra (Codex only). Falls back to the nearest supported level. |

## Advanced

| Setting | Default | Description |
| --- | --- | --- |
| **Build With** | Plain scripts | **Geometry Nodes** makes the assistant build every new shape as a node setup. |
| **Provider** | Codex (OpenAI) | Codex (OpenAI) or Claude. |
| **Connection** | Login (CLI) | **Login (CLI)** uses your installed CLI and its login; **API key** calls the HTTPS API directly. |
| **Log in... / Check** | | CLI only: start the CLI login, check its status. The refresh icon reloads Codex's model list. |
| **API Keys...** | | API key only: opens the add-on preferences. |
| **Ask Before Running** | On | Approve / Reject card before tools that can modify the scene. |
| **Send Images to Model** | On | Off disables attachments and replaces tool screenshots with a note. |

## Session

| Setting | Default | Description |
| --- | --- | --- |
| **Session Memory** | Remember per .blend | See [Sessions and memory](../guide/sessions#session-memory-modes). |
| **Summarize Now** | | Next message starts from a summary. |
| **New Session** / **Transcript** | | Clear the conversation (notes kept) / open it in the Text Editor. |
| **Project notes** | | Durable notes sent with every message. |

## Tools

| Setting | Default | Description |
| --- | --- | --- |
| **Presets** | Standard | Chat only, Read-only, Standard, Full. |
| **Use MCP Server** | On | Discover extra tools from an MCP server. |
| **MCP URL** | `http://127.0.0.1:8000/` | The server's Streamable HTTP endpoint. |
| **Run Scripts With** | This add-on | Or **MCP server** (its `execute_blender_code` tool). Only applies while Use MCP Server is on. |
| **Docs Folder** | auto | Folder with Blender's `manual/` and `api/` docs. Empty finds the Blender MCP extension's copy. |
| **Per-tool toggles** | per preset | ⚠ marks tools that can modify the scene. |

## Add-on preferences

| Setting | Description |
| --- | --- |
| **Anthropic API Key** / **OpenAI API Key** | Stored in your Blender user preferences, not in `.blend` files. Empty falls back to `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`. |
| **claude CLI** / **codex CLI** | Path to the executable. Empty finds it on `PATH`. |

## Fixed defaults

Since 0.2.1 these are no longer shown, to keep the panel short. They still apply at these values:

| Setting | Value |
| --- | --- |
| Max Output Tokens | 16000 (Claude) |
| Adaptive Thinking, Prompt Caching (Claude) | On |
| Image Max Size | 1568 px |
| Max Images per Message | 4 |
| Collapse Steps | On |
| Max Lines per Message | 30 |
| Max Script Lines in Chat | 8 |
| Max Tool Steps per Message | 12 |
| History Turns Sent | 20 |
| Max Tool Output Characters | 8000 |
| Send Scene Context | On |
| Auto-Summarize Long Chats | On, at 150k tokens or 60% of the model's window |
| Turns Kept in Panel | 100 |
| Resend After Login | On |
| Lean Codex | On |
