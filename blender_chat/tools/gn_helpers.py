# SPDX-License-Identifier: GPL-3.0-or-later
"""
Geometry Nodes helpers, preinstalled as ``gn`` inside ``execute_script``.

They exist because raw node-graph code is where generated scripts fail most: node ids, socket
names/identifiers and layout. The helpers resolve nodes by their UI label, link sockets by name,
expose group inputs as modifier sliders, tidy the layout and let the script verify the result.
"""

import bpy

__all__ = (
    "new_group", "add_input", "add_output", "inp", "out", "node", "link", "set", "apply",
    "layout", "describe", "check", "find", "sockets", "set_input", "help", "begin_turn", "reveal",
)

_SOCKET_TYPES = {
    "float": "NodeSocketFloat", "int": "NodeSocketInt", "bool": "NodeSocketBool", "vector": "NodeSocketVector",
    "color": "NodeSocketColor", "string": "NodeSocketString", "geometry": "NodeSocketGeometry",
    "object": "NodeSocketObject", "collection": "NodeSocketCollection", "material": "NodeSocketMaterial",
    "rotation": "NodeSocketRotation", "matrix": "NodeSocketMatrix", "image": "NodeSocketImage",
}

_ALLOWED_PREFIXES = ("GeometryNode", "FunctionNode", "ShaderNode", "NodeGroup", "NodeReroute", "NodeFrame")
_PRIORITY = {"GeometryNode": 0, "FunctionNode": 1, "NodeGroup": 2, "NodeReroute": 2, "NodeFrame": 2, "ShaderNode": 3}
_catalog = None  # [(label, idname)]
_applied = []  # names of objects that got a Geometry Nodes modifier during the current chat turn


def _nodes():
    global _catalog
    if _catalog is None:
        found = []
        for name in dir(bpy.types):
            cls = getattr(bpy.types, name, None)
            try:
                if isinstance(cls, type) and issubclass(cls, bpy.types.NodeInternal):
                    idname = getattr(cls, "bl_idname", name)
                    if idname.startswith(_ALLOWED_PREFIXES):
                        found.append((cls.bl_rna.name, idname))
            except (TypeError, AttributeError):
                continue
        _catalog = found
    return _catalog


def _priority(idname):
    for prefix, rank in _PRIORITY.items():
        if idname.startswith(prefix):
            return rank
    return 9


def find(query, limit=12):
    """List ``"Label (idname)"`` for node types whose label contains *query* (case-insensitive)."""
    q = query.lower()
    hits = sorted((lab, idn) for lab, idn in _nodes() if q in lab.lower() or q in idn.lower())
    return ["{:s} ({:s})".format(lab, idn) for lab, idn in hits[:limit]]


def _resolve(kind):
    if hasattr(bpy.types, kind):
        return kind
    q = kind.strip().lower()
    exact = sorted((_priority(i), i) for lab, i in _nodes() if lab.lower() == q)
    if exact:
        return exact[0][1]
    part = sorted((_priority(i), lab, i) for lab, i in _nodes() if q in lab.lower())
    if len(part) == 1:
        return part[0][2]
    hint = ", ".join("{:s} ({:s})".format(lab, i) for _p, lab, i in part[:8]) or "no matches"
    raise ValueError("Unknown or ambiguous node {!r}. Candidates: {:s}. Use gn.find('text') to search.".format(kind, hint))


# -----------------------------------------------------------------------------
# Groups and interface

def add_input(group, name, type="float", default=None, min=None, max=None, description=""):  # pylint: disable=redefined-builtin
    """Add an input to the group interface. It becomes a slider/field in the modifier panel."""
    item = group.interface.new_socket(name=name, in_out='INPUT', socket_type=_SOCKET_TYPES.get(type, type))
    if default is not None and hasattr(item, "default_value"):
        item.default_value = default
    if min is not None and hasattr(item, "min_value"):
        item.min_value = min
    if max is not None and hasattr(item, "max_value"):
        item.max_value = max
    if description:
        item.description = description
    return item


def add_output(group, name, type="geometry"):
    return group.interface.new_socket(name=name, in_out='OUTPUT', socket_type=_SOCKET_TYPES.get(type, type))


def new_group(name, inputs=(), outputs=(), geometry_in=True, geometry_out=True):
    """
    Create a Geometry Nodes group with Group Input/Output nodes.

    ``inputs``: tuples ``(name, type[, default[, min[, max]]])`` with type one of
    float, int, bool, vector, color, string, object, collection, material, rotation.
    A ``Geometry`` input/output is added unless disabled.
    """
    group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    if geometry_in:
        add_input(group, "Geometry", "geometry")
    for spec in inputs:
        add_input(group, *spec)
    if geometry_out:
        add_output(group, "Geometry", "geometry")
    for spec in outputs:
        add_output(group, *spec)
    group.nodes.new('NodeGroupInput').location = (-300, 0)
    group.nodes.new('NodeGroupOutput').location = (600, 0)
    return group


