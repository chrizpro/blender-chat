# SPDX-License-Identifier: GPL-3.0-or-later
"""Operators and panels for the chat UI."""

import os
import textwrap
import threading
import time

import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty

from . import attachments, composer, docs as docs_mod, mainthread, prefs as prefs_mod, scene_context, session_glue, tools
from .chat_state import STATE
from .providers import ProviderError, auth as auth_mod, cli as cli_mod, codex_models, usage as usage_mod

__all__ = ("register", "unregister")

_CHAR_PX = 6.8  # Rough average glyph width at UI scale 1.0, used to wrap text.
_mcp_refresh_done = threading.Event()
_mcp_refreshing = False
_mcp_again = False
_usage_busy = set()
_usage_msg = {}

_ROLE_ICON = {"user": 'USER', "assistant": 'MONKEY'}
_previews = None  # preview collection for attachment thumbnails
_PROVIDER_LABEL = {"CLAUDE": "Claude", "CODEX": "Codex"}
COMPOSE = {"active": False, "cursor": 0, "anchor": None}  # message box: typing?, caret, selection anchor
_COMPOSE_ROWS = (6, 12)  # rows shown: at least, at most


# -----------------------------------------------------------------------------
# Shared logic

def _redraw_all():
    wm = bpy.context.window_manager
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type in {'VIEW_3D', 'PROPERTIES'}:
                area.tag_redraw()


def _tick():
    """Main-thread pump hook: redraw when chat state changed, finish MCP refreshes."""
    global _mcp_refreshing, _mcp_again
    if _mcp_refresh_done.is_set():
        _mcp_refresh_done.clear()
        _mcp_refreshing = False
        prefs = prefs_mod.get_prefs()
        if prefs is not None:
            prefs_mod.sync_tool_toggles(prefs)
            if _mcp_again:
                _mcp_again = False
                start_mcp_refresh(prefs)
        STATE.touch()
    if STATE.retry_requested and not STATE.busy:
        STATE.retry_requested = False
        try:
            do_retry(bpy.context)
        except Exception:  # pylint: disable=broad-exception-caught
            import traceback
            traceback.print_exc()
    if STATE.dirty:
        STATE.dirty = False
        _redraw_all()


def start_mcp_refresh(prefs):
    global _mcp_refreshing, _mcp_again
    if _mcp_refreshing:
        _mcp_again = True  # The switch or URL changed mid-refresh: refresh again with the new settings when done.
        return
    url = prefs.mcp_url if prefs.use_mcp else ""
    _mcp_refreshing = True

    def work():
        try:
            tools.refresh_mcp(url)
        finally:
            _mcp_refresh_done.set()

    threading.Thread(target=work, daemon=True, name="BlenderChatMCP").start()
    STATE.touch()


def do_send(context):
    wm = context.window_manager
    text = wm.blender_chat_input.strip()
    if not text and not STATE.attachments:
        return False
    prefs = prefs_mod.get_prefs(context)
    if prefs is None or STATE.busy:
        return False
    if prefs.transport == 'API' and not bpy.app.online_access:
        STATE.note("Online access is disabled. Enable it in Preferences > System > Network.", "error")
        return False
    settings = prefs_mod.snapshot_settings(prefs)
    specs = prefs_mod.enabled_specs(prefs)
    session_glue.ensure_id()
    if STATE.send(text, settings, specs, session_glue.scene_brief()):
        wm.blender_chat_input = ""
        return True
    return False


def do_retry(context):
    """Resend the last message (after a login or network error)."""
    prefs = prefs_mod.get_prefs(context)
    if prefs is None or STATE.busy:
        return False
    settings = prefs_mod.snapshot_settings(prefs)
    specs = prefs_mod.enabled_specs(prefs)
    session_glue.ensure_id()
    return STATE.retry(settings, specs, session_glue.scene_brief())


def _on_note_input(self, _context):
    text = self.blender_chat_note_input.strip()
    if text:
        STATE.add_note(text)
        self.blender_chat_note_input = ""
        session_glue.persist_now()


def _set_clipboard(context, text):
    context.window_manager.clipboard = text


def _stop_composing():
    if COMPOSE["active"]:
        COMPOSE["active"] = False
        _redraw_all()


# -----------------------------------------------------------------------------
# Conversation structure

def group_turns(entries):
    """Group ``(index, entry)`` pairs into turns; each turn starts with a user message."""
    turns = []
    for item in entries:
        role = item[1]["role"]
        if role == "user":
            turns.append([item])
        elif role in ("assistant", "note") and turns:
            turns[-1].append(item)
    return turns


def _snapshot_turns():
    with STATE.lock:
        entries = list(enumerate(STATE.entries))
    return group_turns(entries)


def _current_turn(count):
    view = STATE.view_turn
    return count - 1 if view is None else max(0, min(view, count - 1))


def _snippet(text, limit):
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:max(1, limit - 1)] + "…"


def extract_code_blocks(text):
    """Return the fenced code blocks of *text* in order."""
    blocks, current, inside = [], [], False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            if inside:
                blocks.append("\n".join(current))
                current = []
            inside = not inside
            continue
        if inside:
            current.append(line)
    if inside and current:
        blocks.append("\n".join(current))
    return blocks


# -----------------------------------------------------------------------------
# Operators

class CHAT_OT_compose(bpy.types.Operator):
    bl_idname = "blender_chat.compose"
    bl_label = "Write a Message"
    bl_description = ("Click to type. Enter sends, Shift+Enter starts a new line, Esc or a click elsewhere stops "
                      "typing")

    def invoke(self, context, _event):
        if COMPOSE["active"]:
            return {'CANCELLED'}
        COMPOSE["active"] = True
        COMPOSE["cursor"] = len(context.window_manager.blender_chat_input)
        COMPOSE["anchor"] = None
        context.window_manager.modal_handler_add(self)
        _redraw_all()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if not COMPOSE["active"]:  # stopped elsewhere (sent with the button, add-on reloaded...)
            return {'FINISHED'}
        kind = event.type
        if kind in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE'} and event.value == 'PRESS':
            _stop_composing()  # A click anywhere ends typing; the click itself still does its job.
            return {'FINISHED', 'PASS_THROUGH'}
        if kind.startswith(("MOUSE", "TRACKPAD", "WHEEL", "TIMER", "NDOF", "WINDOW_", "EVT_", "ACTIONZONE")) \
                or kind in {'INBETWEEN_MOUSEMOVE', 'NONE'}:
            return {'PASS_THROUGH'}
        if kind in {'LEFT_SHIFT', 'RIGHT_SHIFT', 'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_ALT', 'RIGHT_ALT', 'OSKEY'}:
            return {'RUNNING_MODAL'}
        if event.value != 'PRESS' and kind != 'TEXTINPUT':
            return {'RUNNING_MODAL'}
        if event.ctrl and kind == 'S':
            return {'PASS_THROUGH'}  # Ctrl+S still saves the file
        wm = context.window_manager
        ctrl = event.ctrl and not event.alt  # AltGr arrives as Ctrl+Alt with a character: that is typing
        paste = wm.clipboard if (ctrl and kind == 'V') else ""
        before = wm.blender_chat_input
        sel = composer.selection(COMPOSE["cursor"], COMPOSE["anchor"])
        text, cursor, anchor, action = composer.edit(before, COMPOSE["cursor"], kind, event.unicode, event.shift,
                                                     ctrl, paste, COMPOSE["anchor"])
        if text != before:
            wm.blender_chat_input = text
        COMPOSE["cursor"], COMPOSE["anchor"] = cursor, anchor
        if action in ("copy", "cut"):
            _set_clipboard(context, before[sel[0]:sel[1]] if sel else before)  # nothing selected: copy all
        elif action == "send":
            if do_send(context):
                COMPOSE["cursor"], COMPOSE["anchor"] = 0, None
                _stop_composing()
                return {'FINISHED'}
        elif action == "stop":
            _stop_composing()
            return {'FINISHED'}
        elif action == "paste_image":
            _add_attachment(self, context, lambda dim: attachments.from_clipboard(dim, ""))
        _redraw_all()
        return {'RUNNING_MODAL'}  # Every other key stays in the box, so typing never triggers Blender shortcuts.


