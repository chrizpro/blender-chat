# Sessions and memory

A **session** is one conversation: its transcript, the model's own memory of it, and your project notes.

## Session Memory modes

Choose in **Session > Session Memory**. Changes apply to your next message; no restart needed.

| Mode | What the model remembers | Saved to disk |
| --- | --- | --- |
| **Remember per .blend** (default) | The whole conversation for this file. Reopen the `.blend` and it picks up where you left off. | Yes, once the file is saved |
| **Remember while Blender is open** | The conversation until Blender closes. | No |
| **Recap of last 2 messages** | A new model session each message, plus a short recap of your last 2 messages and recent scene changes. Cheapest way to keep follow-ups like "make it red" working. | Yes |
| **No memory** | Nothing from earlier messages. Only your message, the scene and your project notes. | Yes |

The Session panel shows which applies to the open file, e.g. "Saved with this .blend" or "Temporary until you save the
.blend".

## How sessions follow your files

- **Unsaved file**: the chat is temporary until you save.
- **Save**: the chat is stored and resumes when you reopen the file.
- **Save As** to a new name: the new file gets its own copy (a fork) so the two files don't share one chat.
- **Save Copy**: the copy gets its own session; the open file keeps its own.
- **File > New**: starts empty.

The `.blend` stores only a random session id. The transcript lives in your Blender config folder, so **sharing a
.blend never shares your chat**. See [Privacy and data](../reference/privacy).

## Project notes

Project notes are short, durable facts the assistant sees on **every** message: style, units, naming rules, things not
to touch. For example:

- "Units are centimetres."
- "Never modify the collection 'Final_Rig'."
- "Name new objects in snake_case."

The assistant adds notes with its `remember` tool when you state a lasting preference. You can also type one into
**Session > Project notes > Add a note...** and remove any with ✕. Notes are saved with the session (up to 20, each under
about 200 characters). Don't put secrets in them.

## Long chats

Very long conversations get slower and use more of your limits. When the model's context passes about 150k tokens
(or 60% of the model's window, whichever is lower), the next message starts a **fresh model session seeded with a
recap** of the recent messages and scene changes. The panel warns you first: "Long chat (~150k): next message starts
from a summary".

**Session > Summarize Now** does this on demand. Your transcript is not changed; only what the model carries forward.

The panel keeps the last 100 turns; older ones move to an archive that **Transcript** still shows.

## Other buttons

- **New Session**: clears the conversation and the model's memory for this file. Project notes are kept.
- **Transcript**: opens the whole conversation, including archived turns, in a Text Editor window.
