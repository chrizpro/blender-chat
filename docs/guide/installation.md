# Installation

## Requirements

- **Blender 5.1 or later** (Windows, macOS or Linux).
- One way to reach a model, see [Connecting a model](./connecting). The default needs the
  [Codex CLI](https://github.com/openai/codex) and a ChatGPT account.

## Install the add-on

1. Download `blender_chat-<version>.zip` from the
   [Releases page](https://github.com/chrizpro/blender-chat/releases). Do not unzip it.
2. In Blender, open **Edit > Preferences > Get Extensions**.
3. Click the **⌄** menu in the top right and choose **Install from Disk...**
4. Select the zip file.
5. Close Preferences. In the 3D Viewport press <kbd>N</kbd> to open the sidebar and click the **Chat** tab.

::: tip Building the zip yourself
If you cloned the repository, the add-on is the `blender_chat/` folder. Build a zip with
`blender --command extension build --source-dir blender_chat --output-dir dist` and install it as above. See [Development and tests](../reference/development).
:::

## Allow online access (API key only)

Blender blocks network access for extensions until you allow it. If you use an **API key** connection, enable
**Edit > Preferences > System > Network > Allow Online Access**. The default **Login (CLI)** connection runs the CLI as
a separate program and works either way, but the optional [MCP server](../reference/mcp-server) also needs online
access.

## Update

Install the newer zip the same way; Blender replaces the old version. Your settings, chats and project notes are kept
(they live in your Blender config folder, not in the add-on).

## Uninstall

**Edit > Preferences > Add-ons**, find **Blender Chat**, open the ⌄ menu and choose **Uninstall**. Saved chats stay in
`<Blender config>/blender_chat/sessions/` until you delete that folder. See [Privacy and data](../reference/privacy).