def _draw_composer(layout, context, width):
    """The multi-line message box: 6-12 rows, wrapped, with a caret while typing. Every row is clickable."""
    wm = context.window_manager
    text = wm.blender_chat_input
    active = COMPOSE["active"]
    box = layout.box()
    col = box.column(align=True)
    if active:
        rows, caret, selected = composer.layout_lines(text, width - 2, COMPOSE["cursor"], COMPOSE["anchor"])
    else:
        rows, caret, selected = composer.layout_lines(text, width - 2)
    least, most = _COMPOSE_ROWS
    first = 0
    if len(rows) > most:  # Long message: keep the caret row in view (or the start, when not typing).
        first = max(0, min(caret - most + 2, len(rows) - most)) if active else 0
    shown = rows[first:first + most]
    if not text and not active:
        shown = ["Message...  (click here to type)"]
    shown += [""] * (least - len(shown))
    for n, line in enumerate(shown):
        row = col.row(align=True)
        row.alignment = 'LEFT'
        if not text and not active:
            row.active = False
        # Padding makes each row a wide click target; the operator starts (or keeps) typing. Selected rows are
        # drawn pressed (highlighted): Blender labels cannot highlight single characters.
        picked = (first + n) in selected  # an embossed, pressed button gets Blender's highlight colour
        row.operator("blender_chat.compose", text=(line or " ").ljust(width + 6), emboss=picked, depress=picked)
    if len(rows) > most and not active:
        more = col.row()
        more.active = False
        more.label(text="+{:d} more lines".format(len(rows) - most))
    hint = box.column(align=True)
    hint.active = False
    sel = composer.selection(COMPOSE["cursor"], COMPOSE["anchor"]) if active else None
    if sel:
        hint.label(text="{:d} characters selected".format(sel[1] - sel[0]), icon='RESTRICT_SELECT_OFF')
        hint.label(text="Backspace deletes · typing replaces", icon='BLANK1')
    elif active:
        hint.label(text="Enter sends · Esc stops typing", icon='GREASEPENCIL')
        hint.label(text="Shift+Enter: new line · Ctrl+A: all", icon='BLANK1')
    else:
        hint.label(text="Click to type")


class CHAT_OT_send(bpy.types.Operator):
    bl_idname = "blender_chat.send"
    bl_label = "Send"
    bl_description = "Send the message"

    def execute(self, context):
        if do_send(context):
            _stop_composing()
        return {'FINISHED'}


def _add_attachment(operator, context, make):
    """Run an attachment loader (``make(max_dim)``) and queue the result; reports problems to the user."""
    prefs = prefs_mod.get_prefs(context)
    if prefs is None:
        return False
    if not prefs.send_images:
        operator.report({'WARNING'}, "Images are off: turn on Send Images to Model (Advanced > Behavior)")
        return False
    if len(STATE.attachments) >= prefs.max_images:
        operator.report({'WARNING'}, "At most {:d} images per message (change in Advanced)".format(prefs.max_images))
        return False
    try:
        att = make(prefs.image_max_dim)
    except attachments.AttachmentError as ex:
        operator.report({'WARNING'}, str(ex))
        return False
    STATE.add_attachment(att, prefs.max_images)
    return True


def over_chat_panel(context):
    """True when the mouse is over the Chat tab of a 3D View sidebar."""
    area, region = context.area, context.region
    if area is None or region is None:
        return False
    if area.type == 'VIEW_3D':
        return region.type == 'UI' and getattr(region, "active_panel_category", "Chat") == "Chat"
    return False


class CHAT_OT_attach_file(bpy.types.Operator):
    bl_idname = "blender_chat.attach_file"
    bl_label = "Attach Image File"
    bl_description = "Attach one or more image files to your next message"

    filepath: StringProperty(subtype='FILE_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH')
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    filter_image: BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, _event):
        if self.filepath or self.files:  # Dropped onto the panel: files are already chosen.
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        paths = [os.path.join(self.directory, item.name) for item in self.files if item.name]
        if not paths and self.filepath:
            paths = [self.filepath]
        added = 0
        for path in paths:
            if _add_attachment(self, context, lambda dim, p=path: attachments.from_file(p, dim)):
                added += 1
        return {'FINISHED'} if added else {'CANCELLED'}


class CHAT_FH_images(bpy.types.FileHandler):
    """Lets image files be dragged from the file explorer onto the Chat panel."""
    bl_idname = "BLENDER_CHAT_FH_images"
    bl_label = "Blender Chat Images"
    bl_import_operator = "blender_chat.attach_file"
    bl_file_extensions = ".png;.jpg;.jpeg;.webp;.bmp;.tif;.tiff;.gif"

    @classmethod
    def poll_drop(cls, context):
        return over_chat_panel(context)


class CHAT_OT_paste_image(bpy.types.Operator):
    bl_idname = "blender_chat.paste_image"
    bl_label = "Paste Image into Chat"
    bl_description = "Ctrl+V while the mouse is over the Chat panel attaches the clipboard image"

    @classmethod
    def poll(cls, context):
        return over_chat_panel(context)

    def execute(self, context):
        text = context.window_manager.clipboard
        ok = _add_attachment(self, context, lambda dim: attachments.from_clipboard(dim, text))
        return {'FINISHED'} if ok else {'CANCELLED'}


class CHAT_OT_attach_clipboard(bpy.types.Operator):
    bl_idname = "blender_chat.attach_clipboard"
    bl_label = "Paste Image from Clipboard"
    bl_description = "Attach the image on the clipboard (or an image file path you copied)"

    def execute(self, context):
        text = context.window_manager.clipboard
        ok = _add_attachment(self, context, lambda dim: attachments.from_clipboard(dim, text))
        return {'FINISHED'} if ok else {'CANCELLED'}


class CHAT_OT_attach_window(bpy.types.Operator):
    bl_idname = "blender_chat.attach_window"
    bl_label = "Screenshot of Blender"
    bl_description = "Attach a screenshot of the Blender window as it looks right now"

    def execute(self, context):
        ok = _add_attachment(self, context, attachments.from_window)
        return {'FINISHED'} if ok else {'CANCELLED'}


class CHAT_OT_remove_attachment(bpy.types.Operator):
    bl_idname = "blender_chat.remove_attachment"
    bl_label = "Remove Attachment"
    bl_description = "Remove this image from the message"

    index: IntProperty()

    def execute(self, context):
        STATE.remove_attachment(self.index)
        return {'FINISHED'}


class CHAT_MT_attach(bpy.types.Menu):
    bl_idname = "BLENDER_CHAT_MT_attach"
    bl_label = "Attach Image"

    def draw(self, context):
        layout = self.layout
        layout.operator("blender_chat.attach_file", text="From File...", icon='FILEBROWSER')
        layout.operator("blender_chat.attach_clipboard", text="Paste from Clipboard", icon='PASTEDOWN')
        layout.operator("blender_chat.attach_window", text="Screenshot of Blender", icon='RESTRICT_VIEW_OFF')


class CHAT_OT_stop(bpy.types.Operator):
    bl_idname = "blender_chat.stop"
    bl_label = "Stop"
    bl_description = "Stop the current response"

    def execute(self, context):
        STATE.stop()
        return {'FINISHED'}


class CHAT_OT_clear(bpy.types.Operator):
    bl_idname = "blender_chat.clear"
    bl_label = "New Session"
    bl_description = "Start a new conversation. The model forgets earlier messages; project notes are kept"

    def execute(self, context):
        if not session_glue.new_session():
            self.report({'INFO'}, "Wait for the current reply to finish")
            return {'CANCELLED'}
        return {'FINISHED'}


