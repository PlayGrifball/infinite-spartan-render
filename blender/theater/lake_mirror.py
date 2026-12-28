"""lake_mirror.py: the lake mirrors all of the sky, as the game's water does (Grif's gameWater.ts, WATER_MIRROR_SEEN): not dimmed by how much sky its place sees, nor where it touches something."""

import bpy

from theater.job import told

s = bpy.context.scene
material = bpy.data.materials[told("water/water.json")["material"]]
t = material.node_tree
node = next(n for n in t.nodes if n.type == "GROUP" and n.node_tree.name.startswith("baked light"))
old = bpy.data.node_groups.get("baked light, water")
if old and node.node_tree is not old:
    bpy.data.node_groups.remove(old)
    old = None
if not old:
    g = bpy.data.node_groups["baked light"].copy()
    g.name = "baked light, water"

    def comes(n, deep=5):
        """Whether a node's color is of the picture over the map."""
        if n.type == "TEX_IMAGE":
            return bool(n.image) and n.image.name.startswith("mirrored over the map")
        return deep > 0 and n.type == "VECT_MATH" and any(comes(l.from_node, deep - 1) for i in n.inputs for l in i.links)

    def up(n, deep=6):
        """A node and what comes into it."""
        yield n
        if deep:
            for i in n.inputs:
                for l in i.links:
                    yield from up(l.from_node, deep - 1)

    dimmed = [
        n
        for n in g.nodes
        if n.type == "VECT_MATH"
        and n.operation == "MULTIPLY"
        and n.inputs[1].links
        and n.inputs[1].links[0].from_node.type == "MATH"
        and n.inputs[0].links
        and comes(n.inputs[0].links[0].from_node)
    ]
    print("GLINT candidates", [(n.name, n.inputs[1].links[0].from_node.name, n.inputs[1].links[0].from_node.operation) for n in dimmed], flush=True)
    # (by a difference: the mix of two roughnesses; the last by a product: how much of the volume's picture takes its place)
    last = sorted((n for n in dimmed if n.inputs[1].links[0].from_node.operation == "MULTIPLY"), key=lambda n: comes(n, 3) and -1 or 0)
    last = [
        n
        for n in last
        if not any(comes(l.from_node) and l.from_node is not n and any(x is not n and x in last for x in up(l.from_node)) for l in n.inputs[0].links)
    ]
    print("GLINT last", [n.name for n in last], flush=True)
    assert len(last) == 1
    g.links.remove(last[0].inputs[1].links[0])
    last[0].inputs[1].default_value = (1, 1, 1)
    ao = g.nodes.get("contact")
    if ao:
        for l in list(ao.outputs["AO"].links):
            to = l.to_socket
            g.links.remove(l)
            to.default_value = 1.0
    node.node_tree = g
print("GLINT built", flush=True)
