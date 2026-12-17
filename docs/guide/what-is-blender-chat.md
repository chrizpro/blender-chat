# What is Blender Chat?

Blender Chat is an add-on for **Blender 5.1 and later** that puts an AI assistant in the 3D Viewport sidebar
(press <kbd>N</kbd>, then open the **Chat** tab). You type in plain language; the assistant can:

- **Answer questions about your scene**: "What modifiers are on the active object?", "Why is this mesh black in renders?"
- **Make changes**: "Add a ring of 12 cylinders around the origin", "Make it red", "Parent the lamps to the empty".
- **Explain Blender**: "How do I add a mirror modifier?", answered from Blender's own user manual with the menu path
  and shortcut.
- **Look at images**: attach a reference image or a screenshot and ask it to match colours or proportions.

## How it works

```
 You ──► Chat panel ──► Codex or Claude (via CLI login or API key)
                             │
                             ▼
                 Tools that run inside Blender
      (read the scene, run a Python script, take a screenshot,
            search the manual, save a project note)
```

The model never touches Blender directly. It asks for a **tool**, the add-on runs that tool on Blender's main thread,
and the result goes back to the model. Tools that can change the scene (running a script) show an
**Approve / Reject** card first, unless you turn that off.

After every script the add-on compares the scene before and after, so you see a dim **Changed:** line under the
answer listing exactly what was created, modified, renamed or deleted.

## Which model does it use?

| Provider | Connection | What you need |
| --- | --- | --- |
| **Codex (OpenAI)**, default | Login (CLI) | The `codex` CLI, signed in with your ChatGPT account |
| Claude | Login (CLI) | The `claude` CLI, signed in with your Claude account |
| Claude | API key | An Anthropic API key |
| Codex (OpenAI) | API key | An OpenAI API key |

See [Connecting a model](./connecting).

## Next steps

1. [Install the add-on](./installation)
2. [Connect a model](./connecting)
3. [Send your first message](./first-chat)