class CHAT_OT_show_nodes(bpy.types.Operator):
    bl_idname = "blender_chat.show_nodes"
    bl_label = "Show Nodes"
    bl_description = "Select this object and switch to the Geometry Nodes workspace to see and edit its node tree"

    object: StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.object)
        if obj is None:
            self.report({'WARNING'}, "Object '{:s}' no longer exists".format(self.object))
            return {'CANCELLED'}
        view_layer = context.view_layer
        for o in view_layer.objects:
            o.select_set(False)
        obj.select_set(True)
        view_layer.objects.active = obj
        workspace = bpy.data.workspaces.get("Geometry Nodes")
        if workspace is not None and context.window is not None:
            context.window.workspace = workspace
        else:
            self.report({'INFO'}, "'{:s}' is selected. Open a Geometry Node Editor to see its nodes.".format(obj.name))
        return {'FINISHED'}


class CHAT_OT_reveal(bpy.types.Operator):
    bl_idname = "blender_chat.reveal"
    bl_label = "Show More"
    bl_description = "Page through a long message"

    key: StringProperty()
    mode: EnumProperty(items=(('MORE', "More", ""), ('ALL', "All", ""), ('LESS', "Less", "")), default='MORE')
    step: IntProperty(default=30)

    @classmethod
    def description(cls, _context, properties):
        return {"MORE": "Show the next page of this message", "ALL": "Show the whole message",
                "LESS": "Collapse back to the first page"}.get(properties.mode, "Page through a long message")

    def execute(self, context):
        STATE.reveal(self.key, self.mode, self.step)
        return {'FINISHED'}


class CHAT_OT_open_transcript(bpy.types.Operator):
    bl_idname = "blender_chat.open_transcript"
    bl_label = "Open Transcript"
    bl_description = "Open the whole conversation in a Text Editor window (scroll, search and copy)"

    def execute(self, context):
        text = bpy.data.texts.get("chat_transcript.txt") or bpy.data.texts.new("chat_transcript.txt")
        text.clear()
        text.write(session_glue.transcript_text())
        if not _show_text_in_window(context, text):
            self.report({'INFO'}, "Saved as Text 'chat_transcript.txt'. Open it in a Text Editor.")
        return {'FINISHED'}


class CHAT_OT_remove_note(bpy.types.Operator):
    bl_idname = "blender_chat.remove_note"
    bl_label = "Remove Note"
    bl_description = "Delete this project note"

    index: IntProperty()

    def execute(self, context):
        STATE.remove_note(self.index)
        session_glue.persist_now()
        return {'FINISHED'}


class CHAT_OT_approval(bpy.types.Operator):
    bl_idname = "blender_chat.approval"
    bl_label = "Approval"
    bl_description = "Approve or reject the pending action"

    approve: BoolProperty(default=True)

    @classmethod
    def description(cls, _context, properties):
        return "Run the pending action" if properties.approve else "Do not run it"

    def execute(self, context):
        STATE.resolve_pending(self.approve)
        return {'FINISHED'}


class CHAT_OT_goto_turn(bpy.types.Operator):
    bl_idname = "blender_chat.goto_turn"
    bl_label = "Go to Turn"
    bl_description = "Navigate between question/answer groups"

    mode: EnumProperty(
        items=(('PREV', "Previous", ""), ('NEXT', "Next", ""), ('LATEST', "Latest", ""), ('INDEX', "Index", "")),
        default='LATEST',
    )
    index: IntProperty(default=0)

    @classmethod
    def description(cls, _context, properties):
        return {"PREV": "Previous turn", "NEXT": "Next turn", "LATEST": "Jump to the latest turn"}.get(
            properties.mode, "Show this turn")

    def execute(self, context):
        count = len(_snapshot_turns())
        if count == 0:
            return {'CANCELLED'}
        cur = _current_turn(count)
        target = {'PREV': cur - 1, 'NEXT': cur + 1, 'LATEST': count - 1, 'INDEX': self.index}[self.mode]
        target = max(0, min(target, count - 1))
        STATE.view_turn = None if target == count - 1 else target
        STATE.touch()
        return {'FINISHED'}


class CHAT_OT_toggle_view(bpy.types.Operator):
    bl_idname = "blender_chat.toggle_view"
    bl_label = "Toggle"
    bl_description = "Show or hide details"

    key: StringProperty()

    def execute(self, context):
        with STATE.lock:
            if self.key in STATE.expanded:
                STATE.expanded.discard(self.key)
            else:
                STATE.expanded.add(self.key)
        STATE.touch()
        return {'FINISHED'}


class CHAT_OT_view_code(bpy.types.Operator):
    bl_idname = "blender_chat.view_code"
    bl_label = "Open in Text Editor"
    bl_description = "Open this code in a Text Editor window, with Blender's Python syntax highlighting"

    index: IntProperty(description="Entry index")
    block: IntProperty(default=-1, description="Fenced code block number, -1 for a script tool call, -2 for a whole reply")
    code: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        code = self.code
        if not code:
            with STATE.lock:
                entry = STATE.entries[self.index] if 0 <= self.index < len(STATE.entries) else None
            if entry is not None:
                if self.block == -2:
                    code = entry.get("text", "")
                elif self.block >= 0:
                    blocks = extract_code_blocks(entry.get("text", ""))
                    code = blocks[self.block] if self.block < len(blocks) else ""
                else:
                    code = (entry.get("args") or {}).get("code", "")
        if not isinstance(code, str) or not code.strip():
            self.report({'WARNING'}, "No code found")
            return {'CANCELLED'}
        name = "chat_reply.txt" if self.block == -2 else "chat_script.py"
        text = bpy.data.texts.get(name) or bpy.data.texts.new(name)
        text.clear()
        text.write(code)
        if not _show_text_in_window(context, text):
            self.report({'INFO'}, "Saved as Text '{:s}'. Open it in a Text Editor.".format(name))
        return {'FINISHED'}


def _readable(space, text):
    """Show *text* in a Text Editor space with line numbers, syntax colours and word wrap."""
    space.text = text
    space.show_line_numbers = True
    space.show_syntax_highlight = True
    space.show_word_wrap = True
    space.top = 0


def _show_text_in_window(context, text):
    """Show *text* in a Text Editor area (reusing an existing one, else a new window)."""
    wm = context.window_manager
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == 'TEXT_EDITOR':
                _readable(area.spaces.active, text)
                area.tag_redraw()
                return True
    area = context.area
    if area is None:
        return False
    before = set(wm.windows)
    try:
        with context.temp_override(area=area):
            bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    except (RuntimeError, TypeError):
        return False
    for window in wm.windows:
        if window not in before:
            new_area = window.screen.areas[0]
            new_area.type = 'TEXT_EDITOR'
            _readable(new_area.spaces.active, text)
            return True
    return False


class CHAT_OT_refresh_mcp(bpy.types.Operator):
    bl_idname = "blender_chat.refresh_mcp"
    bl_label = "Refresh MCP Tools"
    bl_description = "Connect to the MCP server and reload its tool list"

    def execute(self, context):
        prefs = prefs_mod.get_prefs(context)
        if prefs is not None:
            if not bpy.app.online_access:
                self.report({'WARNING'}, "Online access is disabled in Preferences > System > Network")
                return {'CANCELLED'}
            start_mcp_refresh(prefs)
        return {'FINISHED'}


