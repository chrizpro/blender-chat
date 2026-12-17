# Connecting a model

Open the Chat panel and expand **Advanced**. Three settings decide where messages go:

- **Provider**: **Codex (OpenAI)** (default) or **Claude**.
- **Connection**: **Login (CLI)** (default) or **API key**.
- **Model** and **Effort**: these sit directly under the message box, not in Advanced.

## Codex with your ChatGPT login (default)

1. Install the Codex CLI so that `codex` runs in a terminal, for example `npm install -g @openai/codex`.
   See the [Codex CLI docs](https://github.com/openai/codex).
2. In the Chat panel, **Advanced > Log in...** opens a terminal running `codex login`, which opens your browser.
   Sign in with your ChatGPT account. Blender Chat notices when you are done.
3. **Check** confirms the login. The refresh button next to it reloads Codex's model list.

You can also just run `codex login` yourself in a terminal.

::: tip Model "Latest (auto)"
The default model follows Codex's live model list, refreshed in the background when Blender starts, so new models
show up without an add-on update. Choose a specific model to pin it, or **Custom...** to type any model ID.
:::

## Claude with your Claude login

1. Install [Claude Code](https://docs.anthropic.com/en/docs/claude-code) so that `claude` runs in a terminal.
2. Set **Provider** to **Claude**, keep **Connection** on **Login (CLI)**.
3. Click **Log in...** (runs `claude auth login`) and sign in in your browser.

Claude's subscription login only works through the `claude` CLI.

## API keys

Set **Connection** to **API key**, then click **API Keys...**. This opens the add-on's preferences, where you can
paste an **Anthropic API Key** or **OpenAI API Key**. Instead of typing a key you can set the environment variable
`ANTHROPIC_API_KEY` or `OPENAI_API_KEY` before starting Blender.

Keys are stored in your Blender user preferences, never in `.blend` files. API connections also need
[online access](./installation#allow-online-access-api-key-only).

## CLI not found?

If the panel shows **"Codex CLI not found"** (or Claude), Blender cannot see the program on your `PATH`. Click
**Set its path...** and point **codex CLI** / **claude CLI** at the executable. On Windows that is usually
`%APPDATA%\npm\codex.cmd`.

## Effort

**Effort** controls how hard the model thinks: Low, Medium (default), High, Extra High, Max, and Ultra (Codex only:
maximum reasoning with automatic task delegation; slowest and uses the most of your limits). If the chosen model
does not support a level, the nearest lower one is used and the panel says so.

For quick edits ("make it red", "move it up 2 m") Low or Medium is plenty. Use High or above for multi-step builds or
debugging a script.

## When your login expires

A check at startup shows a **Log in** banner before your first message fails. If a message does fail with a login
error, the answer shows **Log in** and **Retry**. After you sign in, Blender Chat resends the message automatically.