def inp(group):
    """The Group Input node."""
    return next(n for n in group.nodes if n.bl_idname == 'NodeGroupInput')


def out(group):
    """The Group Output node."""
    return next(n for n in group.nodes if n.bl_idname == 'NodeGroupOutput')


# -----------------------------------------------------------------------------
# Nodes and sockets

def _visible(sockets):
    return [s for s in sockets if s.enabled and not getattr(s, "hide", False) and s.name != ""]


def sockets(node_, side="both"):
    """Readable list of a node's visible sockets, for debugging: ``["in 0: Size", "out 0: Mesh"]``."""
    lines = []
    if side in ("both", "in"):
        lines += ["in {:d}: {:s}".format(i, s.name) for i, s in enumerate(_visible(node_.inputs))]
    if side in ("both", "out"):
        lines += ["out {:d}: {:s}".format(i, s.name) for i, s in enumerate(_visible(node_.outputs))]
    return lines


def _pick(node_, key, side):
    collection = node_.inputs if side == "in" else node_.outputs
    vis = _visible(collection)
    if isinstance(key, bpy.types.NodeSocket):
        return key
    if key is None:
        if not vis:
            raise KeyError("{:s} has no {:s}put sockets".format(node_.name, side))
        return vis[0]
    if isinstance(key, int):
        return vis[key]
    if isinstance(key, tuple):  # (name, n): the n-th socket with that name, e.g. ("Value", 1) on Math
        name, nth = key
        matches = [s for s in vis if s.name.lower() == name.lower()]
        if nth < len(matches):
            return matches[nth]
    else:
        low = str(key).lower()
        for s in vis:
            if s.name.lower() == low or s.identifier.lower() == low:
                return s
    raise KeyError("{:s} has no {:s}put socket {!r}. Available: {:s}".format(
        node_.name, side, key, "; ".join(sockets(node_, side))))


def set(node_, key, value):  # pylint: disable=redefined-builtin
    """Set an unconnected input's default value by socket name (or index)."""
    sock = _pick(node_, key, "in")
    sock.default_value = value
    return node_


def node(group, kind, name=None, location=None, **settings):
    """
    Add a node by UI label or idname, e.g. ``gn.node(g, "Instance on Points")``.

    ``settings`` are node properties (``operation="MULTIPLY"``, ``data_type="FLOAT"``,
    ``domain="POINT"``) or input default values by socket name (``Size=(1, 1, 1)``;
    use ``gn.set`` for names that are not valid keywords).
    """
    n = group.nodes.new(_resolve(kind))
    if name:
        n.name = name
        n.label = name
    if location is not None:
        n.location = location
    for key, value in settings.items():
        if hasattr(n, key) and not key.isupper() and key not in {s.name for s in n.inputs}:
            setattr(n, key, value)
        else:
            set(n, key.replace("_", " "), value)
    return n


def link(from_node, out_key, to_node, in_key):
    """Connect sockets by name or index: ``gn.link(grid, "Mesh", ioP, "Points")``."""
    tree = from_node.id_data
    return tree.links.new(_pick(from_node, out_key, "out"), _pick(to_node, in_key, "in"))


# -----------------------------------------------------------------------------
# Modifier, layout, inspection

def _assign(mod, identifier, value):
    """Set one modifier input. Blender 5.2+ exposes ``mod.properties.inputs.<id>.value``; older builds use ``mod[id]``."""
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if inputs is not None and hasattr(inputs, identifier):
        getattr(inputs, identifier).value = value
    else:
        mod[identifier] = value


def set_input(mod, name, value):
    """Change a group input on an existing Geometry Nodes modifier by its UI name."""
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "item_type", "") == 'SOCKET' and item.in_out == 'INPUT' and item.name == name:
            _assign(mod, item.identifier, value)
            mod.id_data.update_tag()
            return mod
    names = [i.name for i in mod.node_group.interface.items_tree
             if getattr(i, "item_type", "") == 'SOCKET' and i.in_out == 'INPUT']
    raise KeyError("No group input {!r}. Available: {:s}".format(name, ", ".join(names)))


def apply(obj, group, name="GeometryNodes", values=None):
    """Add a Geometry Nodes modifier to *obj* using *group*; ``values`` maps input names to values."""
    mod = obj.modifiers.new(name, 'NODES')
    mod.node_group = group
    for key, value in (values or {}).items():
        set_input(mod, key, value)
    obj.update_tag()
    if obj.name not in _applied:
        _applied.append(obj.name)
    return mod


def begin_turn():
    """Forget which objects were built in the previous chat turn."""
    del _applied[:]


