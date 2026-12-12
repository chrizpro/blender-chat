# SPDX-License-Identifier: GPL-3.0-or-later
"""
Cheap scene awareness computed with the Blender API instead of model tool calls.

- ``capture()`` takes a compact fingerprint of objects and materials (main thread only).
- ``diff(before, after)`` turns two fingerprints into a change record: created / deleted / renamed / modified.
- ``brief(...)`` builds the short "scene context" block sent with every message: mode, active object, selection
  and what the assistant changed recently. This lets "make it red" resolve to the cube made one message ago,
  without the model spending a tool call (and its tokens) on looking around first.

Only ``capture`` and ``selection`` touch ``bpy``; the rest is pure and unit-tested.
"""

__all__ = ("capture", "selection", "diff", "describe_changes", "merge_changes", "brief", "MAX_OBJECTS")

MAX_OBJECTS = 5000  # Fingerprinting stops here so huge scenes stay fast.


def _r(values, nd=3):
    return tuple(round(float(v), nd) for v in values)


def _material_color(mat):
    """Base Color of the first Principled BSDF, else the viewport color (rounded)."""
    try:
        if mat.use_nodes and mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    sock = node.inputs.get("Base Color")
                    if sock is not None and not sock.is_linked:
                        return _r(sock.default_value, 2)
                    return "linked"
        return _r(mat.diffuse_color, 2)
    except (AttributeError, TypeError):
        return None


def capture():
    """Fingerprint of the scene: ``{"objects": {ptr: {...}}, "materials": {ptr: {...}}}``. Main thread only."""
    import bpy

    objects = {}
    for i, obj in enumerate(bpy.data.objects):
        if i >= MAX_OBJECTS:
            break
        data = obj.data
        item = {
            "name": obj.name,
            "type": obj.type,
            "loc": _r(obj.location),
            "rot": _r(obj.rotation_euler),
            "scale": _r(obj.scale),
            "dims": _r(obj.dimensions),
            "parent": obj.parent.name if obj.parent else "",
            "hidden": bool(obj.hide_viewport or obj.hide_get()) if obj.name in bpy.context.view_layer.objects else True,
            "materials": tuple(s.material.name if s.material else "" for s in obj.material_slots),
            "modifiers": tuple(m.name for m in obj.modifiers),
            "data": data.name if data is not None else "",
        }
        if obj.type == 'MESH' and data is not None:
            item["verts"] = len(data.vertices)
        elif obj.type == 'LIGHT' and data is not None:
            item["light"] = (round(float(getattr(data, "energy", 0.0)), 2), _r(data.color, 2))
        objects[obj.as_pointer()] = item
    materials = {}
    for mat in bpy.data.materials:
        materials[mat.as_pointer()] = {"name": mat.name, "color": _material_color(mat)}
    return {"objects": objects, "materials": materials}


def selection():
    """``{"active": name, "selected": [names], "mode": str}`` for the current view layer. Main thread only."""
    import bpy

    # View-layer APIs only: screen members such as context.selected_objects / context.mode are missing in timer
    # callbacks, which is where the main-thread pump runs.
    try:
        objects = bpy.context.view_layer.objects
        active = objects.active
        selected = [o.name for o in objects if o.select_get()]
    except (AttributeError, RuntimeError):
        active, selected = None, []
    mode = active.mode if active is not None and getattr(active, "mode", "") else "OBJECT"
    return {"active": active.name if active else "", "selected": selected, "mode": mode}


_FIELD_LABELS = {
    "loc": "location", "rot": "rotation", "scale": "scale", "dims": "size", "parent": "parent", "hidden": "visibility",
    "materials": "material", "modifiers": "modifiers", "data": "data", "verts": "geometry", "light": "light",
}