class CHAT_OT_refresh_usage(bpy.types.Operator):
    bl_idname = "blender_chat.refresh_usage"
    bl_label = "Refresh Usage"
    bl_description = "Update subscription usage"

    provider: StringProperty()

    @classmethod
    def description(cls, _context, properties):
        if properties.provider == "CLAUDE":
            return "Ask Claude for current limits. Makes one tiny request (a few hundred tokens)"
        return "Read Codex's most recent recorded limits from its local session files (free)"

    def execute(self, context):
        provider = self.provider
        if provider in _usage_busy:
            return {'CANCELLED'}
        prefs = prefs_mod.get_prefs(context)
        custom = ""
        if prefs is not None and provider == "CLAUDE" and prefs.cli_path_claude:
            custom = bpy.path.abspath(prefs.cli_path_claude)
        _usage_busy.add(provider)
        _usage_msg[provider] = "Refreshing..."

        def work():
            try:
                if provider == "CLAUDE":
                    data = usage_mod.claude_probe(cli_mod.find_cli("claude", custom))
                else:
                    data = usage_mod.codex_limits_latest()
                    if data is None:
                        raise ProviderError("No Codex usage recorded yet. Send a message with Codex first.")
                STATE.set_limits(provider, data)
                _usage_msg.pop(provider, None)
            except ProviderError as ex:
                _usage_msg[provider] = str(ex)
            except Exception as ex:  # pylint: disable=broad-exception-caught
                _usage_msg[provider] = "Failed: {!r}".format(ex)
            finally:
                _usage_busy.discard(provider)
                STATE.touch()

        threading.Thread(target=work, daemon=True, name="BlenderChatUsage").start()
        STATE.touch()
        return {'FINISHED'}


_CLI_NAMES = {"CLAUDE": "claude", "CODEX": "codex"}
_auth_msg = {}  # provider -> status line shown in Advanced
_auth_busy = set()


def _cli_exe(prefs, provider):
    name = _CLI_NAMES[provider]
    custom = getattr(prefs, "cli_path_" + name, "") if prefs is not None else ""
    return cli_mod.find_cli(name, bpy.path.abspath(custom) if custom else "")


_login_watch = {}  # provider -> threading.Event that stops its watcher


def check_login_async(prefs, provider):
    """Ask the CLI whether it is logged in, in the background; the answer lands in STATE.login."""
    if provider in _auth_busy:
        return
    try:
        exe = _cli_exe(prefs, provider)
    except ProviderError as ex:
        _auth_msg[provider] = str(ex)
        STATE.login[provider] = {"ok": False, "detail": "CLI not found", "missing": True}
        STATE.touch()
        return
    _auth_busy.add(provider)
    _auth_msg[provider] = "Checking..."

    def work():
        try:
            ok, detail = auth_mod.check_status(_CLI_NAMES[provider], exe)
            _auth_msg[provider] = ("Logged in: " if ok else "") + (detail or "")
            STATE.login[provider] = {"ok": ok, "detail": detail or ""}
        except ProviderError as ex:
            _auth_msg[provider] = str(ex)
        finally:
            _auth_busy.discard(provider)
            STATE.touch()

    threading.Thread(target=work, daemon=True, name="BlenderChatAuth").start()
    STATE.touch()


def _watch_login(provider, exe, resend):
    """After starting a login: poll until the CLI reports success (max 10 minutes), then optionally resend."""
    old = _login_watch.pop(provider, None)
    if old is not None:
        old.set()
    stop = threading.Event()
    _login_watch[provider] = stop

    def work():
        deadline = time.time() + 600
        while not stop.wait(4.0) and time.time() < deadline:
            try:
                ok, detail = auth_mod.check_status(_CLI_NAMES[provider], exe)
            except ProviderError:
                continue
            if ok:
                STATE.login[provider] = {"ok": True, "detail": detail or ""}
                _auth_msg[provider] = "Logged in: " + (detail or "")
                kind, failed_provider = STATE.last_turn_failed()
                if resend and kind == "auth" and failed_provider in (provider, None) and not STATE.busy:
                    STATE.note("Signed in. Sending your message again...", "info")
                    STATE.retry_requested = True
                STATE.touch()
                break
        _login_watch.pop(provider, None)

    threading.Thread(target=work, daemon=True, name="BlenderChatLoginWatch").start()


class CHAT_OT_cli_login(bpy.types.Operator):
    bl_idname = "blender_chat.cli_login"
    bl_label = "Log in"
    bl_description = ("Open the CLI's login in a terminal window (it opens your browser to sign in). Blender Chat "
                      "notices when you are done")

    provider: StringProperty()

    def execute(self, context):
        prefs = prefs_mod.get_prefs(context)
        provider = self.provider or (prefs.provider if prefs else "CODEX")
        try:
            exe = _cli_exe(prefs, provider)
            auth_mod.start_login(_CLI_NAMES[provider], exe)
        except ProviderError as ex:
            self.report({'ERROR'}, str(ex))
            return {'CANCELLED'}
        resend = bool(prefs.retry_after_login) if prefs is not None else True
        _watch_login(provider, exe, resend)
        _auth_msg[provider] = "Waiting for you to finish signing in..."
        STATE.login[provider] = {"ok": False, "detail": "Waiting for sign-in...", "waiting": True}
        self.report({'INFO'}, "Finish signing in in your browser." + (
            " Your message is resent automatically." if resend and STATE.last_turn_failed()[0] == "auth" else ""))
        return {'FINISHED'}


class CHAT_OT_retry(bpy.types.Operator):
    bl_idname = "blender_chat.retry"
    bl_label = "Retry"
    bl_description = "Send the last message again"

    def execute(self, context):
        if not do_retry(context):
            return {'CANCELLED'}
        return {'FINISHED'}


class CHAT_OT_compact(bpy.types.Operator):
    bl_idname = "blender_chat.compact"
    bl_label = "Summarize Now"
    bl_description = ("Start the model fresh from a short summary on your next message (saves usage on long chats). "
                      "The transcript is unchanged")

    def execute(self, _context):
        STATE.compact_requested = True
        STATE.touch()
        self.report({'INFO'}, "Your next message starts from a summary.")
        return {'FINISHED'}


class CHAT_OT_cli_status(bpy.types.Operator):
    bl_idname = "blender_chat.cli_status"
    bl_label = "Check Login"
    bl_description = "Check whether the CLI is currently logged in"

    provider: StringProperty()

    def execute(self, context):
        prefs = prefs_mod.get_prefs(context)
        provider = self.provider or (prefs.provider if prefs else "CODEX")
        check_login_async(prefs, provider)
        return {'FINISHED'}


class CHAT_OT_refresh_models(bpy.types.Operator):
    bl_idname = "blender_chat.refresh_models"
    bl_label = "Refresh Models"
    bl_description = "Ask the Codex CLI for its current model list"

    def execute(self, context):
        prefs = prefs_mod.get_prefs(context)
        if "MODELS" in _auth_busy:
            return {'CANCELLED'}
        try:
            exe = _cli_exe(prefs, "CODEX")
        except ProviderError as ex:
            self.report({'ERROR'}, str(ex))
            return {'CANCELLED'}
        _auth_busy.add("MODELS")

        def work():
            try:
                codex_models.refresh(exe)
            finally:
                _auth_busy.discard("MODELS")
                STATE.touch()

        threading.Thread(target=work, daemon=True, name="BlenderChatModels").start()
        return {'FINISHED'}


class CHAT_OT_preset(bpy.types.Operator):
    bl_idname = "blender_chat.tool_preset"
    bl_label = "Tool Preset"
    bl_description = "Enable a preset group of tools"

    preset: StringProperty()

    @classmethod
    def description(cls, _context, properties):
        return {
            "CHAT": "No tools: plain conversation",
            "READONLY": "Inspect the scene and docs, never modify anything",
            "STANDARD": "Read-only tools, screenshots and script execution",
            "FULL": "Every tool",
        }.get(properties.preset, "Enable a preset group of tools")

    def execute(self, context):
        prefs = prefs_mod.get_prefs(context)
        if prefs is not None and self.preset in tools.PRESETS:
            prefs_mod.apply_preset(prefs, self.preset)
        return {'FINISHED'}


