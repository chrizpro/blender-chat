# Usage and cost

## Subscription limits

The **Usage** sub-panel shows your 5-hour and weekly limits for Claude and Codex as progress bars, with when they reset.
They are filled in for free after each turn from data the CLI already returns.

The refresh button per provider:

- **Codex** reads Codex's local session files (free).
- **Claude** makes one tiny request.

## Per-turn cost line

Under each answer: tokens in and out (with the cached share), time taken, and for the Claude CLI the API-equivalent
price. On a subscription that price is informational only.

The row under the message box shows totals for the session.

## Keeping usage down

- **Lower Effort** for simple edits. Low or Medium is fine for "make it red".
- **Images cost the most.** About width × height ÷ 750 tokens each. Turn off **Send Images to Model** if you don't need
  them.
- **Long chats** are summarized automatically; you can also click **Session > Summarize Now**.
- **Session Memory: Recap of last 2 messages** is the cheapest mode that still handles follow-ups.
- **Tool preset Read-only** for questions that shouldn't change anything.

Blender Chat also turns off Codex features it never uses (apps, plugins, browser, Codex's own shell) on each run.
This roughly halves the time per message and trims the prompt.
