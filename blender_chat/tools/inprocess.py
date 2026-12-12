# SPDX-License-Identifier: GPL-3.0-or-later
"""
Tools implemented inside Blender and executed on the main thread.

``execute_script`` is local by default: the add-on already lives in Blender, so it can
``exec`` generated code directly instead of round-tripping through a socket.
The scene summary follows the Blender Lab MCP tool-code (GPL-3.0-or-later,
Blender Authors), reshaped into a compact text form to save tokens.
"""

import base64
import json
import os
import tempfile
import traceback

from .base import ToolResult, ToolSpec

__all__ = ("local_tools", "execute_script")

_EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}

# chat_state installs callables here so this module never has to import it.
NOTE_HOOK = [None]
CHANGE_HOOK = [None]  # receives each script's scene change record (see scene_context.diff)


def _clip(text, limit):
    if limit and len(text) > limit:
        return text[:limit] + "\n...[truncated {:d} chars]".format(len(text) - limit)
    return text


def _json(value, limit):
    return _clip(json.dumps(value, default=repr, separators=(",", ":")), limit)


# -----------------------------------------------------------------------------
# execute_script

def execute_script(args, max_chars=8000, undo_label="Chat script"):
    import bpy
    from .sandbox import Guard

    code = args.get("code", "")
    if not isinstance(code, str) or not code.strip():
        return ToolResult("No code provided.", is_error=True)

    from . import gn_helpers
    from .. import scene_context

    try:
        before = scene_context.capture()
    except Exception:  # pylint: disable=broad-exception-caught
        before = None
    namespace = {"result": {}, "bpy": bpy, "gn": gn_helpers}
    error = None
    try:
        bpy.ops.ed.undo_push(message="Before chat script")
    except Exception:  # pylint: disable=broad-exception-caught
        pass
    with Guard() as guard:
        try:
            exec(compile(code, "<chat-script>", "exec"), namespace)  # pylint: disable=exec-used
        except Exception:  # pylint: disable=broad-exception-caught
            error = traceback.format_exc()

    try:
        bpy.ops.ed.undo_push(message=undo_label)
    except Exception:  # pylint: disable=broad-exception-caught
        pass

    parts = []
    if error:
        parts.append("ERROR:\n" + error)
    else:
        result = namespace.get("result")
        if result not in ({}, None):
            parts.append("result: " + _json(result, max_chars))
        else:
            parts.append("OK (no result returned)")
    out, err = guard.stdout.getvalue(), guard.stderr.getvalue()
    if out:
        parts.append("stdout:\n" + out)
    if err:
        parts.append("stderr:\n" + err)
    changes = _changes_since(before, scene_context)
    if changes:
        # Tell the model exactly what happened (no follow-up inspection call needed) and log it for later turns.
        parts.append("scene changes: " + scene_context.describe_changes(changes))
        if CHANGE_HOOK[0] is not None:
            CHANGE_HOOK[0](changes)
    return ToolResult(_clip("\n".join(parts), max_chars * 2), is_error=bool(error))


def _changes_since(before, scene_context):
    if before is None:
        return {}
    try:
        return scene_context.diff(before, scene_context.capture())
    except Exception:  # pylint: disable=broad-exception-caught
        return {}


# -----------------------------------------------------------------------------
# get_objects_summary

def _tree_lines(lc, depth, lines, max_objects):
    col = lc.collection
    flags = []
    if lc.exclude:
        flags.append("excluded")
    if col.hide_viewport:
        flags.append("hidden")
    lines.append("{:s}[{:s}]{:s}".format("  " * depth, col.name, " (" + ",".join(flags) + ")" if flags else ""))
    objs = sorted(col.objects, key=lambda o: o.name)
    for obj in objs[:max_objects]:
        f = []
        if obj.select_get():
            f.append("sel")
        if not obj.visible_get():
            f.append("hid")
        extra = " <-" + obj.parent.name if obj.parent else ""
        lines.append("{:s}- {:s} ({:s}){:s}{:s}".format(
            "  " * (depth + 1), obj.name, obj.type, extra, " [" + ",".join(f) + "]" if f else ""))
    if len(objs) > max_objects:
        lines.append("{:s}... {:d} more objects".format("  " * (depth + 1), len(objs) - max_objects))
    for child in sorted(lc.children, key=lambda c: c.name):
        _tree_lines(child, depth + 1, lines, max_objects)


def get_objects_summary(_args, max_chars=8000):
    import bpy

    ctx = bpy.context
    view_layer = ctx.view_layer
    active = view_layer.objects.active
    # View-layer APIs only: this runs from a timer, where context.selected_objects / context.mode are missing.
    selected = [o.name for o in view_layer.objects if o.select_get()]
    lines = [
        "scene: {:s}".format(ctx.scene.name),
        "active: {:s} mode: {:s}".format(active.name if active else "none", active.mode if active else "OBJECT"),
        "camera: {:s}".format(ctx.scene.camera.name if ctx.scene.camera else "none"),
        "selected: " + (", ".join(selected[:30]) or "none"),
        "",
    ]
    _tree_lines(view_layer.layer_collection, 0, lines, 200)
    return ToolResult(_clip("\n".join(lines), max_chars))


# -----------------------------------------------------------------------------
# get_object_detail_summary