class CHAT_MT_turns(bpy.types.Menu):
    bl_idname = "BLENDER_CHAT_MT_turns"
    bl_label = "Turns"

    def draw(self, context):
        layout = self.layout
        turns = _snapshot_turns()
        cur = _current_turn(len(turns)) if turns else -1
        first = max(0, len(turns) - 40)
        if first:
            layout.label(text="Showing the last 40 turns")
        for i in range(len(turns) - 1, first - 1, -1):
            question = turns[i][0][1].get("text", "")
            op = layout.operator("blender_chat.goto_turn", text="{:d}. {:s}".format(i + 1, _snippet(question, 48)),
                                 icon='RADIOBUT_ON' if i == cur else 'RADIOBUT_OFF')
            op.mode = 'INDEX'
            op.index = i


# -----------------------------------------------------------------------------
# Drawing helpers

def _wrap_width(context):
    region = context.region
    scale = context.preferences.system.ui_scale
    pixels = (region.width if region else 400) - 70 * scale
    return max(16, int(pixels / (_CHAR_PX * scale)))


def _layout_text(text, width, max_code=0):
    """
    Turn markdown-ish text into drawable rows: ``(kind, string, block)``.

    With *max_code*, each code block keeps only its first *max_code* source lines; its ``code_end`` row then
    carries the number of hidden lines (an int) instead of an empty string.
    """
    rows = []
    in_code = False
    block = -1
    code_lines = hidden = 0
    for raw in text.split("\n"):
        if raw.strip().startswith("```"):
            if in_code:
                rows.append(("code_end", hidden, block))
            else:
                block += 1
                code_lines = hidden = 0
            in_code = not in_code
            continue
        if in_code:
            if max_code and code_lines >= max_code:
                hidden += 1
                continue
            code_lines += 1
            # One row per line, clipped: wrapping turned 8 lines into ~30 rows in a narrow sidebar. The whole
            # script is one click away in the Text Editor.
            rows.append(("comment" if raw.lstrip().startswith("#") else "code", _clip_code(raw, width - 2), block))
            continue
        if not raw.strip():
            rows.append(("sep", "", -1))
            continue
        clean = raw.replace("**", "")
        if clean.lstrip().startswith("#"):
            clean = clean.lstrip("#").lstrip()
        for line in textwrap.wrap(clean, width, break_long_words=True):
            rows.append(("text", line, -1))
    if in_code:
        rows.append(("code_end", hidden, block))
    return rows


def _clip_code(raw, width):
    line = raw.replace("\t", "    ").rstrip()
    return line if len(line) <= width else line[:max(1, width - 1)] + "…"


def _max_code_lines():
    prefs = prefs_mod.get_prefs()
    return prefs.max_code_lines if prefs is not None else 8


def _code_footer(code_col, hidden, open_op):
    """Under a code block: how much is hidden, and a clear button to read all of it in a Text Editor."""
    if hidden:
        row = code_col.row()
        row.active = False
        row.label(text="+{:d} more line{:s}".format(hidden, "" if hidden == 1 else "s"), icon='THREE_DOTS')
    op = code_col.operator("blender_chat.view_code", text="Open in Text Editor", icon='TEXT')
    open_op(op)


def _draw_text(layout, text, width, entry_index=None, max_lines=0, reveal_key=None, dim=False):
    """
    Draw wrapped text; code blocks get their own box, capped at Max Script Lines in Chat, and an
    Open-in-editor button.

    With *max_lines* and *reveal_key*, long text is paged: More adds another page, All shows everything,
    and a button opens the full text in a Text Editor.
    """
    rows = _layout_text(text, width, _max_code_lines())
    blocks = None
    drawable = [r for r in rows if r[0] not in ("sep", "code_end")]
    total = len(drawable)
    limit = STATE.revealed.get(reveal_key, max_lines) if (max_lines and reveal_key) else max_lines
    limited = bool(max_lines) and total > limit
    col = layout.column(align=True)
    col.active = not dim
    code_col = None
    shown = 0
    for kind, line, block in rows:
        if kind == "sep":
            col.separator(factor=0.4)
            continue
        if kind == "code_end":
            if code_col is not None:
                if entry_index is not None:
                    def open_op(op, b=block):
                        op.index, op.block = entry_index, b
                else:  # Streaming or a note: no stored entry to point at, so hand over the code itself.
                    if blocks is None:
                        blocks = extract_code_blocks(text)

                    def open_op(op, b=block):
                        op.code = blocks[b] if 0 <= b < len(blocks) else ""
                _code_footer(code_col, line, open_op)
            code_col = None
            continue
        if limited and shown >= limit:
            break
        shown += 1
        if kind in ("code", "comment"):
            if code_col is None:
                code_col = col.box().column(align=True)
            row = code_col.row()
            row.active = kind != "comment"  # Comments are dimmed; Blender labels cannot be tinted per token.
            row.label(text=line)
        else:
            code_col = None
            col.label(text=line)
    if max_lines and reveal_key and total > max_lines:
        row = layout.row(align=True)
        if limited:
            op = row.operator("blender_chat.reveal", text="More ({:d})".format(total - limit), icon='TRIA_DOWN')
            op.key, op.mode, op.step = reveal_key, 'MORE', max_lines
            op = row.operator("blender_chat.reveal", text="All", icon='ALIGN_JUSTIFY')
            op.key, op.mode, op.step = reveal_key, 'ALL', max_lines
        else:
            op = row.operator("blender_chat.reveal", text="Show less", icon='TRIA_UP')
            op.key, op.mode, op.step = reveal_key, 'LESS', max_lines
        if entry_index is not None:
            op = row.operator("blender_chat.view_code", text="", icon='TEXT')
            op.index, op.block = entry_index, -2


def _draw_tool_note(layout, index, entry):
    state = entry.get("state")
    icon = {"running": 'TIME', "waiting": 'QUESTION', "done": 'CHECKMARK',
            "error": 'ERROR', "declined": 'X'}.get(state, 'TOOL_SETTINGS')
    row = layout.row(align=True)
    row.label(text="{:s}{:s}".format(entry["name"], "" if state == "done" else " (" + str(state) + ")"), icon=icon)
    if isinstance((entry.get("args") or {}).get("code"), str):
        op = row.operator("blender_chat.view_code", text="", icon='TEXT')
        op.index = index
        op.block = -1


