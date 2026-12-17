# Changelog

## 0.2.1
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

## 0.2.0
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