def reveal():
    """
    Make the object that was built with Geometry Nodes this turn the active, selected object, so its node
    tree shows in the Geometry Nodes editor (which only shows the *active* object). Returns
    ``[{"object", "group"}]`` for everything built this turn; clears the list.
    """
    found = []
    for name in _applied:
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        for mod in obj.modifiers:
            if mod.type == 'NODES' and mod.node_group is not None:
                found.append({"object": obj.name, "group": mod.node_group.name})
                break
    del _applied[:]
    if found:
        target = bpy.data.objects.get(found[-1]["object"])
        view_layer = bpy.context.view_layer
        if target is not None and target.name in view_layer.objects:
            for o in view_layer.objects:
                o.select_set(False)
            target.select_set(True)
            view_layer.objects.active = target
    return found


def layout(group, x_step=280, y_step=170):
    """Arrange nodes left-to-right by dependency depth so the graph is readable."""
    nodes = [n for n in group.nodes if n.bl_idname != 'NodeFrame']
    depth = {n: 0 for n in nodes}
    for _ in range(len(nodes)):
        changed = False
        for lk in group.links:
            a, b = lk.from_node, lk.to_node
            if a in depth and b in depth and depth[b] < depth[a] + 1:
                depth[b] = depth[a] + 1
                changed = True
        if not changed:
            break
    columns = {}
    for n in nodes:
        columns.setdefault(depth[n], []).append(n)
    for d, col in columns.items():
        col.sort(key=lambda n: n.location.y, reverse=True)
        for row, n in enumerate(col):
            n.location = (d * x_step, -row * y_step)
    return group


def describe(group):
    """Compact text description of a group: inputs, nodes with non-default values, links."""
    lines = ["group {!r}".format(group.name)]
    for item in group.interface.items_tree:
        if getattr(item, "item_type", "") == 'SOCKET':
            lines.append("  {:s} {:s} ({:s})".format(item.in_out.lower(), item.name, item.socket_type))
    for n in group.nodes:
        lines.append("  node {:s} [{:s}]".format(n.name, n.bl_idname))
    for lk in group.links:
        lines.append("  {:s}.{:s} -> {:s}.{:s}".format(lk.from_node.name, lk.from_socket.name, lk.to_node.name, lk.to_socket.name))
    return "\n".join(lines)


def check(obj):
    """
    Evaluate *obj* and report what its modifiers produced: mesh counts, real instance count,
    world-space bounds and any node warnings. Use it after ``gn.apply`` to verify the result.
    """
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(depsgraph)
    info = {"object": obj.name}
    mesh = getattr(ev, "data", None)
    if ev.type == 'MESH' and mesh is not None:
        info.update(vertices=len(mesh.vertices), edges=len(mesh.edges), faces=len(mesh.polygons))

    count = 0
    points = []
    for item in depsgraph.object_instances:
        parent = item.parent
        if item.is_instance and parent is not None and parent.original == obj:
            count += 1
            inst = item.object
            for corner in (inst.bound_box if getattr(inst, "bound_box", None) else ()):
                points.append(item.matrix_world @ mathutils_vector(corner))
    if count:
        info["instances"] = count
    if ev.type == 'MESH' and mesh is not None and len(mesh.vertices):
        for v in mesh.vertices:
            points.append(obj.matrix_world @ v.co)
    if points:
        lo = [round(min(p[i] for p in points), 3) for i in range(3)]
        hi = [round(max(p[i] for p in points), 3) for i in range(3)]
        info["bounds_min"], info["bounds_max"] = lo, hi
    info["empty"] = not info.get("vertices") and not count

    warnings = []
    for mod in obj.modifiers:
        if mod.type == 'NODES':
            for w in getattr(mod, "node_warnings", []):
                warnings.append("{:s}: {:s}".format(mod.name, str(getattr(w, "message", w))))
    if warnings:
        info["warnings"] = warnings[:10]
    return info


def mathutils_vector(values):
    import mathutils
    return mathutils.Vector(values)


_HELP = """gn: Geometry Nodes helpers (preinstalled in execute_script)
g = gn.new_group("Name", inputs=[("Count","int",5,1,100), ("Spacing","float",2.0,0.1,50)])   # adds Geometry in/out + Group Input/Output
n = gn.node(g, "Grid", Vertices_X=5)            # by UI label or idname; kwargs set node properties or input values
gn.set(n, "Size X", 4.0)                        # input default by socket name
gn.link(gn.inp(g), "Count", n, "Vertices X")    # link by socket name (or index; ("Value",1) = 2nd 'Value')
gn.link(a, "Mesh", gn.out(g), "Geometry")
gn.layout(g)                                    # tidy left-to-right
mod = gn.apply(obj, g, values={"Count": 8})     # modifier on an object; group inputs become sliders
gn.set_input(mod, "Count", 12)                  # change an input later
gn.check(obj)  /  gn.describe(g)  /  gn.find("text")  /  gn.sockets(node)
Rules: expose every adjustable value as a group input with a default and min/max; name the group and key nodes;
use gn.find / gn.sockets when a name is unknown instead of guessing; verify with gn.check(obj)."""


def help():  # pylint: disable=redefined-builtin
    """Return the short API cheat-sheet."""
    return _HELP