def diff(before, after):
    """Change record between two ``capture()`` results (pure)."""
    b_obj, a_obj = before.get("objects", {}), after.get("objects", {})
    created = [a_obj[p]["name"] + " (" + a_obj[p]["type"].lower() + ")" for p in a_obj if p not in b_obj]
    deleted = [b_obj[p]["name"] for p in b_obj if p not in a_obj]
    renamed, modified = [], {}
    for ptr in a_obj.keys() & b_obj.keys():
        old, new = b_obj[ptr], a_obj[ptr]
        if old["name"] != new["name"]:
            renamed.append("{:s} -> {:s}".format(old["name"], new["name"]))
        fields = [_FIELD_LABELS.get(k, k) for k in new if k != "name" and old.get(k) != new.get(k)]
        if "size" in fields and ("scale" in fields or "geometry" in fields):
            fields.remove("size")  # size follows from scale/geometry; say it once
        if fields:
            modified[new["name"]] = fields
    # A material whose color changed counts as a change to every object that uses it.
    b_mat, a_mat = before.get("materials", {}), after.get("materials", {})
    changed_mats = {a_mat[p]["name"] for p in a_mat.keys() & b_mat.keys() if a_mat[p]["color"] != b_mat[p]["color"]}
    if changed_mats:
        for item in a_obj.values():
            if changed_mats.intersection(item.get("materials", ())):
                fields = modified.setdefault(item["name"], [])
                if "material" not in fields:
                    fields.append("material")
    out = {}
    if created:
        out["created"] = sorted(created)
    if deleted:
        out["deleted"] = sorted(deleted)
    if renamed:
        out["renamed"] = sorted(renamed)
    if modified:
        out["modified"] = {k: modified[k] for k in sorted(modified)}
    return out


def merge_changes(total, new):
    """Fold one script's change record into the turn's running record (pure, returns a new dict)."""
    total = {k: (dict(v) if isinstance(v, dict) else list(v)) for k, v in (total or {}).items()}
    for key in ("created", "deleted", "renamed"):
        for name in new.get(key, ()):
            total.setdefault(key, [])
            if name not in total[key]:
                total[key].append(name)
    for name, fields in (new.get("modified") or {}).items():
        cur = total.setdefault("modified", {}).setdefault(name, [])
        cur.extend(f for f in fields if f not in cur)
    return total


def describe_changes(changes, limit=8):
    """One short line such as ``created Cube (mesh); modified Light (light)``."""
    if not changes:
        return ""
    parts = []

    def names(items):
        items = list(items)
        text = ", ".join(items[:limit])
        return text + (" +{:d} more".format(len(items) - limit) if len(items) > limit else "")

    if changes.get("created"):
        parts.append("created " + names(changes["created"]))
    if changes.get("modified"):
        mods = ["{:s} ({:s})".format(n, ", ".join(f)) for n, f in changes["modified"].items()]
        parts.append("modified " + names(mods))
    if changes.get("renamed"):
        parts.append("renamed " + names(changes["renamed"]))
    if changes.get("deleted"):
        parts.append("deleted " + names(changes["deleted"]))
    return "; ".join(parts)


def brief(sel, recent, selection_changed, object_count=None, max_selected=10):
    """
    The scene-context block sent with each message (pure).

    *sel*: ``selection()`` result. *recent*: ``[(turn_number, changes_dict), ...]`` oldest first.
    *selection_changed*: the user changed the selection since the assistant's last reply.
    """
    lines = ["[Scene context, computed by the add-on just now]"]
    head = "mode: {:s}".format(sel.get("mode", "OBJECT"))
    if object_count is not None:
        head += "; objects: {:d}".format(object_count)
    lines.append(head)
    lines.append("active object: {:s}".format(sel.get("active") or "none"))
    selected = sel.get("selected") or []
    if selected:
        extra = " +{:d} more".format(len(selected) - max_selected) if len(selected) > max_selected else ""
        lines.append("selected: " + ", ".join(selected[:max_selected]) + extra)
    else:
        lines.append("selected: none")
    if recent:
        lines.append("your recent changes (newest last):")
        for number, changes in recent:
            text = describe_changes(changes, limit=6)
            if text:
                lines.append("- message {:d}: {:s}".format(number, text))
    if selection_changed:
        hint = "The user changed the selection since your last reply, so 'it'/'this'/'that' most likely means the " \
               "active/selected object(s)."
    elif recent:
        hint = "Unless the user names something else, 'it'/'this'/'that' most likely means what you created or " \
               "changed most recently (it is also the active object if the user has not changed the selection)."
    else:
        hint = "'It'/'this'/'that' most likely means the active/selected object(s)."
    lines.append(hint + " Ask only if it is genuinely ambiguous.")
    return "\n".join(lines)
