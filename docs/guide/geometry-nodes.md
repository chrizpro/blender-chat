# Geometry Nodes

The assistant can build procedural setups with Geometry Nodes, with exposed inputs you can tweak afterwards in the
modifier panel.

## Asking for nodes

- Per request: "Build a fence with Geometry Nodes, with inputs for post count and height."
- Always: **Advanced > Build With > Geometry Nodes**. The assistant then builds every new shape as a node setup, even a
  simple ring. The default, **Plain scripts**, uses meshes, modifiers and materials directly and reaches for nodes only
  when you ask or when the structure is parametric or repeated.

## Seeing the result

The Geometry Nodes editor only shows the **active** object's tree. After a turn that built something with nodes, the
add-on selects that object and adds a **Show** row under the answer with the object and node group names. **Show**
also switches to the Geometry Nodes workspace.

## Changing it later

Ask in plain language: "Make the fence 20 posts long", "Expose the spacing as an input". The assistant changes the
modifier inputs or edits the tree.

## The `gn` helper (for the curious)

Scripts run with a preinstalled `gn` module that makes node building reliable. `gn.help()` prints its API. It can
create groups with exposed inputs, add nodes by their UI label, link sockets by name, tidy the layout, add the
modifier, change inputs later, and verify the result with `gn.check(obj)` (real instance count, bounds and node
warnings).