def _draw_turn(layout, prefs, turn_index, turn, live, width):
    _uidx, user = turn[0]
    box = layout.box()
    box.label(text="You", icon='USER')
    _draw_text(box, user.get("text", ""), width, max_lines=8, reveal_key="user:{:d}".format(turn_index))
    for img in user.get("images", ()):
        box.label(text="{:s} ({:d}x{:d})".format(_snippet(img["name"], 28), img["width"], img["height"]),
                  icon='IMAGE_DATA')

    steps, alerts = [], []
    for idx, entry in turn[1:]:
        if entry["role"] == "note" and entry.get("kind") != "tool":
            alerts.append((idx, entry))
        else:
            steps.append((idx, entry))
    finished = not (live and STATE.busy)
    final = None
    if finished:
        for pos in range(len(steps) - 1, -1, -1):
            e = steps[pos][1]
            if e["role"] == "assistant" and e.get("text", "").strip():
                final = steps.pop(pos)
                break

    if steps:
        key = "steps:{:d}".format(turn_index)
        open_steps = (not finished) or (not prefs.steps_collapsed) or key in STATE.expanded
        tool_count = sum(1 for _i, e in steps if e["role"] == "note")
        errors = sum(1 for _i, e in steps if e["role"] == "note" and e.get("state") in ("error", "declined"))
        label = "{:d} step{:s}".format(tool_count or len(steps), "" if (tool_count or len(steps)) == 1 else "s")
        if errors:
            label += ", {:d} failed".format(errors)
        row = layout.row()
        if finished:
            op = row.operator("blender_chat.toggle_view", text=label, emboss=False,
                              icon='DISCLOSURE_TRI_DOWN' if open_steps else 'DISCLOSURE_TRI_RIGHT')
            op.key = key
        else:
            row.label(text=label, icon='TIME')
        if open_steps:
            col = layout.column(align=True)
            for idx, entry in steps:
                if entry["role"] == "note":
                    _draw_tool_note(col, idx, entry)
                else:
                    # Full contrast: this is often the only answer visible while the turn runs.
                    _draw_text(col, entry.get("text", ""), width, entry_index=idx)

    if final is not None:
        idx, entry = final
        box = layout.box()
        box.label(text="Assistant", icon='MONKEY')
        _draw_text(box, entry.get("text", ""), width, entry_index=idx, max_lines=prefs.max_text_lines,
                   reveal_key="text:{:d}".format(turn_index))
    for idx, entry in alerts:
        if entry.get("kind") == "gn":
            row = layout.row(align=True)
            row.label(text="{:s} - nodes: {:s}".format(_snippet(entry.get("object", ""), 20),
                                                       _snippet(entry.get("group", ""), 18)), icon='NODETREE')
            op = row.operator("blender_chat.show_nodes", text="Show")
            op.object = entry.get("object", "")
            continue
        box = layout.box()
        box.alert = entry.get("kind") in ("error", "auth")
        _draw_text(box, entry.get("text", ""), width)
        is_last = live and not STATE.busy and idx == turn[-1][0]
        if entry.get("kind") == "auth":
            provider = entry.get("provider") or prefs.provider
            row = box.row(align=True)
            row.scale_y = 1.2
            row.operator("blender_chat.cli_login", text="Log in to {:s}".format(_PROVIDER_LABEL.get(provider, "CLI")),
                         icon='URL').provider = provider
            if is_last:
                row.operator("blender_chat.retry", text="Retry", icon='FILE_REFRESH')
            state = STATE.login.get(provider) or {}
            dim = box.column(align=True)
            dim.active = False
            if state.get("waiting"):
                dim.label(text="Waiting for sign-in... your message is resent" if prefs.retry_after_login
                          else "Waiting for sign-in...", icon='TIME')
            else:
                dim.label(text="Or run `{:s}` in a terminal.".format(
                    auth_mod.login_command_text(_CLI_NAMES.get(provider, "codex"))))
        elif entry.get("kind") == "error" and is_last:
            box.operator("blender_chat.retry", text="Retry", icon='FILE_REFRESH')

    if finished and user.get("changes"):
        col = layout.column(align=True)
        col.active = False
        lines = textwrap.wrap("Changed: " + scene_context.describe_changes(user["changes"], limit=6), max(16, width))
        for n, line in enumerate(lines[:3]):
            col.label(text=line, icon='OBJECT_DATA' if n == 0 else 'BLANK1')
    if finished and user.get("usage"):
        row = layout.row()
        row.active = False
        row.label(text=_fmt_turn_usage(user), icon='SORTTIME')


def _draw_pending(layout, width):
    pending = STATE.pending
    if pending is None:
        return
    box = layout.box()
    box.label(text="Run {:s}?".format(pending["name"]), icon='QUESTION')
    lines = pending["text"].split("\n")
    cap = _max_code_lines()
    code = box.box().column(align=True)
    for raw in lines[:cap]:
        row = code.row()
        row.active = not raw.lstrip().startswith("#")
        row.label(text=_clip_code(raw, width - 2))
    if isinstance(pending.get("text"), str):
        def open_op(op):
            op.code = pending["text"]
        _code_footer(code, max(0, len(lines) - cap), open_op)
    row = box.row(align=True)
    row.scale_y = 1.2
    op = row.operator("blender_chat.approval", text="Run", icon='CHECKMARK')
    op.approve = True
    op = row.operator("blender_chat.approval", text="Reject", icon='X')
    op.approve = False


def _thumbnail_icon(att):
    if _previews is None:
        return 0
    key = att["id"]
    if key not in _previews:
        try:
            _previews.load(key, att["path"], 'IMAGE')
        except (KeyError, RuntimeError):
            return 0
    return _previews[key].icon_id


def _draw_attachments(layout):
    atts = list(STATE.attachments)
    if not atts:
        return
    box = layout.box()
    for i, att in enumerate(atts):
        row = box.row(align=True)
        icon = _thumbnail_icon(att)
        if icon:
            row.template_icon(icon_value=icon, scale=2.2)
        col = row.column(align=True)
        col.label(text=_snippet(att["name"], 26))
        col.label(text="{:d}x{:d}  ~{:s} tokens".format(att["width"], att["height"], _fmt_tokens(att["tokens"])))
        row.operator("blender_chat.remove_attachment", text="", icon='X').index = i


def _short_model(prefs):
    return prefs_mod.resolved_model(prefs) or "?"


def _fmt_tokens(n):
    """Compact token counts: 840, 12k, 183k, 1.5M."""
    if n >= 1_000_000:
        return "{:.1f}M".format(n / 1e6).replace(".0M", "M")
    if n >= 1000:
        return "{:.1f}k".format(n / 1000.0).replace(".0k", "k")
    return str(n)


def _fmt_turn_usage(user):
    """One dim line per turn: tokens in/out (and cached), time taken, and Claude's API-equivalent price."""
    u = user.get("usage") or {}
    parts = ["in {:s}".format(_fmt_tokens(u.get("input", 0) + u.get("cache_read", 0) + u.get("cache_write", 0)))]
    cached = u.get("cache_read", 0)
    if cached:
        parts[0] += " ({:s} cached)".format(_fmt_tokens(cached))
    parts.append("out {:s}".format(_fmt_tokens(u.get("output", 0))))
    elapsed = user.get("elapsed")
    if elapsed:
        parts.append("{:.1f}s".format(elapsed))
    if u.get("cost_usd"):
        parts.append("~${:.3f} API".format(u["cost_usd"]))
    return "  ".join(parts)