def get_object_detail_summary(args, max_chars=8000):
    import bpy

    name = args.get("name", "")
    obj = bpy.data.objects.get(name)
    if obj is None:
        return ToolResult("No object named {!r}.".format(name), is_error=True)

    def r(values):
        return [round(v, 4) for v in values]

    info = {
        "name": obj.name,
        "type": obj.type,
        "location": r(obj.location),
        "rotation_euler": r(obj.rotation_euler),
        "scale": r(obj.scale),
        "dimensions": r(obj.dimensions),
        "parent": obj.parent.name if obj.parent else None,
        "children": [c.name for c in obj.children],
        "data": obj.data.name if obj.data else None,
        "collections": [c.name for c in obj.users_collection],
        "visible": obj.visible_get(),
        "modifiers": [{"name": m.name, "type": m.type, "show_viewport": m.show_viewport} for m in obj.modifiers],
        "constraints": [{"name": c.name, "type": c.type} for c in obj.constraints],
        "materials": [s.material.name if s.material else None for s in obj.material_slots],
    }
    if obj.type == 'MESH':
        info["mesh"] = {
            "vertices": len(obj.data.vertices),
            "edges": len(obj.data.edges),
            "polygons": len(obj.data.polygons),
        }
    return ToolResult(_json(info, max_chars))


# -----------------------------------------------------------------------------
# Screenshots

def _downscale_png_b64(path, max_dimension):
    import bpy

    img = bpy.data.images.load(path)
    try:
        w, h = img.size
        scale = min(1.0, float(max_dimension) / float(max(w, h)))
        if scale < 1.0:
            img.scale(max(1, int(w * scale)), max(1, int(h * scale)))
            out = path + ".small.png"
            img.filepath_raw = out
            img.file_format = 'PNG'
            img.save()
            path = out
    finally:
        bpy.data.images.remove(img)
    with open(path, "rb") as fh:
        return base64.b64encode(fh.read()).decode("ascii")


def get_screenshot_of_window(args, default_max_dimension=768):
    import bpy

    if bpy.app.background:
        return ToolResult("Screenshots are not available in background mode.", is_error=True)
    max_dim = int(args.get("max_dimension") or default_max_dimension)
    max_dim = max(128, min(max_dim, 2048))
    with tempfile.TemporaryDirectory(prefix="blender_chat_") as tmp:
        path = os.path.join(tmp, "screenshot.png")
        try:
            bpy.ops.screen.screenshot(filepath=path)
        except RuntimeError as ex:
            return ToolResult("Screenshot failed: {!s}".format(ex), is_error=True)
        data = _downscale_png_b64(path, max_dim)
    return ToolResult("Screenshot of the Blender window (max {:d}px).".format(max_dim), image_b64=data)


# -----------------------------------------------------------------------------
# remember

def remember(args):
    note = (args.get("note") or "").strip() if isinstance(args.get("note"), str) else ""
    if not note:
        return ToolResult("No note provided.", is_error=True)
    hook = NOTE_HOOK[0]
    if hook is None:
        return ToolResult("Notes are not available.", is_error=True)
    return ToolResult(hook(note))


# -----------------------------------------------------------------------------

def local_tools():
    return [
        ToolSpec(
            name="remember",
            description=(
                "Save a short durable note about this project (style, units, naming rules, things not to touch). "
                "Notes are shown to you at the start of every message and saved with the .blend. Keep each note under "
                "200 characters. Never store secrets."
            ),
            schema={
                "type": "object",
                "properties": {"note": {"type": "string", "description": "One short note."}},
                "required": ["note"],
                "additionalProperties": False,
            },
            category="MEMORY", read_only=True, source="local", run=remember,
        ),
        ToolSpec(
            name="execute_script",
            description=(
                "Run Python (bpy) code inside the open Blender session. Use this to create or modify scene data. "
                "To return data, assign a JSON-serialisable dict to a variable named `result`. "
                "A Geometry Nodes helper module `gn` is preinstalled (call gn.help() for its API). "
                "Keep scripts small and focused, and batch related edits into one script. The result lists the scene "
                "changes the script made, so no follow-up inspection is needed to confirm them."
            ),
            schema={
                "type": "object",
                "properties": {"code": {"type": "string", "description": "Python code to execute."}},
                "required": ["code"],
                "additionalProperties": False,
            },
            category="RUN", read_only=False, source="local", run=execute_script,
        ),
        ToolSpec(
            name="get_objects_summary",
            description="Compact tree of collections and objects, plus active object, mode, camera and selection.",
            schema=_EMPTY, category="SCENE", source="local", run=get_objects_summary,
        ),
        ToolSpec(
            name="get_object_detail_summary",
            description="Transforms, parent/children, modifiers, constraints, materials and mesh counts for one object.",
            schema={
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Exact object name."}},
                "required": ["name"],
                "additionalProperties": False,
            },
            category="SCENE", source="local", run=get_object_detail_summary,
        ),
        ToolSpec(
            name="get_screenshot_of_window",
            description=(
                "Screenshot of the Blender window as an image. Costs many tokens; use only when the visual result "
                "matters, not to read data that a summary tool can return."
            ),
            schema={
                "type": "object",
                "properties": {
                    "max_dimension": {"type": "integer", "description": "Longest side in pixels (128-2048). Default 768."}
                },
                "additionalProperties": False,
            },
            category="VISION", source="local", run=get_screenshot_of_window,
        ),
    ]
