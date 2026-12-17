# Your first chat

This walkthrough assumes you have [installed](./installation) the add-on and [connected](./connecting) Codex or Claude.

## 1. Open the panel

In the 3D Viewport press <kbd>N</kbd> and click the **Chat** tab. Start with the default scene (cube, camera, light).

## 2. Ask a question

Click the message box, type, and press <kbd>Enter</kbd>:

> What is in this scene?

The assistant calls `get_objects_summary` and answers. Read-only tools run without asking.

## 3. Ask for a change

> Add a UV sphere above the cube and give it a glossy blue material.

The assistant writes a short Python script and a **Run execute_script?** card appears with the first lines of the
script. Click **Run** to apply it or **Reject** to refuse. Under the answer, a dim **Changed:** line lists what the
script created or modified.

If you don't like the result, press <kbd>Ctrl</kbd>+<kbd>Z</kbd>: each script is one undo step.

## 4. Follow up

> Make it red.

The sphere you just made is the active selection, so "it" is the sphere. If you click another object before your next
message, that one wins, just as if you had selected it yourself.

## 5. Ask how to do something yourself

> How do I add a bevel to the cube's edges?

With manual search on, the answer starts with the menu path and shortcut and cites the manual page. See
[Tools > Documentation](./tools#documentation).

## Tips for good results

- **Select first, then ask.** "Bevel these" uses the selection.
- **Say the units and numbers you want**: "a 2 m wide table, 75 cm tall".
- **Tell it lasting preferences once**: "Always use metres and name objects in snake_case." The assistant saves that as
  a [project note](./sessions#project-notes) and follows it in every later message.
- **Use images** for looks that are hard to describe: [attach a reference](./images).
- **Keep messages focused.** One build step per message is easier to review and undo.
