# Known limitations

- **OpenAI API connection** is not streamed, and **Stop** cannot interrupt a request that is already in flight.
- **Codex CLI** shows each message when it is complete rather than word by word, sends about 14k tokens of its own per
  request (mostly cached), and takes several seconds to start.
- **Scene change tracking** covers objects (transform, size, parent, visibility, materials, modifiers, mesh vertex count,
  light settings) and material base colours. Edits deep inside node trees show up only through those.
- **Claude's subscription login** only works through the `claude` CLI.
- **Undo** brackets each script with undo checkpoints; <kbd>Ctrl</kbd>+<kbd>Z</kbd> behaviour has not been verified by
  hand in every case.
- **Not a sandbox.** See [Safety](./safety).
