# The Chat panel

The **Chat** tab in the 3D Viewport sidebar (<kbd>N</kbd>) has the conversation at the top and four sub-panels below:
**Usage**, **Session**, **Advanced** and **Tools**.

## Layout, top to bottom

| Part | What it does |
| --- | --- |
| **Turn navigator** | ◀ / ▶ step through turns, the middle button opens a menu of every turn, ⏭ jumps to the latest. |
| **Current turn** | Your message (**You**) and the answer (**Assistant**). |
| **Run ...? card** | Appears when the assistant wants to run something that can change the scene. **Run** or **Reject**. |
| **Status row** | "Working..." while a turn runs, with a **Stop** button. |
| **Attachments** | Thumbnails of images queued for the next message. |
| **Message box** | Where you type. |
| **Image** / **Send** | Attach an image; send the message. |
| **Token readout** | Tokens in / out for the session (cached share in brackets), and a 🗑 button that starts a new session. |
| **Model** / **Effort** | Which model answers and how hard it thinks. |

## Turns

A **turn** is one question and its answer. The panel shows one turn at a time so long chats stay readable. While the
assistant works on the latest turn you can browse older ones; a "Working on the latest turn - show it" link brings you
back.

Once a turn finishes, its tool calls and intermediate messages fold into an **N steps** row. Click it to expand them.

## Typing in the message box

Blender text fields are single-line, so the panel draws its own multi-line box. Click it to start typing.

| Keys | Action |
| --- | --- |
| <kbd>Enter</kbd> | Send |
| <kbd>Shift</kbd>+<kbd>Enter</kbd> | New line |
| <kbd>Esc</kbd> or click elsewhere | Stop typing |
| Arrows, <kbd>Home</kbd> / <kbd>End</kbd> | Move the caret |
| <kbd>Ctrl</kbd>+<kbd>Backspace</kbd> | Delete the previous word |
| <kbd>Ctrl</kbd>+<kbd>A</kbd> | Select everything |
| <kbd>Shift</kbd>+arrows, <kbd>Shift</kbd>+<kbd>Home</kbd> / <kbd>End</kbd> | Extend the selection |
| <kbd>Ctrl</kbd>+<kbd>C</kbd> / <kbd>Ctrl</kbd>+<kbd>X</kbd> / <kbd>Ctrl</kbd>+<kbd>V</kbd> | Copy / cut / paste (paste attaches an image if the clipboard holds no text) |

While you type, keys stay in the box, so letters never trigger Blender shortcuts. <kbd>Ctrl</kbd>+<kbd>S</kbd> still saves.

## Long replies and code

- Replies longer than about 30 lines show **More**, **All** and **Show less**, plus a button that opens the full reply in
  a Text Editor window.
- Code blocks and scripts show at most 8 lines, then "+N more lines" and **Open in Text Editor**. The editor opens with
  line numbers, syntax colours and word wrap.
- Comment lines in code are dimmed (Blender labels cannot colour individual words).
- The assistant is told to put anything longer than about 40 lines (big scripts, documents) into a Text datablock and
  reply with a summary.

## Under each answer

- **Changed:** what the turn's scripts created, modified, renamed or deleted.
- **Show** (after a Geometry Nodes build): selects the object and switches to the Geometry Nodes workspace.
  See [Geometry Nodes](./geometry-nodes).
- **Cost line**: tokens in / out, time taken, and for the Claude CLI the API-equivalent price
  (informational if you are on a subscription). See [Usage and cost](./usage).

## Stopping

**Stop** ends the current turn. On the OpenAI API connection a request that is already in flight cannot be
interrupted; the turn stops once it returns.
