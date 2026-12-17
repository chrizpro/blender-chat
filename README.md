# Blender Chat (v0.2.1)

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/chrizpro/blender-chat)](https://github.com/chrizpro/blender-chat/releases)
[![User guide](https://img.shields.io/badge/docs-user%20guide-green)](https://chrizpro.github.io/blender-chat/)

An AI chat panel for Blender 5.1+ that can inspect and edit the open scene.

**User guide: https://chrizpro.github.io/blender-chat/**

## Install
Blender > Edit > Preferences > Get Extensions > (v) > **Install from Disk...** > `dist/blender_chat-0.2.1.zip`.
Then open the 3D Viewport sidebar (N) > **Chat** tab.
No API key needed: the default is **Codex** over **Login (CLI)**, which uses your installed `codex` CLI and its ChatGPT
login. Claude (CLI or API key) is still available under Advanced. API keys are optional (Advanced > Transport > API key,
then **API Keys...**, or set `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`). API transport needs online access
(Preferences > System > Network).

## Fixed in 0.2.1
- **Chat lost when a file was saved after switching to Remember.** A chat started in Recap / No memory / Remember
  while open had no session id, and saving checked the mode of the last message instead of the current setting, so
  nothing was stored and reopening the file showed an empty chat. Saving in Remember mode now gives the chat an id
  before the write and stores the transcript.
- **Caret gap in the message box.** The caret is a plain `|`; the old box-drawing bar showed a space after each letter.
- **Fewer settings.** Advanced now holds only **Build With** (Plain scripts / Geometry Nodes; was "Build"),
  **Provider**, **Connection** (was "Transport"), the login buttons or **API Keys...**, **Ask Before Running** and
  **Send Images to Model**. Model and effort stay under the message box (Custom model ID appears there too). The
  other settings are partially deprecated (`prefs.HIDDEN_SETTINGS`): hidden, still honoured at their defaults, and reset
  to the defaults once on upgrade so an old value cannot act unseen. Some notes below mention them by name.
- **Scripts no longer flood the chat.** Every code block, script step and Run? card shows at most 8 lines
  (Advanced > Max Script Lines in Chat), then "+N more lines" and an **Open in Text Editor** button. The editor opens
  with line numbers, syntax colours and word wrap.
- **Readable while it works.** Messages the assistant writes during a turn were drawn dimmed; they are now full contrast.
- **Send Images to Model now covers your attachments**, not only tool screenshots. Off: the paperclip, drag and drop
  and Ctrl+V are disabled, and anything already queued is not sent (the chat says so).
- **Multi-line message box.** Blender text fields are single-line, so the panel now draws its own box: 6-12 rows,
  wrapped, with a caret. Click it to type; Enter sends, Shift+Enter starts a new line, Esc or a click elsewhere stops
  typing. Arrows, Home/End, Backspace/Delete, Ctrl+Backspace and Ctrl+V (text, or an image if the clipboard has no
  text) work. **Ctrl+A** selects everything (selected rows are highlighted); Backspace/Delete, typing or paste replace
  the selection. Shift+arrows / Shift+Home/End select, Ctrl+C / Ctrl+X copy and cut. While typing, keys stay in the box, so letters never trigger Blender shortcuts (Ctrl+S still saves).
- **History Turns Sent** (was "History Turns Kept") now works on Login (CLI): after that many turns the model starts a
  fresh session from a recap of them. It never removed turns from the panel; that is **Turns Kept in Panel**
  (now from 1).
- **Max Tool Steps per Message** now also applies on Login (CLI); **Max Output Tokens** now reaches the Claude CLI and
  is hidden for the Codex CLI, which has no such option; Claude API-only options are hidden on the CLI.
- **Max Tool Output Characters** cut output at twice the value; it now cuts at the value.
- Re-picking the provider that is already selected no longer resets your model.
- **Session Memory: new "No memory" mode.** "Fresh + recap" always sent a recap of the last 2 messages, so the model
  could still see recent chats; it is now named **Recap of last 2 messages**, and **No memory** sends nothing from
  earlier messages (only your message, the scene and project notes). Mode changes apply to the next message; no
  restart needed.
- Switching from No memory / Recap back to a Remember mode resumed a throwaway one-message model session; it now
  starts from the transcript.
- **Save As** to a new name: the copy on disk kept the original session id (the id was changed after Blender wrote the
  file), so reopening it forked again. Fixed; **Save Copy** now gives the copy its own session and leaves the open file's
  session alone.
- **File > New** no longer brings back the previous unsaved file's chat.
- Tests: `tests/session_bpy.py` covers every session feature with live Codex turns across a real Blender restart
  (56 checks).
- **Use MCP Server off now really turns the server's tools off**: they leave the Tools list and are no longer offered to
  the model (before, they stayed until Blender restarted). Switching back on reconnects. `start-blender-mcp.cmd` starts
  the Blender Lab server without `uv`; `tests/mcp_switch_bpy.py` checks the switch against a running server.
- **Run Scripts With: MCP server** only applies while Use MCP Server is on. Before, turning MCP off with that choice
  made every script fail; now scripts run in the add-on and the dropdown is greyed out with a note.
- Removed the Properties editor copy of the panel: Blender 5.x never displayed it.
- Tests: `tests/settings_bpy.py` checks the effect of every setting with real `bpy` (74 checks, no model usage);
  `tests/live_settings_bpy.py` checks images-off and History Turns Sent with live Codex turns.

## New in 0.2
- **Codex by default, latest model, any effort.** The model and effort pickers sit right under the message box.
  "Latest (auto)" follows Codex's live model list (refreshed in the background at startup, so new models appear
  without an update). Effort offers Low / Medium / High / Extra High / Max / Ultra; if the chosen model does not support
  a level, the nearest lower one is used and the panel says so. The chosen model is stored by id, so a catalog update
  never silently switches models.
- **Faster, leaner Codex turns.** Codex features Blender Chat never uses (apps, plugins, browser, its own shell...) are
  turned off per run: a turn dropped from ~45-95 s to ~17-28 s and the prompt shrank by ~20%. Toggle: Advanced >
  Lean Codex.
- **Login expired? One click.** A startup check shows a *Log in* banner before your first message fails. A failed
  message shows *Log in* and *Retry*; after you sign in, Blender Chat notices and resends the message automatically
  (Advanced > Resend After Login). A logged-out Codex now fails in seconds instead of retrying for a minute.
- **"Make it red" knows what "it" is.** Every message carries a few lines of scene context computed with the Blender API
  (no tool call, no screenshot): mode, active object, selection and what the assistant changed in recent messages.
  Each script run is fingerprinted before and after, so the assistant (and you, in a dim "Changed:" line under each
  answer) see exactly what was created, modified, renamed or deleted. Objects the assistant creates become the active
  selection, as when you add one yourself. If you click another object before your next message, that one wins.
- **Long chats stay fast.** When the model's context passes the Long Chat Limit (default 150k tokens, or 60% of the
  model's window), the next message starts a fresh model session seeded with a recap of the recent messages and scene
  changes. **Summarize Now** in the Session panel does it on demand. The panel keeps the last 100 turns (Advanced >
  Turns Kept in Panel); older ones move to an archive that **Transcript** still shows.
- **Default memory is per .blend** (Remember per .blend). "Fresh + recap" is the cheapest mode and still handles
  follow-ups like "make it red" through the recap and scene context.

## What it does
- Providers: Claude (Messages API, streaming, adaptive thinking, effort, prompt caching) and Codex/OpenAI (Responses API).
  Models come from `blender_chat/models.json`; pick **Custom...** to type any model ID.
- Transports: **Login (CLI)** (default) runs your `claude` / `codex` CLI headless with its own login. Blender tools reach it
  through a small local MCP server hosted by the add-on (127.0.0.1, random port, secret path), so the Approve/Reject card
  and main-thread execution stay inside Blender. Sessions persist via the CLI (`--resume` / `exec resume`), streamed text
  for Claude. Codex model "Account default" lets Codex pick what your ChatGPT login supports.
  Or **API key**: direct HTTPS to Anthropic / OpenAI.
- Tools (toggle per tool, with presets Chat only / Read-only / Standard / Full):
  - Local, run on Blender's main thread: `execute_script`, `get_objects_summary`, `get_object_detail_summary`,
    `get_screenshot_of_window`.
  - Optional MCP client (Streamable HTTP, e.g. the Blender Lab server: `uv run blender-mcp --transport http`,
    default `http://127.0.0.1:8000/`). Its other tools (file summaries, docs search, navigation, renders) appear in the
    list. Its `execute_blender_code*` tools are hidden; scripts run locally unless **Run Scripts With: MCP server**.
- If `execute_script` is off the chat is read-only (no copy/paste flow).
- Safety: Approve/Reject card before any tool that can modify the scene, one undo step per script, a small blocklist of
  destructive operators (`wm.quit_blender`, factory reset...). This is guard rails, not a sandbox.
- Conversation layout: each question and its answer is one **turn**. The panel shows one turn at a time, with
  previous / next / latest buttons and a menu listing every turn. Tool calls and intermediate messages fold into a
  "N steps" row once a turn finishes; long replies get Show more.
- Usage: subscription limits (5-hour and weekly) for Claude and Codex, filled in free after each turn (Claude's
  `rate_limit_event`, Codex's session files). Refresh buttons: Codex reads local files (free); Claude makes one tiny request.
- Code: Blender labels cannot color individual words, so code blocks are boxed with comment lines dimmed, and
  **Open in Text Editor** shows any script or code block in a Text Editor window with Blender's own syntax highlighting.
- Per-turn cost line under each answer: tokens in/out (cached share), time taken, and for Claude CLI the API-equivalent price
  (informational on a subscription). Free: it comes from data each turn already returns.
- Geometry Nodes: scripts get a preinstalled `gn` helper module (`gn.help()` lists its API): create groups with exposed inputs,
  add nodes by UI label, link sockets by name, tidy the layout, add the modifier, change inputs later, and verify with
  `gn.check(obj)` (real instance count, bounds, node warnings). Advanced > Build > **Geometry Nodes first** makes the
  assistant build every new shape as a node setup (even a simple ring); the default stays plain scripts.
  The Geometry Nodes editor only shows the *active* object, so after any turn that built something with nodes the add-on
  selects that object and adds a **Show** row (object and node group names); Show also switches to the Geometry Nodes workspace.
- Image attachments: the paperclip button next to the message box attaches images **from a file** (multi-select),
  **from the clipboard** (an image, or a copied image file path) or as a **screenshot of the Blender window**. Attachments
  appear as thumbnails with size and an estimated token cost (about width x height / 750) and can be removed before sending.
  Images are shrunk to a max size (Advanced > Image Max Size, default 1568 px) to keep tokens down. Only the current turn
  resends the pixels; older turns keep a text placeholder (the CLI session keeps its own history). Works on all four paths:
  Claude API, OpenAI API, Claude CLI (structured input) and Codex CLI (`-i`, also on resume).
- Drag and drop / paste: drop image files from the file explorer onto the Chat panel (Blender's file-handler system), or
  hover the panel and press **Ctrl+V** to attach the clipboard image (hover the panel background, not the text box,
  which keeps its normal text paste). The attach menu has the same paste action.
- Sessions: the conversation is tied to the .blend. The file stores only a random session id (a custom property on a
  Scene); the transcript, the Claude/Codex session ids and project notes live in your Blender config folder
  (`blender_chat/sessions/`), so sharing a .blend never leaks a chat. Reopen the file and the chat and the model's memory
  resume. Session > Session Memory: **Remember per .blend** (default), **Remember while Blender is open** (no files
  written) or **Fresh + recap** (a new model session each message, with a short recap and the scene context).
  Unsaved files stay temporary
  until saved; Save As to a new name forks the session instead of sharing it; an expired model session is replaced
  automatically with a short recap. New Session resets the model's memory; long chats are summarized automatically
  (see New in 0.2).
- Project notes: short durable notes (style, units, naming, things not to touch), shown to the model on every message,
  saved with the session, editable in Session > Project notes. The assistant adds them with the `remember` tool.
- Long replies: shown a page at a time (More / All / Show less), plus a button that opens the full reply in a Text Editor
  window; Session > Transcript opens the whole conversation there. The assistant is told to put anything past about 40
  lines (scripts, documents) in a Text datablock and reply with a summary.
- Documentation tools: `search_manual` and `read_doc_page` search and read Blender's **user manual** (menu paths, shortcuts,
  how features work) straight from the local docs folder, no server needed; `search_api_docs` covers the Python API
  reference for scripting and is off by default. The docs come from the Blender MCP extension's bundled files and are found
  automatically (or set Tools > Docs Folder). With manual search enabled the assistant answers how-to questions with the menu
  path and shortcut first, cites the manual page, and says so when the manual has no exact click path.
- Token controls: history turns kept, max tool output size, images sent only while unanswered, usage readout.

## Known gaps
- OpenAI API transport is not streamed; Codex CLI shows each message when complete; Stop cannot interrupt an in-flight OpenAI API request.
- Codex CLI still sends ~14k input tokens of its own per request (mostly cached), and its startup takes several seconds.
- Scene change tracking covers objects (transform, size, parent, visibility, materials, modifiers, mesh vertex count,
  light settings) and material base colors; edits deep inside node trees show up only through those.
- Claude's subscription login only works through the `claude` CLI; Codex is the recommended default.
- Undo: each script run is bracketed by undo checkpoints; Ctrl+Z behaviour not yet verified by hand.

## Tests
`python -I tests/test_offline.py` exercises the provider parsing, MCP client, agent loop, scene-change tracking,
recap/summary, retry and the Codex catalog with a stubbed `bpy`. The real-Blender paths were also smoke-tested with the
`bpy` 5.2 wheel, including live Codex turns (add a cube, "make it red", image color match, resumed sessions).


## License

Copyright (C) 2026 chrizpro and contributors.

Blender Chat is free software, licensed under the **GNU General Public License
v3.0 or later** — see [LICENSE](LICENSE). Parts of the tool design follow the
Blender Lab MCP add-on (GPL-3.0-or-later).

## Contributing & security

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for the
development setup and ground rules, and please follow the
[Code of Conduct](CODE_OF_CONDUCT.md). To report a security issue, do **not**
open a public issue; see [SECURITY.md](SECURITY.md).