def _fmt_reset(ts):
    if not ts:
        return ""
    delta = int(ts - time.time())
    if delta <= 0:
        return "reset, refresh"
    days, rem = divmod(delta, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return "resets in {:d}d {:d}h".format(days, hours)
    if hours:
        return "resets in {:d}h {:02d}m".format(hours, minutes)
    return "resets in {:d}m".format(max(1, minutes))


def _fmt_age(ts):
    delta = int(time.time() - ts)
    if delta < 90:
        return "just now"
    if delta < 5400:
        return "{:d}m ago".format(delta // 60)
    return "{:d}h ago".format(delta // 3600)


def _draw_login_banner(layout, prefs):
    """Shown before you type when the CLI is known to be logged out (startup check or a failed message)."""
    if prefs.transport != 'CLI':
        return
    state = STATE.login.get(prefs.provider)
    if not state or state.get("ok"):
        return
    if STATE.last_turn_failed()[0] == "auth":
        return  # The failed turn already shows the same buttons.
    box = layout.box()
    name = _PROVIDER_LABEL.get(prefs.provider, "CLI")
    if state.get("missing"):
        box.alert = True
        box.label(text="{:s} CLI not found".format(name), icon='ERROR')
        box.operator("preferences.addon_show", text="Set its path...", icon='PREFERENCES').module = __package__ or ""
        return
    if state.get("waiting"):
        box.label(text="Waiting for {:s} sign-in...".format(name), icon='TIME')
        return
    box.alert = True
    box.label(text="{:s}: not logged in (or login expired)".format(name), icon='ERROR')
    row = box.row(align=True)
    row.operator("blender_chat.cli_login", text="Log in", icon='URL').provider = prefs.provider
    row.operator("blender_chat.cli_status", text="", icon='FILE_REFRESH').provider = prefs.provider


class _MainMixin:
    bl_label = "Chat"

    def draw_header(self, context):
        prefs = prefs_mod.get_prefs(context)
        if prefs is not None:
            self.layout.label(text=_short_model(prefs))

    def draw(self, context):
        layout = self.layout
        prefs = prefs_mod.get_prefs(context)
        if prefs is None:
            layout.label(text="Add-on preferences not found", icon='ERROR')
            return
        width = _wrap_width(context)
        turns = _snapshot_turns()
        count = len(turns)

        if count == 0:
            col = layout.column(align=True)
            col.label(text="Ask about your scene or tell me")
            col.label(text="what to build or change.")
            col.separator()
            hint = layout.column(align=True)
            hint.active = False
            hint.label(text="Images: drop files here, or hover")
            hint.label(text="this panel and press Ctrl+V.")
        else:
            cur = _current_turn(count)
            if count > 1:
                nav = layout.row(align=True)
                op = nav.operator("blender_chat.goto_turn", text="", icon='TRIA_LEFT')
                op.mode = 'PREV'
                label = "{:d}/{:d}  {:s}".format(cur + 1, count, _snippet(turns[cur][0][1].get("text", ""), max(8, width - 14)))
                nav.menu("BLENDER_CHAT_MT_turns", text=label)
                op = nav.operator("blender_chat.goto_turn", text="", icon='TRIA_RIGHT')
                op.mode = 'NEXT'
                op = nav.operator("blender_chat.goto_turn", text="", icon='FRAME_NEXT')
                op.mode = 'LATEST'
            live = cur == count - 1
            _draw_turn(layout, prefs, cur, turns[cur], live, width)
            if not live and STATE.busy:
                op = layout.operator("blender_chat.goto_turn", text="Working on the latest turn - show it",
                                     icon='TIME', emboss=False)
                op.mode = 'LATEST'

        if STATE.streaming and (count == 0 or _current_turn(count) == count - 1):
            box = layout.box()
            box.label(text="Assistant", icon='MONKEY')
            _draw_text(box, STATE.streaming, width)

        _draw_pending(layout, width)

        if STATE.busy:
            row = layout.row(align=True)
            row.label(text=STATE.status or "Working...", icon='TIME')
            row.operator("blender_chat.stop", text="Stop", icon='CANCEL')

        _draw_login_banner(layout, prefs)
        _draw_attachments(layout)
        _draw_composer(layout, context, width)
        row = layout.row(align=True)
        attach = row.row(align=True)
        attach.enabled = prefs.send_images
        attach.menu("BLENDER_CHAT_MT_attach", text="Image", icon='FILE_IMAGE')
        send = row.row(align=True)
        send.enabled = bool(context.window_manager.blender_chat_input.strip() or STATE.attachments) and not STATE.busy
        send.operator("blender_chat.send", text="Send", icon='EXPORT')
        if not prefs.send_images:
            hint = layout.row()
            hint.active = False
            hint.label(text="Images off (Advanced > Send Images)", icon='IMAGE_DATA')

        row = layout.row(align=True)
        usage = STATE.usage
        if usage["input"] or usage["output"]:
            cached = usage["cache_read"]
            row.label(text="in {:s}{:s}  out {:s}".format(
                _fmt_tokens(usage["input"]), " (" + _fmt_tokens(cached) + " cached)" if cached else "",
                _fmt_tokens(usage["output"])))
        row.operator("blender_chat.clear", text="", icon='TRASH')

        pick = layout.row(align=True)
        pick.prop(prefs, "model_choice", text="")
        pick.prop(prefs, "effort", text="")
        if prefs.model_id == 'CUSTOM':
            layout.prop(prefs, "custom_model", text="", placeholder="Model ID")
        _effort, effort_note = prefs_mod.effective_effort(prefs)
        if effort_note:
            hint = layout.row()
            hint.active = False
            hint.label(text=effort_note, icon='INFO')
        if prefs.session_mode in {'FRESH', 'NONE'} and STATE.entries:
            hint = layout.row()
            hint.active = False
            hint.label(text="No memory: each message starts from scratch" if prefs.session_mode == 'NONE'
                       else "Recap only: the model sees your last 2 messages", icon='LOOP_BACK')
        tokens = STATE.context.get("tokens", 0)
        limit = prefs_mod.compact_threshold(prefs)
        if tokens and tokens > limit and prefs.session_mode not in {'FRESH', 'NONE'}:
            warn = layout.row()
            if prefs.auto_compact:
                warn.active = False
                warn.label(text="Long chat (~{:s}): next message starts from a summary".format(_fmt_tokens(tokens)),
                           icon='INFO')
            else:
                warn.alert = True
                warn.label(text="Context is large (~{:s})".format(_fmt_tokens(tokens)), icon='ERROR')
                warn.operator("blender_chat.compact", text="", icon='SORTSIZE')


class _UsageMixin:
    bl_label = "Usage"

    def draw(self, context):
        layout = self.layout
        prefs = prefs_mod.get_prefs(context)
        active = prefs.provider if prefs is not None else "CLAUDE"
        order = [active] + [p for p in ("CLAUDE", "CODEX") if p != active]
        shown = False
        for provider in order:
            data = STATE.limits.get(provider)
            msg = _usage_msg.get(provider)
            if data is None and msg is None and provider != active:
                continue
            shown = True
            box = layout.box()
            title = _PROVIDER_LABEL[provider]
            if data and data.get("plan"):
                title += " ({:s})".format(data["plan"])
            row = box.row(align=True)
            row.label(text=title)
            if data:
                row.label(text=_fmt_age(data["updated"]))
            op = row.operator("blender_chat.refresh_usage", text="", icon='FILE_REFRESH')
            op.provider = provider
            if data:
                for win in data["windows"]:
                    pct = int(round(win["used"] * 100))
                    text = "{:s} {:d}%".format(win["label"], pct)
                    reset = _fmt_reset(win.get("resets_at"))
                    if reset:
                        text += "  " + reset
                    box.progress(factor=max(0.0, min(1.0, win["used"])), type='BAR', text=text)
            elif msg is None:
                box.label(text="No data yet. Send a message or refresh.")
            if msg:
                box.label(text=msg, icon='INFO')
        if not shown:
            layout.label(text="No usage data yet.")


class _SessionMixin:
    bl_label = "Session"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        prefs = prefs_mod.get_prefs(context)
        if prefs is None:
            return
        layout.prop(prefs, "session_mode", text="")
        saved = bool(bpy.data.filepath)
        if prefs.session_mode == 'REMEMBER':
            if saved:
                layout.label(text="Saved with this .blend", icon='FILE_BLEND')
            else:
                layout.label(text="Temporary until you save the .blend", icon='TIME')
        elif prefs.session_mode == 'RUN':
            layout.label(text="Kept only while Blender is open", icon='TIME')
        elif prefs.session_mode == 'NONE':
            layout.label(text="Nothing from earlier messages is sent", icon='LOOP_BACK')
        else:
            layout.label(text="Only your last 2 messages are recapped", icon='LOOP_BACK')

        ctx = STATE.context
        tokens = ctx.get("tokens", 0)
        if tokens:
            text = "Context ~{:s}".format(_fmt_tokens(tokens))
            if ctx.get("window"):
                text += " ({:d}% of {:s})".format(int(100 * tokens / ctx["window"]), _fmt_tokens(ctx["window"]))
            row = layout.row()
            row.alert = tokens > prefs.context_warn_tokens
            row.label(text=text, icon='ERROR' if row.alert else 'INFO')

        if prefs.session_mode not in {'FRESH', 'NONE'}:
            row = layout.row(align=True)
            row.enabled = bool(STATE.entries) and not STATE.compact_requested
            row.operator("blender_chat.compact", text="Summary pending" if STATE.compact_requested
                         else "Summarize Now", icon='SORTSIZE')

        row = layout.row(align=True)
        row.operator("blender_chat.clear", text="New Session", icon='FILE_REFRESH')
        row.operator("blender_chat.open_transcript", text="Transcript", icon='TEXT')

        box = layout.box()
        box.label(text="Project notes", icon='BOOKMARKS')
        width = _wrap_width(context)
        for i, note in enumerate(list(STATE.notes)):
            row = box.row(align=True)
            col = row.column(align=True)
            for line in textwrap.wrap(note, max(12, width - 4)) or [""]:
                col.label(text=line)
            row.operator("blender_chat.remove_note", text="", icon='X').index = i
        if not STATE.notes:
            dim = box.column()
            dim.active = False
            dim.label(text="None yet. The assistant adds notes when")
            dim.label(text="you state a lasting preference, or add one:")
        box.prop(context.window_manager, "blender_chat_note_input", text="", placeholder="Add a note...")


class _SettingsMixin:
    bl_label = "Advanced"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        """Only the settings people change. The rest are partially deprecated: see prefs.HIDDEN_SETTINGS."""
        layout = self.layout
        prefs = prefs_mod.get_prefs(context)
        if prefs is None:
            return
        col = layout.column()
        col.prop(prefs, "build_mode")
        col.prop(prefs, "provider")
        col.prop(prefs, "transport")
        if prefs.transport == 'CLI':
            row = layout.row(align=True)
            row.operator("blender_chat.cli_login", text="Log in...", icon='URL').provider = prefs.provider
            row.operator("blender_chat.cli_status", text="Check").provider = prefs.provider
            if prefs.provider == 'CODEX':
                row.operator("blender_chat.refresh_models", text="", icon='FILE_REFRESH')
            msg = _auth_msg.get(prefs.provider)
            if msg:
                hint = layout.row()
                hint.active = False
                hint.label(text=_snippet(msg, 48))
        else:
            op = layout.operator("preferences.addon_show", text="API Keys...", icon='KEY_HLT')
            op.module = __package__ or ""

        col = layout.column()
        col.prop(prefs, "ask_before_run")
        col.prop(prefs, "send_images")


class _ToolsMixin:
    bl_label = "Tools"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        prefs = prefs_mod.get_prefs(context)
        if prefs is None:
            return

        grid = layout.grid_flow(row_major=True, columns=2, align=True)
        for key, (label, _fn) in tools.PRESETS.items():
            grid.operator("blender_chat.tool_preset", text=label).preset = key

        box = layout.box()
        box.prop(prefs, "use_mcp")
        if prefs.use_mcp:
            box.prop(prefs, "mcp_url", text="")
            row = box.row(align=True)
            row.label(text=tools.mcp_status(), icon='LINKED')
            row.operator("blender_chat.refresh_mcp", text="", icon='FILE_REFRESH')
        row = box.row()
        row.enabled = prefs.use_mcp
        row.prop(prefs, "script_backend", text="")
        if not prefs.use_mcp and prefs.script_backend == 'MCP':
            hint = box.row()
            hint.active = False
            hint.label(text="MCP is off: scripts run in this add-on", icon='INFO')

        dbox = layout.box()
        found = docs_mod.find_docs_dir(prefs.docs_path)
        dbox.label(text="Docs found" if found else "Docs not found", icon='CHECKMARK' if found else 'ERROR')
        dbox.prop(prefs, "docs_path", text="")

        toggles = {t.name: t for t in prefs.tool_toggles}
        specs = [s for s in tools.all_tools() if prefs.use_mcp or s.source != "mcp"]
        for cat_id, cat_label in tools.CATEGORIES:
            group = [s for s in specs if s.category == cat_id and s.name in toggles]
            if not group:
                continue
            cbox = layout.box()
            cbox.label(text=cat_label)
            col = cbox.column(align=True)
            for spec in group:
                row = col.row(align=True)
                row.prop(toggles[spec.name], "enabled", text=spec.name)
                if not spec.read_only:
                    row.label(text="", icon='ERROR')


def _make_panels(space_type, region_type, suffix, extra):
    main_id = "BLENDER_CHAT_PT_main_" + suffix
    base = {"bl_space_type": space_type, "bl_region_type": region_type}
    base.update(extra)
    main = type(main_id, (_MainMixin, bpy.types.Panel), dict(base, bl_idname=main_id))
    usage = type("BLENDER_CHAT_PT_usage_" + suffix, (_UsageMixin, bpy.types.Panel),
                 dict(base, bl_parent_id=main_id))
    session = type("BLENDER_CHAT_PT_session_" + suffix, (_SessionMixin, bpy.types.Panel),
                   dict(base, bl_parent_id=main_id))
    settings = type("BLENDER_CHAT_PT_settings_" + suffix, (_SettingsMixin, bpy.types.Panel),
                    dict(base, bl_parent_id=main_id))
    tools_panel = type("BLENDER_CHAT_PT_tools_" + suffix, (_ToolsMixin, bpy.types.Panel),
                       dict(base, bl_parent_id=main_id))
    return [main, usage, session, settings, tools_panel]


_classes = [
    CHAT_OT_compose, CHAT_OT_send, CHAT_OT_stop, CHAT_OT_clear, CHAT_OT_approval, CHAT_OT_goto_turn, CHAT_OT_toggle_view,
    CHAT_OT_attach_file, CHAT_OT_attach_clipboard, CHAT_OT_attach_window, CHAT_OT_remove_attachment, CHAT_MT_attach,
    CHAT_OT_paste_image, CHAT_OT_reveal, CHAT_OT_show_nodes, CHAT_OT_open_transcript, CHAT_OT_remove_note,
    CHAT_OT_view_code, CHAT_OT_refresh_mcp, CHAT_OT_refresh_usage, CHAT_OT_preset, CHAT_MT_turns,
    CHAT_OT_cli_login, CHAT_OT_cli_status, CHAT_OT_refresh_models, CHAT_OT_retry, CHAT_OT_compact,
]
_classes += _make_panels("VIEW_3D", "UI", "view3d", {"bl_category": "Chat"})
# (No Properties-editor copy: in Blender 5.x its Tool tab only mirrors the 3D View's "Tool" sidebar panels, so a
# PROPERTIES / bl_context="tool" panel was registered but never shown.)


_keymaps = []


def _register_keymaps():
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is None:
        return
    # This generic keymap is attached to the 3D View regions, so Ctrl+V is only claimed there, and the operator's
    # poll hands the event back everywhere except over the Chat panel.
    for name, space in (("3D View Generic", 'VIEW_3D'),):
        km = kc.keymaps.new(name=name, space_type=space)
        kmi = km.keymap_items.new("blender_chat.paste_image", 'V', 'PRESS', ctrl=True)
        _keymaps.append((km, kmi))


def register():
    global _previews
    _previews = bpy.utils.previews.new()
    bpy.types.WindowManager.blender_chat_input = StringProperty(
        name="Message", description="The message being written in the Chat panel's message box")
    bpy.types.WindowManager.blender_chat_note_input = StringProperty(
        name="Note", description="A lasting project note the assistant will see on every message",
        update=_on_note_input)
    for cls in _classes:
        bpy.utils.register_class(cls)
    if hasattr(bpy.types, "FileHandler"):
        bpy.utils.register_class(CHAT_FH_images)
    _register_keymaps()
    mainthread.add_pump_hook(_tick)


def unregister():
    global _previews
    COMPOSE["active"] = False  # ends a running message-box modal
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (RuntimeError, ReferenceError):
            pass
    _keymaps.clear()
    if hasattr(bpy.types, "FileHandler"):
        try:
            bpy.utils.unregister_class(CHAT_FH_images)
        except RuntimeError:
            pass
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.WindowManager.blender_chat_input
    del bpy.types.WindowManager.blender_chat_note_input
