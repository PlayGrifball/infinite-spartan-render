"""medals.py: the medals the watched player earns, over the picture (match_marks.py shows them): the game's own pictures of them, and their names."""

import json

import bpy

from theater.job import JOB, MATCH, told
from theater.marks import add, dark, home, text, white

# As many as the site shows at once
MOST = 5
facts = told("medals/medals.json")
home["medals"] = json.dumps(facts)
# Which cameras are with a player
for player in MATCH["players"]:
    for which in ("Follow", "Behind helmet", "Visor", "First person"):
        camera = bpy.data.objects.get(f"{which} {player['name']}")
        if camera and camera.type == "CAMERA":
            camera["with"] = player["k"]
sheet = bpy.data.images.load(f"{JOB}/medals/medals.webp")
sheet.name = "medals"
sheet.pack()


def seen_through(name, colour=None, picture=None, added=False):
    """A material as much of which is there as its object's own color has alpha. A picture's place in the sheet is that color's red and green."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    N, L = t.nodes.new, t.links.new
    own, glow, clear, out = N("ShaderNodeObjectInfo"), N("ShaderNodeEmission"), N("ShaderNodeBsdfTransparent"), N("ShaderNodeOutputMaterial")
    if picture:
        place, cell, tex, shown = N("ShaderNodeUVMap"), N("ShaderNodeVectorMath"), N("ShaderNodeTexImage"), N("ShaderNodeMath")
        cell.operation, shown.operation, tex.image, tex.extension = "ADD", "MULTIPLY", picture, "CLIP"
        L(place.outputs[0], cell.inputs[0])
        L(own.outputs["Color"], cell.inputs[1])
        L(cell.outputs[0], tex.inputs[0])
        L(tex.outputs["Color"], glow.inputs["Color"])
        L(tex.outputs["Alpha"], shown.inputs[0])
        L(own.outputs["Alpha"], shown.inputs[1])
        glow.inputs["Strength"].default_value, much = PICTURE, shown.outputs[0]
    else:
        glow.inputs["Color"].default_value, much = (*colour, 1), own.outputs["Alpha"]
    if added:
        both = N("ShaderNodeAddShader")
        L(much, glow.inputs["Strength"])
    else:
        both = N("ShaderNodeMixShader")
        L(much, both.inputs[0])
    L(clear.outputs[0], both.inputs[-2])
    L(glow.outputs[0], both.inputs[-1])
    L(both.outputs[0], out.inputs[0])
    m.surface_render_method, m.use_transparent_shadow = "BLENDED", True
    return m


# How bright the pictures are, before the camera's exposure and the game's own curve: like the words of the marks
PICTURE = 2.2
emission = lambda m: next(n for n in m.node_tree.nodes if n.type == "EMISSION").inputs["Color"].default_value[:3]
pictures, names, shades = seen_through("medal pictures", picture=sheet), seen_through("medal name", emission(white)), seen_through("medal name shadow", emission(dark))
light = seen_through("medal light", tuple(c * 5.0 for c in (0.0203, 0.1002, 0.1274)), added=True)


def square(mark, material, left, low, across, up):
    """A square of one unit a side, from its left and its lower edge, that shows so much of a picture."""
    mesh = bpy.data.meshes.new(f"mark {mark}")
    mesh.from_pydata([(left, low, 0), (left + 1, low, 0), (left + 1, low + 1, 0), (left, low + 1, 0)], [], [(0, 1, 2, 3)])
    mesh.uv_layers.new().data.foreach_set("uv", [0, 0, across, 0, across, up, 0, up])
    return add(mark, mesh, [material])


for i in range(MOST):
    square(f"medal picture {i}", pictures, -0.5, -0.5, 1 / facts["columns"], 1 / facts["rows"])
    text(f"medal name {i}", "", [names], "RIGHT")
    text(f"medal shadow {i}", "", [shades], "RIGHT")
    square(f"medal light {i}", light, 0, -0.5, 1, 1)
print("MEDALS", len(facts["earned"]), "earned, with a player:", sum("with" in o for o in bpy.data.objects if o.type == "CAMERA"), "cameras", flush=True)
