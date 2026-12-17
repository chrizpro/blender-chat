# Images and screenshots

You can send images with a message: reference photos, sketches, or a screenshot of your Blender window. The assistant
can also take screenshots itself with the `get_screenshot_of_window` tool.

## Attaching

- **Image** button next to **Send**:
  - **From File...** pick one or more image files.
  - **Paste from Clipboard** an image, or a copied image file path.
  - **Screenshot of Blender** the whole Blender window.
- **Drag and drop** image files from your file explorer onto the Chat panel.
- **Ctrl+V** while hovering the panel background (or while typing, if the clipboard holds an image and no text).

Attachments show as thumbnails with their size and an estimated token cost. Click ✕ to remove one before sending.
Up to 4 images per message.

## Token cost

Images are expensive compared with text: roughly **width × height ÷ 750 tokens** each. To keep that down:

- Images are shrunk so the longest side is at most 1568 px.
- Only the current message sends the pixels. Older turns keep a short text placeholder (CLI sessions keep their own
  history).
- The assistant is told to use screenshots only when the visual result matters, not to read data a summary tool can
  return.

## Turning images off

**Advanced > Send Images to Model** off:

- the Image button, drag and drop and Ctrl+V attaching are disabled,
- anything already queued is not sent (the chat says so),
- tool screenshots are replaced by a short note.

Images work on all four connections: Claude API, OpenAI API, Claude CLI and Codex CLI.
